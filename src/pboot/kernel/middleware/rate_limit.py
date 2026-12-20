"""限流中间件（令牌桶）。

家族口径（行为规范 W21 ✓）：超限返回 **429** ✓ 并带 ``Retry-After`` ✓。

用法：

.. code-block:: python

    from pboot.kernel.middleware.rate_limit import RateLimitMiddleware

    app = RateLimitMiddleware(app, limit=100, window=60)

按客户端维度计数 ✓ —— 默认用 ``X-Forwarded-For`` 或 ``X-Real-IP`` ✓
（代理后面的真实 IP ✓）取不到就用远端地址 ✓ 再取不到就当 ``anonymous`` ✓。
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from pboot.kernel.responses import PlainTextResponse, Response
from pboot.kernel.types import ASGIApp, Receive, Scope, Send

__all__ = ["RateLimitMiddleware"]


class RateLimitMiddleware:
    """限流中间件（纯 ASGI ✓）。

    :param app: 下游应用
    :param limit: 时间窗内允许的请求数
    :param window: 时间窗秒数
    :param key_resolver: 自定义客户端标识（默认按真实 IP ✓）
    """

    def __init__(
        self,
        app: ASGIApp,
        limit: int = 100,
        window: int = 60,
        key_resolver=None,
    ) -> None:
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        if window <= 0:
            raise ValueError("window 必须大于 0")
        self.app = app
        self.limit = limit
        self.window = window
        self.key_resolver = key_resolver
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def client_key(self, scope: Scope) -> str:
        """取客户端标识。"""
        if self.key_resolver is not None:
            return self.key_resolver(scope)
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", ())
        }
        for name in ("x-forwarded-for", "x-real-ip"):
            value = headers.get(name)
            if value:
                # X-Forwarded-For 可能是 "a, b" ✓ 取第一个 ✓
                return value.split(",")[0].strip()
        client = scope.get("client")
        if client:
            return str(client[0])
        return "anonymous"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        key = self.client_key(scope)
        now = time.monotonic()
        hits = self._hits[key]
        cutoff = now - self.window
        while hits and hits[0] <= cutoff:
            hits.popleft()

        if len(hits) >= self.limit:
            retry_after = max(1, int(self.window - (now - hits[0])) + 1)
            response = PlainTextResponse(
                "Too Many Requests",
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
            await response(scope, receive, send)
            return

        hits.append(now)
        await self.app(scope, receive, send)

    def reset(self) -> None:
        """清空计数（测试用 ✓）。"""
        self._hits.clear()

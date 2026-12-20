"""请求 ID 中间件。

给每个请求打一个 ID：入站带了 ``X-Request-Id`` 就沿用，没带就生成一个，
然后写回响应头 —— 客户端拿着这个 ID 报障，服务端在日志里能对上。

ID 由「时间戳 + 计数器 + 随机数」拼成十六进制串：
不引第三方依赖；单进程内不重复（计数器）；跨进程几乎不重复（随机数）。

写法是**纯 ASGI**（不套 ``BaseHTTPMiddleware``）—— 中间件在热路径上，
少一层包装就少一层开销。
"""

from __future__ import annotations

import secrets
import threading
import time

from pboot_web.kernel.types import ASGIApp, Receive, Scope, Send

HEADER = "X-Request-Id"

_counter = 0
_counter_lock = threading.Lock()


def generate_request_id() -> str:
    """生成一个请求 ID。"""
    global _counter
    with _counter_lock:
        _counter += 1
        seq = _counter
    ts = int(time.time() * 1000)
    return f"{ts:08x}{seq:08x}{secrets.token_hex(8)}"


class RequestIdMiddleware:
    """请求 ID 中间件（纯 ASGI）。

    :param app: 下游应用
    :param header: 头名（默认 ``X-Request-Id``）
    :param generate: 入站没有时是否生成（``False`` = 只透传）
    """

    def __init__(
        self,
        app: ASGIApp,
        header: str = HEADER,
        generate: bool = True,
    ) -> None:
        self.app = app
        self.header = header
        self.generate = generate

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = None
        for key, value in scope.get("headers", ()):
            if key.decode("latin-1").lower() == self.header.lower():
                request_id = value.decode("latin-1")
                break
        if not request_id and self.generate:
            request_id = generate_request_id()

        if not request_id:
            await self.app(scope, receive, send)
            return

        scope.setdefault("state", {})
        if isinstance(scope["state"], dict):
            scope["state"]["request_id"] = request_id

        async def send_with_id(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((self.header.lower().encode("latin-1"), request_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_id)

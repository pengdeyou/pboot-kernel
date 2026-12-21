"""幂等键中间件。

家族口径（行为规范 W25 ✓）：客户端带 ``Idempotency-Key`` 头 →
同一个键**只执行一次** ✓ 重复请求**回放首次结果** ✓
（状态码 + 响应体完全一致 ✓ 不重复下单 / 不重复扣款 ✓）。

用法：

.. code-block:: python

    from pboot.kernel.middleware.idempotency import IdempotencyMiddleware

    app = IdempotencyMiddleware(app, ttl=86400)

语义细则（与规范 W25 一一对应 ✓）：

1. 作用域 = (方法, 路径, 键) ✓ 同一个键打两个接口互不干扰 ✓
2. 只对写方法生效 ✓（POST/PUT/PATCH/DELETE ✓ GET/HEAD 天然幂等 ✓ 直接忽略 ✓）
3. 回放响应带 ``Idempotency-Replayed: true`` ✓
4. 并发同键只执行一次 ✓ 其余等待首次结果后回放 ✓
5. 失败（5xx）**不记录** ✓ 同键重试能真正重跑 ✓
6. 记录有 TTL ✓ 过期后同键重新执行 ✓
7. 没带键 → 行为与没装这个中间件完全一样 ✓
8. 空白键视为没带 ✓

**注意**：记录存在进程内存里，多 worker / 多机部署需要换成共享存储
（例如 Redis 的 SET NX + 过期）。
"""

from __future__ import annotations

import asyncio
import time

from pboot.kernel.types import ASGIApp, Message, Receive, Scope, Send

__all__ = ["IdempotencyMiddleware", "HEADER_KEY", "HEADER_REPLAYED"]

HEADER_KEY = "idempotency-key"
HEADER_REPLAYED = "idempotency-replayed"

#: 只对这些方法做幂等处理 ✓（GET/HEAD 天然幂等 ✓ 不做无意义的缓存 ✓）
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class _Record:
    """一条幂等记录 ✓（首次执行的响应快照 ✓）。"""

    __slots__ = ("status", "headers", "body", "expire", "done", "finished")

    def __init__(self, expire: float) -> None:
        self.status: int | None = None
        self.headers: list[tuple[bytes, bytes]] = []
        self.body: bytes = b""
        self.expire = expire
        # 并发同键的等待者靠它醒来 ✓
        self.done = asyncio.Event()
        # finished 表示这次执行已经出结果了 ✓（区分"执行中"与"已完成" ✓）
        self.finished = False


class IdempotencyMiddleware:
    """幂等键中间件（纯 ASGI ✓）。

    :param app: 下游应用
    :param ttl: 记录保留时长（秒 ✓ 默认 86400 = 24 小时 ✓）
    :param max_keys: 记录条数上限（✓ 默认 10000 ✓）
    """

    def __init__(self, app: ASGIApp, ttl: int = 86400, max_keys: int = 10000) -> None:
        self.app = app
        self.ttl = ttl if ttl > 0 else 86400
        self.max_keys = max_keys if max_keys > 0 else 10000
        self._records: dict[str, _Record] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        # 细则 2：只对写方法生效 ✓
        if method not in WRITE_METHODS:
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", ())
        }
        # 细则 8：空白键视为没带 ✓
        raw = headers.get(HEADER_KEY, "").strip()
        if not raw:
            # 细则 7：没带键 → 放行 ✓
            await self.app(scope, receive, send)
            return

        # 细则 1：作用域 = (方法, 路径, 键) ✓
        path = scope.get("path", "")
        scope_key = f"{method} {path}\x00{raw}"

        record = await self._claim(scope_key)
        if record is None:
            # 超过上限 → 放行 ✓（宁可多执行一次 ✓ 不能变成拒绝服务 ✓）
            await self.app(scope, receive, send)
            return

        if record[0]:
            # 已有结果 → 细则 3：回放 ✓ 带标记头 ✓
            await self._replay(record[1], send)
            return

        entry = record[2]
        # 首次执行（或首次失败后的重试）→ 捕获响应 ✓
        capture = _Capture(send)
        try:
            await self.app(scope, receive, capture)
        except BaseException:
            # 细则 5：失败不缓存 ✓（同键重试能真正重跑 ✓）
            self._discard(scope_key, entry)
            entry.done.set()
            raise
        finally:
            pass

        if capture.status is not None and capture.status >= 500:
            # 细则 5：5xx 不缓存 ✓
            self._discard(scope_key, entry)
            entry.done.set()
            return

        entry.status = capture.status
        entry.headers = capture.headers
        entry.body = capture.body
        entry.finished = True
        entry.done.set()

    async def _claim(self, scope_key: str) -> tuple[bool, _Record, _Record] | None:
        """抢占一次执行权 ✓。

        返回
            - ``(True, 快照记录, 记录)``：命中已有结果 → 回放 ✓
            - ``(False, 记录, 记录)``：拿到执行权 ✓
            - ``None``：超过上限 → 放行 ✓
        """
        now = time.monotonic()
        while True:
            record = self._records.get(scope_key)
            if record is not None and record.expire <= now:
                # 细则 6：过期 → 当作新请求 ✓
                self._records.pop(scope_key, None)
                record = None

            if record is None:
                if len(self._records) >= self.max_keys:
                    self._cleanup(now)
                    if len(self._records) >= self.max_keys:
                        return None
                record = _Record(now + self.ttl)
                self._records[scope_key] = record
                return (False, record, record)

            if record.finished:
                # 细则 3：已有结果 → 回放 ✓
                return (True, record, record)

            # 细则 4：正在执行 → 等待首次结果 ✓（不是各跑一遍 ✓）
            await record.done.wait()
            if record.finished:
                return (True, record, record)
            # 首次执行失败 → 这次自己跑 ✓
            record.finished = False
            return (False, record, record)

    def _discard(self, scope_key: str, entry: _Record) -> None:
        """丢弃失败的首次执行 ✓（失败不缓存 ✓ 同键能重试 ✓）。"""
        if self._records.get(scope_key) is entry:
            self._records.pop(scope_key, None)

    async def _replay(self, record: _Record, send: Send) -> None:
        """回放首次结果 ✓。"""
        headers = list(record.headers)
        headers.append((HEADER_REPLAYED.encode("latin-1"), b"true"))
        await send(
            {
                "type": "http.response.start",
                "status": record.status or 200,
                "headers": headers,
            }
        )
        await send({"type": "http.response.body", "body": record.body, "more_body": False})

    def _cleanup(self, now: float) -> None:
        """清理过期记录 ✓。"""
        for key, record in list(self._records.items()):
            if record.expire <= now:
                self._records.pop(key, None)

    def reset(self) -> None:
        """清空记录（测试用 ✓）。"""
        self._records.clear()


class _Capture:
    """捕获响应的发送器 ✓（透传 + 记录 ✓）。"""

    def __init__(self, send: Send) -> None:
        self._send = send
        self.status: int | None = None
        self.headers: list[tuple[bytes, bytes]] = []
        self.body = b""

    async def __call__(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self.status = message.get("status", 200)
            self.headers = list(message.get("headers", []))
        elif message["type"] == "http.response.body":
            self.body += message.get("body", b"")
        # 透传 ✓（首次执行必须真实响应 ✓）
        await self._send(message)

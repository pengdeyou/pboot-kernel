"""Web 层行为规范 W25（幂等键）· Python 侧逐条自查。

规范原文见 gboot 仓库的 docs/WEB-BEHAVIOR.md（家族共用同一份 ✓）。
"""

from __future__ import annotations

from pboot.kernel.applications import PbootApp
from pboot.kernel.requests import Request
from pboot.kernel.responses import Response
from pboot.kernel.routing import Route
from tests.types import TestClientFactory


class _Counter:
    """处理器执行次数计数器 ✓。"""

    def __init__(self) -> None:
        self.executed = 0

    async def order(self, request: Request) -> Response:
        self.executed += 1
        return Response(b'{"order_id":1001}', media_type="application/json")

    async def other(self, request: Request) -> Response:
        self.executed += 1
        return Response(b'{"other":true}', media_type="application/json")

    async def fail(self, request: Request) -> Response:
        self.executed += 1
        return Response(b'{"err":"boom"}', status_code=500, media_type="application/json")

    async def listing(self, request: Request) -> Response:
        self.executed += 1
        return Response(b'{"list":true}', media_type="application/json")


def _app(counter: _Counter) -> PbootApp:
    return PbootApp(
        routes=[
            Route("/order", counter.order, methods=["POST"]),
            Route("/other", counter.other, methods=["POST"]),
            Route("/fail", counter.fail, methods=["POST"]),
            Route("/list", counter.listing, methods=["GET"]),
        ]
    )


def test_w25_idempotency_replay(test_client_factory: TestClientFactory) -> None:
    from pboot.kernel.middleware.idempotency import IdempotencyMiddleware

    counter = _Counter()
    client = test_client_factory(IdempotencyMiddleware(_app(counter)))

    first = client.post("/order", headers={"Idempotency-Key": "k1"})
    assert first.status_code == 200
    assert first.headers.get("idempotency-replayed") is None

    second = client.post("/order", headers={"Idempotency-Key": "k1"})
    assert second.status_code == first.status_code
    assert second.content == first.content
    assert second.headers.get("idempotency-replayed") == "true"
    assert counter.executed == 1, "同键重复请求处理器只应执行一次"


def test_w25_idempotency_scope_isolation(test_client_factory: TestClientFactory) -> None:
    """细则 1：作用域按 (方法, 路径, 键) 隔离 ✓。"""
    from pboot.kernel.middleware.idempotency import IdempotencyMiddleware

    counter = _Counter()
    client = test_client_factory(IdempotencyMiddleware(_app(counter)))

    client.post("/order", headers={"Idempotency-Key": "k1"})
    other = client.post("/other", headers={"Idempotency-Key": "k1"})
    assert other.status_code == 200
    assert other.headers.get("idempotency-replayed") is None
    assert counter.executed == 2, "不同路径应各执行一次"


def test_w25_idempotency_ignores_get(test_client_factory: TestClientFactory) -> None:
    """细则 2：GET 天然幂等 → 忽略幂等键 ✓。"""
    from pboot.kernel.middleware.idempotency import IdempotencyMiddleware

    counter = _Counter()
    client = test_client_factory(IdempotencyMiddleware(_app(counter)))

    for _ in range(3):
        resp = client.get("/list", headers={"Idempotency-Key": "same"})
        assert resp.headers.get("idempotency-replayed") is None
    assert counter.executed == 3, "GET 不该被幂等缓存"


def test_w25_idempotency_failure_not_cached(test_client_factory: TestClientFactory) -> None:
    """细则 5：失败（5xx）不缓存 ✓ 同键重试能真正重跑 ✓。"""
    from pboot.kernel.middleware.idempotency import IdempotencyMiddleware

    counter = _Counter()
    client = test_client_factory(IdempotencyMiddleware(_app(counter)))

    first = client.post("/fail", headers={"Idempotency-Key": "f1"})
    assert first.status_code == 500

    retry = client.post("/fail", headers={"Idempotency-Key": "f1"})
    assert retry.status_code == 500
    assert retry.headers.get("idempotency-replayed") is None
    assert counter.executed == 2, "失败后应允许重跑"


def test_w25_idempotency_no_key(test_client_factory: TestClientFactory) -> None:
    """细则 7/8：无键放行 ✓ 空白键视为没带 ✓。"""
    from pboot.kernel.middleware.idempotency import IdempotencyMiddleware

    counter = _Counter()
    client = test_client_factory(IdempotencyMiddleware(_app(counter)))

    no_key = client.post("/order")
    assert no_key.status_code == 200
    assert no_key.headers.get("idempotency-replayed") is None

    blank = client.post("/order", headers={"Idempotency-Key": "   "})
    assert blank.status_code == 200
    assert blank.headers.get("idempotency-replayed") is None
    assert counter.executed == 2

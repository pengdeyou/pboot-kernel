from __future__ import annotations

"""Web 层行为规范（W01~W24）· Python 侧逐条自查。

规范原文见 gboot 仓库的 docs/WEB-BEHAVIOR.md（家族共用同一份 ✓）。
"""

from pboot.kernel.applications import PbootApp
from pboot.kernel.requests import Request
from pboot.kernel.responses import Response
from pboot.kernel.routing import Route
from tests.types import TestClientFactory


async def ok_endpoint(request: Request) -> Response:
    return Response(b"ok")


async def me_endpoint(request: Request) -> Response:
    return Response(b"static")


async def id_endpoint(request: Request) -> Response:
    return Response(str(request.path_params.get("id", "")).encode())


# ---------- 路由 ----------


def test_w01_static_beats_param(test_client_factory: TestClientFactory) -> None:
    app = PbootApp(
        routes=[
            Route("/users/{id}", id_endpoint, methods=["GET"]),
            Route("/users/me", me_endpoint, methods=["GET"]),
        ]
    )
    client = test_client_factory(app)

    assert client.get("/users/me").content == b"static"
    assert client.get("/users/7").content == b"7"


def test_w02_path_param(test_client_factory: TestClientFactory) -> None:
    app = PbootApp(routes=[Route("/users/{id}", id_endpoint, methods=["GET"])])
    client = test_client_factory(app)
    assert client.get("/users/42").content == b"42"


def test_w03_method_not_allowed(test_client_factory: TestClientFactory) -> None:
    app = PbootApp(routes=[Route("/only-get", ok_endpoint, methods=["GET"])])
    client = test_client_factory(app)
    assert client.post("/only-get").status_code == 405


def test_w05_not_found(test_client_factory: TestClientFactory) -> None:
    app = PbootApp(routes=[Route("/x", ok_endpoint, methods=["GET"])])
    client = test_client_factory(app)
    assert client.get("/nope").status_code == 404


# ---------- 中间件 ----------


def test_w13_middleware_order(test_client_factory: TestClientFactory) -> None:
    order: list[str] = []

    class Rec:
        def __init__(self, app, name: str) -> None:
            self.app = app
            self.name = name

        async def __call__(self, scope, receive, send) -> None:
            order.append(f"before:{self.name}")
            await self.app(scope, receive, send)
            order.append(f"after:{self.name}")

    app = PbootApp(routes=[Route("/x", ok_endpoint, methods=["GET"])])
    app.add_middleware(Rec, name="outer")
    app.add_middleware(Rec, name="inner")
    client = test_client_factory(app)

    client.get("/x")
    # FastAPI 约定 ✓：**后注册的在外层** ✓
    # 请求路径 inner→outer→route ✓ 响应路径 route→outer→inner ✓
    assert order == ["before:inner", "before:outer", "after:outer", "after:inner"]


def test_w14_middleware_sees_404(test_client_factory: TestClientFactory) -> None:
    seen: list[str] = []

    class Rec:
        def __init__(self, app) -> None:
            self.app = app

        async def __call__(self, scope, receive, send) -> None:
            seen.append(scope["path"])
            await self.app(scope, receive, send)

    app = PbootApp(routes=[Route("/x", ok_endpoint, methods=["GET"])])
    app.add_middleware(Rec)
    client = test_client_factory(app)

    client.get("/not-exist")
    assert seen == ["/not-exist"], "全局中间件应对 404 也生效"


def test_w16_drain_ready_503(test_client_factory: TestClientFactory) -> None:
    app = PbootApp()
    client = test_client_factory(app)

    assert client.get("/ready").status_code == 200
    app.drain(3.0)
    assert app.is_draining
    assert client.get("/ready").status_code == 503


def test_request_id_middleware(test_client_factory: TestClientFactory) -> None:
    from pboot.kernel.middleware.request_id import HEADER, RequestIdMiddleware

    app = RequestIdMiddleware(PbootApp(routes=[Route("/x", ok_endpoint, methods=["GET"])]))
    client = test_client_factory(app)

    response = client.get("/x")
    assert response.headers[HEADER]


# ---------- 限流与跨域 ----------


def test_w21_rate_limit(test_client_factory: TestClientFactory) -> None:
    from pboot.kernel.middleware.rate_limit import RateLimitMiddleware

    app = RateLimitMiddleware(
        PbootApp(routes=[Route("/rl", ok_endpoint, methods=["GET"])]), limit=2, window=60
    )
    client = test_client_factory(app)

    codes = [client.get("/rl").status_code for _ in range(4)]
    assert 429 in codes, codes





def test_w22_cors_preflight(test_client_factory: TestClientFactory) -> None:
    from pboot.kernel.middleware.cors import CORSMiddleware

    app = CORSMiddleware(
        PbootApp(routes=[Route("/c", ok_endpoint, methods=["GET"])]),
        allow_origins=["http://ok.com"],
    )
    client = test_client_factory(app)

    allowed = client.options("/c", headers={"Origin": "http://ok.com"})
    assert allowed.headers.get("access-control-allow-origin") == "http://ok.com"

    denied = client.options("/c", headers={"Origin": "http://evil.com"})
    assert denied.headers.get("access-control-allow-origin") is None, "不允许的来源不应带 CORS 头"

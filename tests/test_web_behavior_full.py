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


# ---------- W06 / W07 统一外壳与错误码 ----------


def test_w06_w07_envelope(test_client_factory: TestClientFactory) -> None:
    """统一外壳 ✓（成功与失败都是 ✓）+ 4 位错误码 ✓（前 3 位是 HTTP 状态 ✓）。"""
    import json

    from pboot.kernel.exceptions import HTTPException
    from pboot.kernel.middleware.envelope import EnvelopeMiddleware
    from pboot.kernel.responses import JSONResponse

    async def data_endpoint(request: Request) -> Response:
        return JSONResponse({"id": 1})

    async def err_endpoint(request: Request) -> Response:
        raise HTTPException(status_code=400, detail="参数不对")

    inner = PbootApp(
        routes=[
            Route("/data", data_endpoint, methods=["GET"]),
            Route("/err", err_endpoint, methods=["GET"]),
        ]
    )

    async def http_handler(request: Request, exc: HTTPException) -> Response:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    inner.add_exception_handler(HTTPException, http_handler)

    app = EnvelopeMiddleware(inner)
    client = test_client_factory(app)

    ok = client.get("/data")
    assert ok.status_code == 200
    payload = json.loads(ok.content)
    assert payload["code"] == 200, payload
    assert payload["message"] == "success", payload
    assert payload["data"] == {"id": 1}, payload

    bad = client.get("/err")
    assert bad.status_code == 400
    payload = json.loads(bad.content)
    assert payload["code"] == 4000, "4 位码前 3 位是 HTTP 状态：" + str(payload)
    assert payload["message"] == "error", payload


def test_w06_no_data_field(test_client_factory: TestClientFactory) -> None:
    """没有数据时不出现 data 字段 ✓（不是 data:null ✓）。"""
    import json

    from pboot.kernel.middleware.envelope import EnvelopeMiddleware
    from pboot.kernel.responses import JSONResponse

    async def empty_endpoint(request: Request) -> Response:
        return JSONResponse({})

    app = EnvelopeMiddleware(PbootApp(routes=[Route("/empty", empty_endpoint, methods=["GET"])]))
    client = test_client_factory(app)

    payload = json.loads(client.get("/empty").content)
    assert "data" not in payload, payload


# ---------- W09 panic 兜底 ----------


def test_w09_panic_recovered(test_client_factory: TestClientFactory) -> None:
    """panic → 500 ✓；不泄漏细节 ✓；服务不崩 ✓（其它请求照常 ✓）。"""
    async def boom_endpoint(request: Request) -> Response:
        raise RuntimeError("数据库密码是 hunter2 /Users/secret/path.sql")

    app = PbootApp(
        routes=[
            Route("/boom", boom_endpoint, methods=["GET"]),
            Route("/ok", ok_endpoint, methods=["GET"]),
        ]
    )
    client = test_client_factory(app, raise_server_exceptions=False)

    failed = client.get("/boom")
    assert failed.status_code == 500
    assert b"hunter2" not in failed.content, "异常细节泄漏了"
    assert b"/Users/secret" not in failed.content, "文件路径泄漏了"

    # 服务不崩 ✓
    assert client.get("/ok").content == b"ok"


# ---------- W10 来源绑定 ----------


def test_w10_source_binding(test_client_factory: TestClientFactory) -> None:
    """path / query / header / json 四种来源 ✓。"""
    import json

    async def bind_endpoint(request: Request) -> Response:
        payload = json.loads(await request.body())
        text = "|".join(
            [
                str(request.path_params.get("id", "")),
                request.query_params.get("q", ""),
                request.headers.get("x-token", ""),
                str(payload.get("name", "")),
            ]
        )
        return Response(text.encode())

    app = PbootApp(routes=[Route("/bind/{id}", bind_endpoint, methods=["POST"])])
    client = test_client_factory(app, headers={"x-token": "tk"})

    response = client.post("/bind/7?q=hello", json={"name": "abc"})
    assert response.status_code == 200
    assert response.content == b"7|hello|tk|abc", response.content


# ---------- W18 SSE ----------


def test_w18_sse_frame_format(test_client_factory: TestClientFactory) -> None:
    """id / event / data 各占一行 ✓，帧间空行分隔 ✓。"""
    from pboot.kernel.responses import StreamingResponse

    async def sse_endpoint(request: Request) -> Response:
        async def gen():
            yield b"event: tick\nid: 7\ndata: hello\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    app = PbootApp(routes=[Route("/sse", sse_endpoint, methods=["GET"])])
    client = test_client_factory(app)

    body = client.get("/sse").content
    assert b"event: tick\n" in body, body
    assert b"id: 7\n" in body, body
    assert b"data: hello\n" in body, body
    assert body.endswith(b"\n\n"), body


# ---------- W19 WebSocket ----------


def test_w19_websocket_echo(test_client_factory: TestClientFactory) -> None:
    """握手 ✓ 文本帧原样回显 ✓。"""
    from pboot.kernel.websockets import WebSocket

    async def ws_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        text = await websocket.receive_text()
        await websocket.send_text(text)
        await websocket.close()

    app = PbootApp(routes=[])
    app.router.add_websocket_route("/ws", ws_endpoint)
    client = test_client_factory(app)

    with client.websocket_connect("/ws") as websocket:
        websocket.send_text("hello")
        assert websocket.receive_text() == "hello"


# ---------- W20 静态文件 ----------


def test_w20_static_files(test_client_factory: TestClientFactory) -> None:
    """ETag → 304 ✓ · Range → 206 + Content-Range ✓。"""
    import tempfile
    from pathlib import Path

    from pboot.kernel.staticfiles import StaticFiles

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "a.txt").write_text("0123456789")
        app = PbootApp()
        app.mount("/static", StaticFiles(directory=root))
        client = test_client_factory(app)

        full = client.get("/static/a.txt")
        assert full.status_code == 200
        assert full.content == b"0123456789"
        etag = full.headers["etag"]
        assert etag

        not_modified = client.get("/static/a.txt", headers={"if-none-match": etag})
        assert not_modified.status_code == 304, not_modified.status_code

        partial = client.get("/static/a.txt", headers={"range": "bytes=0-3"})
        assert partial.status_code == 206, partial.status_code
        assert partial.content == b"0123"
        assert partial.headers["content-range"] == "bytes 0-3/10"


# ---------- W24 认证 ----------


def test_w24_security(test_client_factory: TestClientFactory) -> None:
    """缺凭据 → 401 ✓（code=4010 ✓）；不泄漏原因 ✓。"""
    from pboot.kernel.authentication import AuthenticationBackend, AuthenticationError
    from pboot.kernel.middleware.authentication import AuthenticationMiddleware

    class Backend(AuthenticationBackend):
        async def authenticate(self, conn):
            token = conn.headers.get("authorization", "")
            if token == "Bearer good":
                return None
            raise AuthenticationError("token 不存在：hunter2")

    app = AuthenticationMiddleware(
        PbootApp(routes=[Route("/secure", ok_endpoint, methods=["GET"])]), backend=Backend()
    )
    client = test_client_factory(app)

    denied = client.get("/secure")
    assert denied.status_code == 401, denied.status_code
    assert b"4010" in denied.content, denied.content
    assert b"hunter2" not in denied.content, "认证失败原因泄漏了"


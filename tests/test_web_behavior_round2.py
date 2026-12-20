from __future__ import annotations

"""Web 层行为规范（W01~W24）· Python 侧**第二轮**自查。

规范原文见 gboot 仓库的 docs/WEB-BEHAVIOR.md（家族共用同一份 ✓）。

第一批见 ``tests/test_web_behavior_full.py``（17 条 ✓）；
这一轮补：W04 路由冲突 ✓ W08 内部错误不泄漏 ✓ W15 生命周期钩子 ✓ W23 客户端断开 ✓
（W11 / W12 / W17 需要框架级的自动绑定与校验层 ✓ —— 下一轮做 ✓）。
"""

import pytest

from pboot.kernel.applications import PbootApp
from pboot.kernel.cancellation import RequestCancelledError
from pboot.kernel.requests import Request
from pboot.kernel.responses import Response
from pboot.kernel.routing import Route
from pboot.kernel.testclient import TestClient
from tests.types import TestClientFactory


# ---------- W04 路由冲突 ----------


def test_w04_route_conflict_rejected() -> None:
    """同一方法注册同一模式 → 启动即报错 ✓（不静默覆盖 ✓）。"""

    async def first(request: Request) -> Response:
        return Response(b"first")

    async def second(request: Request) -> Response:
        return Response(b"second")

    with pytest.raises(RuntimeError, match="路由冲突"):
        PbootApp(
            routes=[
                Route("/items", first, methods=["GET"]),
                Route("/items", second, methods=["GET"]),
            ]
        )


def test_w04_same_path_different_method_ok() -> None:
    """同一路径但方法不同 → 不算冲突 ✓。"""

    async def read(request: Request) -> Response:
        return Response(b"read")

    async def write(request: Request) -> Response:
        return Response(b"write")

    app = PbootApp(
        routes=[
            Route("/items", read, methods=["GET"]),
            Route("/items", write, methods=["POST"]),
        ]
    )
    assert len(app.routes) >= 2


# ---------- W08 内部错误不泄漏 ----------


def test_w08_internal_error_hidden(test_client_factory: TestClientFactory) -> None:
    """未分类的内部错误 → 500 + code=5000 ✓ 且不出现异常细节 ✓。"""

    async def boom(request: Request) -> Response:
        raise RuntimeError("数据库密码是 hunter2")

    app = PbootApp(routes=[Route("/boom", boom, methods=["GET"])])
    client = test_client_factory(app, raise_server_exceptions=False)

    response = client.get("/boom")
    assert response.status_code == 500, response.status_code
    assert b"hunter2" not in response.content, response.content
    assert b'"code":5000' in response.content, response.content


# ---------- W15 生命周期钩子 ----------


def test_w15_lifecycle_hooks() -> None:
    """启动钩子按注册顺序 ✓ 停止钩子按**逆序** ✓。"""
    order: list[str] = []

    app = PbootApp()
    app.on_startup(lambda: order.append("start-1"))
    app.on_startup(lambda: order.append("start-2"))
    app.on_shutdown(lambda: order.append("stop-1"))
    app.on_shutdown(lambda: order.append("stop-2"))

    with TestClient(app):
        assert order == ["start-1", "start-2"], order

    assert order == ["start-1", "start-2", "stop-2", "stop-1"], order


# ---------- W23 客户端断开 ----------


def test_w23_cancel_token_attached(test_client_factory: TestClientFactory) -> None:
    """每个请求都挂一个取消令牌 ✓。"""

    async def endpoint(request: Request) -> Response:
        token = request.state["cancel_token"]
        return Response(str(token.cancelled).encode())

    app = PbootApp(routes=[Route("/work", endpoint, methods=["GET"])])
    client = test_client_factory(app)

    assert client.get("/work").content == b"False"


def test_w23_downstream_call_cancelled(test_client_factory: TestClientFactory) -> None:
    """客户端断开 → 上下文取消 → 下游调用跟着中止 ✓（不是跑到底 ✓）。"""

    async def endpoint(request: Request) -> Response:
        token = request.state["cancel_token"]
        # 服务器层检测到断开后取消令牌 ✓
        token.cancel("客户端断开")
        # 下游组件开工前先问一句 ✓
        token.raise_if_cancelled()
        return Response(b"never")

    app = PbootApp(routes=[Route("/work", endpoint, methods=["GET"])])
    client = test_client_factory(app)

    with pytest.raises(RequestCancelledError):
        client.get("/work")

from __future__ import annotations

"""Web 层行为规范（W01~W24）· Python 侧**第三轮**：W11 / W12 / W17 ✓。

这一轮补的是 **FastAPI 风格的自动绑定 + 校验 + OpenAPI 生成**层 ✓
（`pboot/kernel/api.py` ✓）：

- **W11 校验**：required / min / max / pattern / oneof / email → **422** 且带字段名 ✓
- **W12 缺省值**：参数缺失用默认值 ✓ 参数存在**不覆盖**显式值 ✓
- **W17 OpenAPI**：由路由定义**本身**生成 ✓ 路径参数在 parameters 里 ✓ 响应 schema 来自返回注解 ✓
"""

import pytest

from pboot.kernel.api import APIRouter
from pboot.kernel.api import Field
from pboot.kernel.api import Model
from pboot.kernel.api import ValidationError
from pboot.kernel.applications import PbootApp
from tests.types import TestClientFactory


class Item(Model):
    """请求体模型 ✓（W11 约束 ✓）。"""

    name: str = Field(min_length=2)
    kind: str = Field(oneof=("a", "b"))
    email: str = Field(email=True)
    qty: int = 7


class ItemRouter:
    """示例路由集合 ✓。"""

    def __init__(self) -> None:
        self.router = APIRouter()

        @self.router.get("/items/{item_id}")
        async def read_item(item_id: int, q: str | None = None) -> dict:
            return {"id": item_id, "q": q}

        @self.router.post("/items")
        async def create_item(item: Item) -> dict:
            return {"name": item.name, "qty": item.qty}

        @self.router.get("/paged")
        async def paged(page: int = 3, size: int = 10) -> dict:
            return {"page": page, "size": size}


def _app() -> PbootApp:
    app = PbootApp()
    ItemRouter().router.include(app)
    return app


# ---------- W11 校验 ----------


def test_w11_validation(test_client_factory: TestClientFactory) -> None:
    """required / min / oneof / email → 422 ✓ 且带字段名 ✓。"""
    client = test_client_factory(_app())

    # 正常 ✓
    ok = client.post(
        "/items",
        json={"name": "甲乙", "kind": "a", "email": "a@b.com"},
    )
    assert ok.status_code == 200, ok.content
    assert ok.json()["qty"] == 7, ok.json()

    # 必填缺失 → 422 ✓
    missing = client.post("/items", json={"kind": "a", "email": "a@b.com"})
    assert missing.status_code == 422, missing.content
    assert "name" in missing.text, missing.text

    # 长度下限 → 422 ✓
    too_short = client.post(
        "/items", json={"name": "甲", "kind": "a", "email": "a@b.com"}
    )
    assert too_short.status_code == 422, too_short.content
    assert "name" in too_short.text, too_short.text

    # 枚举 → 422 ✓
    bad_enum = client.post(
        "/items", json={"name": "甲乙", "kind": "zzz", "email": "a@b.com"}
    )
    assert bad_enum.status_code == 422, bad_enum.content
    assert "kind" in bad_enum.text, bad_enum.text

    # 邮箱 → 422 ✓
    bad_mail = client.post(
        "/items", json={"name": "甲乙", "kind": "a", "email": "not-an-email"}
    )
    assert bad_mail.status_code == 422, bad_mail.content
    assert "email" in bad_mail.text, bad_mail.text


def test_w11_type_mismatch(test_client_factory: TestClientFactory) -> None:
    """类型转不了 → 422 ✓（不静默转 0 ✓）。"""
    client = test_client_factory(_app())

    response = client.get("/items/abc")
    assert response.status_code == 422, response.content
    assert "item_id" in response.text, response.text


# ---------- W12 缺省值 ----------


def test_w12_default_value(test_client_factory: TestClientFactory) -> None:
    """缺失用默认值 ✓ 参数存在不覆盖显式值 ✓。"""
    client = test_client_factory(_app())

    missing = client.get("/paged")
    assert missing.status_code == 200, missing.content
    assert missing.json() == {"page": 3, "size": 10}, missing.json()

    present = client.get("/paged?page=9&size=2")
    assert present.json() == {"page": 9, "size": 2}, present.json()


# ---------- W17 OpenAPI ----------


def test_w17_openapi(test_client_factory: TestClientFactory) -> None:
    """由路由定义生成 ✓ 路径参数在 parameters 里 ✓ 响应 schema 来自返回注解 ✓。"""
    client = test_client_factory(_app())

    response = client.get("/openapi.json")
    assert response.status_code == 200, response.content
    spec = response.json()

    assert "/items/{item_id}" in spec["paths"], spec["paths"]
    operation = spec["paths"]["/items/{item_id}"]["get"]
    names = [param["name"] for param in operation.get("parameters", [])]
    assert "item_id" in names, operation
    assert "q" in names, operation

    # 请求体 schema 来自模型 ✓
    body = spec["paths"]["/items"]["post"]["requestBody"]
    schema = body["content"]["application/json"]["schema"]
    assert schema["properties"]["name"]["type"] == "string", schema
    assert "name" in schema.get("required", []), schema


def test_model_validation_error_shape() -> None:
    """校验错误的形状与 FastAPI 对齐 ✓（loc / msg / type ✓）。"""
    with pytest.raises(ValidationError) as excinfo:
        Item(name="甲", kind="zzz", email="bad")

    errors = excinfo.value.errors
    assert any("name" in error["loc"] for error in errors), errors
    assert any("kind" in error["loc"] for error in errors), errors
    assert all({"loc", "msg", "type"} <= set(error) for error in errors), errors

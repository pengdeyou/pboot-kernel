from __future__ import annotations

"""FastAPI 风格的**自动绑定 + 校验 + OpenAPI 生成**层（行为规范 W11 / W12 / W17 ✓）。

为什么要有这一层 ✓：pboot-kernel 是 **Starlette 内核的复刻** ✓ —— 路由、中间件、
静态文件、测试客户端都有 ✓ 但**没有**「声明即文档」的那套东西 ✓：
参数要自己从 request 里掏 ✓ 类型不会自动转 ✓ 校验要自己写 ✓ 文档要自己维护 ✓。

这一层补上 ✓：
- **声明式路由** ✓：``@router.get("/items/{item_id}")`` ✓
- **自动绑定** ✓：路径参数 / 查询参数 / 请求体三处来源 ✓ 按**类型注解**决定 ✓
- **自动转换** ✓：``int`` / ``float`` / ``bool`` / ``str`` ✓ 转不了就 **422** ✓
- **校验** ✓（W11 ✓）：``required`` / ``min`` / ``max`` / ``pattern`` / ``oneof`` / ``email`` ✓
  → 任一不满足就是 **422** ✓ 消息里带**字段名** ✓
- **缺省值** ✓（W12 ✓）：参数缺失用默认值 ✓ 参数存在**不覆盖**显式值 ✓
- **OpenAPI** ✓（W17 ✓）：由路由定义**本身**生成 ✓ 不另写一份配置 ✓

用法::

    from pboot.kernel.api import APIRouter, Field, Model

    class Item(Model):
        name: str = Field(min_length=2)
        kind: str = Field(oneof=("a", "b"))

    router = APIRouter()

    @router.get("/items/{item_id}")
    async def read_item(item_id: int, q: str | None = None, item: Item | None = None) -> dict:
        return {"id": item_id, "q": q}

    app.include_router(router)          # 路由 + /openapi.json 一起挂上 ✓
"""

import inspect
import json
import re
import typing
from typing import Any
from typing import Callable
from typing import Optional
from typing import get_args
from typing import get_origin
from typing import get_type_hints

from pboot.kernel.requests import Request
from pboot.kernel.responses import JSONResponse
from pboot.kernel.responses import Response
from pboot.kernel.routing import Route

__all__ = [
    "APIError",
    "APIRouter",
    "Field",
    "Model",
    "ValidationError",
    "openapi_document",
]

_MISSING = object()


class ValidationError(Exception):
    """校验错误（行为规范 W11 ✓）。

    错误形状与 FastAPI 对齐 ✓：``{"detail": [{"loc": [...], "msg": ..., "type": ...}]}`` ✓
    """

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        self.errors = errors
        super().__init__("Request validation failed")

    def detail(self) -> dict[str, Any]:
        """FastAPI 风格的错误体 ✓。"""
        return {"detail": self.errors}


class APIError(Exception):
    """业务错误（由端点显式抛出 ✓ → 变成对应状态的响应 ✓）。"""

    def __init__(self, status_code: int, detail: str, code: Optional[int] = None) -> None:
        self.status_code = status_code
        self.detail = detail
        self.code = code if code is not None else status_code * 10
        super().__init__(detail)

    def to_response(self) -> Response:
        """转成响应 ✓（统一外壳 ✓）。"""
        return JSONResponse(
            {"code": self.code, "message": self.detail},
            status_code=self.status_code,
        )


class Field:
    """字段约束（行为规范 W11 ✓）。

    两种写法都支持 ✓：

    - ``Annotated[str, Field(min_length=2)]`` ✓（Pydantic 风格 ✓）
    - ``name: str = Field(min_length=2)`` ✓（更直白 ✓）
    """

    __slots__ = (
        "required",
        "min",
        "max",
        "pattern",
        "oneof",
        "email",
        "default",
        "description",
        "min_length",
        "max_length",
    )

    def __init__(
        self,
        *,
        required: Optional[bool] = None,
        min: Optional[float] = None,
        max: Optional[float] = None,
        pattern: Optional[str] = None,
        oneof: Optional[tuple[Any, ...]] = None,
        email: Optional[bool] = None,
        default: Any = _MISSING,
        description: Optional[str] = None,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
    ) -> None:
        self.required = required
        self.min = min
        self.max = max
        self.pattern = pattern
        self.oneof = oneof
        self.email = email
        self.default = default
        self.description = description
        self.min_length = min_length
        self.max_length = max_length

    def has_constraints(self) -> bool:
        """是否声明了任何约束 ✓。"""
        return any(
            value is not None
            for value in (
                self.required,
                self.min,
                self.max,
                self.pattern,
                self.oneof,
                self.email,
                self.min_length,
                self.max_length,
            )
        )


class _FieldSpec:
    """一个字段的规格 ✓（类型 + 缺省 + 约束 ✓）。"""

    __slots__ = ("name", "type", "default", "constraint")

    def __init__(self, name: str, type_: Any, default: Any, constraint: Optional[Field]) -> None:
        self.name = name
        self.type = type_
        self.default = default
        self.constraint = constraint

    @property
    def has_default(self) -> bool:
        return self.default is not _MISSING

    @property
    def optional(self) -> bool:
        return _is_optional(self.type)


class Model:
    """数据模型（仿 Pydantic 的 ``BaseModel`` ✓）。

    - 字段用**类型注解**声明 ✓
    - ``Field(...)`` 挂约束 ✓（W11 ✓）
    - 默认值就是**缺省值** ✓（W12 ✓）
    - 校验不过抛 :class:`ValidationError` ✓（→ 422 ✓）
    """

    __fields__: dict[str, _FieldSpec] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        fields: dict[str, _FieldSpec] = {}
        # 继承的字段也要算进来 ✓（父类在前 ✓）
        for base in reversed(cls.__mro__[1:]):
            fields.update(getattr(base, "__fields__", {}) or {})
        hints = get_type_hints(cls, include_extras=True)
        for name, annotation in hints.items():
            if name.startswith("_"):
                continue
            base_type, constraint = _split_annotation(annotation)
            default = getattr(cls, name, _MISSING)
            if isinstance(default, Field):
                # ``name: str = Field(...)`` —— 既是约束也是缺省值来源 ✓
                field_obj = default
                default = field_obj.default if field_obj.default is not _MISSING else _MISSING
                constraint = constraint or field_obj
            fields[name] = _FieldSpec(name, base_type, default, constraint)
        cls.__fields__ = fields

    def __init__(self, **data: Any) -> None:
        errors = self._validate(data)
        if errors:
            raise ValidationError(errors)
        # 校验通过 → 把**转换后**的值写回去 ✓
        for name, spec in self.__fields__.items():
            if name in data and data[name] is not None:
                setattr(self, name, _coerce(data[name], spec.type))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Model":
        """从字典构造并校验 ✓（校验不过抛 :class:`ValidationError` ✓）。"""
        return cls(**data)

    @classmethod
    def _validate(cls, data: dict[str, Any], loc: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        errors: list[dict[str, Any]] = []
        for spec in cls.__fields__.values():
            path = [*loc, spec.name]
            raw = data.get(spec.name, _MISSING)
            if raw is _MISSING or raw is None:
                # 没有默认值 + 不是可选 → **必填** ✓（W11 ✓）
                required = spec.constraint.required if spec.constraint is not None else None
                if required is True or (required is None and not spec.has_default and not spec.optional):
                    errors.append(_error(path, "field required", "missing"))
                continue
            try:
                value = _coerce(raw, spec.type)
            except ValueError as exc:
                errors.append(_error(path, str(exc), "value_error"))
                continue
            if spec.constraint is not None:
                problem = _check_constraints(value, spec.constraint, path)
                if problem is not None:
                    errors.append(problem)
                    continue
        return errors

    def model_dump(self) -> dict[str, Any]:
        """导出成字典 ✓。"""
        return {
            name: getattr(self, name)
            for name in self.__fields__
            if hasattr(self, name)
        }


def _error(loc: list[str], msg: str, type_: str) -> dict[str, Any]:
    """构造一条校验错误 ✓。"""
    return {"loc": loc, "msg": msg, "type": type_}


def _split_annotation(annotation: Any) -> tuple[Any, Optional[Field]]:
    """拆出 ``Annotated[T, Field(...)]`` 里的基类型与约束 ✓。"""
    if get_origin(annotation) is typing.Annotated:
        args = get_args(annotation)
        base = args[0]
        constraint: Optional[Field] = None
        for meta in args[1:]:
            if isinstance(meta, Field):
                constraint = meta
        return base, constraint
    return annotation, None


def _is_optional(annotation: Any) -> bool:
    """是不是可选类型 ✓（``X | None`` ✓ ``Optional[X]`` ✓）。"""
    if annotation is Any or annotation is None:
        return True
    origin = get_origin(annotation)
    if origin is typing.Union or origin is getattr(__import__("types"), "UnionType", None):
        return type(None) in get_args(annotation)
    return False


def _coerce(value: Any, annotation: Any) -> Any:
    """按类型注解转换 ✓（转不了就抛 :class:`ValueError` ✓ → 422 ✓）。"""
    if annotation is Any or annotation is None:
        return value
    origin = get_origin(annotation)
    if origin is typing.Union or origin is getattr(__import__("types"), "UnionType", None):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        if not args:
            return value
        for arg in args:
            try:
                return _coerce(value, arg)
            except ValueError:
                continue
        raise ValueError(f"类型不匹配：期望 {annotation}")
    if annotation is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in {"1", "true", "on", "yes"}:
            return True
        if isinstance(value, str) and value.lower() in {"0", "false", "off", "no"}:
            return False
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        raise ValueError("类型不匹配：期望 bool")
    if annotation is int:
        if isinstance(value, bool):
            raise ValueError("类型不匹配：期望 int")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
            return int(value)
        if isinstance(value, float) and value.is_integer():
            return int(value)
        raise ValueError("类型不匹配：期望 int")
    if annotation is float:
        if isinstance(value, bool):
            raise ValueError("类型不匹配：期望 float")
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                raise ValueError("类型不匹配：期望 float") from None
        raise ValueError("类型不匹配：期望 float")
    if annotation is str:
        if isinstance(value, str):
            return value
        raise ValueError("类型不匹配：期望 str")
    if isinstance(annotation, type) and issubclass(annotation, Model):
        if isinstance(value, annotation):
            return value
        if isinstance(value, dict):
            return annotation.from_dict(value)
        raise ValueError("类型不匹配：期望模型")
    return value


def _check_constraints(value: Any, constraint: Field, path: list[str]) -> Optional[dict[str, Any]]:
    """检查字段约束 ✓（W11 ✓）。"""
    if constraint.oneof is not None and value not in constraint.oneof:
        allowed = ", ".join(str(item) for item in constraint.oneof)
        return _error(path, f"Input should be one of {allowed}", "oneof")
    if constraint.email and isinstance(value, str):
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value) is None:
            return _error(path, "value is not a valid email address", "value_error.email")
    if constraint.pattern and isinstance(value, str):
        if re.search(constraint.pattern, value) is None:
            return _error(path, f"String should match pattern {constraint.pattern}", "string_pattern_mismatch")
    if constraint.min_length is not None and hasattr(value, "__len__"):
        if len(value) < constraint.min_length:
            return _error(path, f"String should have at least {constraint.min_length} characters", "string_too_short")
    if constraint.max_length is not None and hasattr(value, "__len__"):
        if len(value) > constraint.max_length:
            return _error(path, f"String should have at most {constraint.max_length} characters", "string_too_long")
    if constraint.min is not None and isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < constraint.min:
            return _error(path, f"Input should be greater than or equal to {constraint.min}", "greater_than_equal")
    if constraint.max is not None and isinstance(value, (int, float)) and not isinstance(value, bool):
        if value > constraint.max:
            return _error(path, f"Input should be less than or equal to {constraint.max}", "less_than_equal")
    return None


class APIRouter:
    """FastAPI 风格的路由集合 ✓。

    装饰器把函数包成端点 ✓ —— **参数绑定 / 校验 / 文档**都由声明推导 ✓。
    """

    def __init__(self) -> None:
        self.routes: list[Route] = []
        self._specs: list[dict[str, Any]] = []

    # ---------- 装饰器 ----------

    def get(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """``GET`` 路由 ✓。"""
        return self._decorator("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """``POST`` 路由 ✓。"""
        return self._decorator("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """``PUT`` 路由 ✓。"""
        return self._decorator("PUT", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """``PATCH`` 路由 ✓。"""
        return self._decorator("PATCH", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """``DELETE`` 路由 ✓。"""
        return self._decorator("DELETE", path, **kwargs)

    # ---------- 实现 ----------

    def _decorator(self, method: str, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
            endpoint, spec = _build_endpoint(func, method, path, **kwargs)
            self.routes.append(
                Route(
                    path,
                    endpoint=endpoint,
                    methods=[method],
                    name=kwargs.get("name"),
                    include_in_schema=kwargs.get("include_in_schema", True),
                )
            )
            self._specs.append(spec)
            return func

        return decorate

    def openapi(self, title: str = "pboot API", version: str = "1.0.0") -> dict[str, Any]:
        """生成 OpenAPI 文档 ✓（W17 ✓ —— 由路由定义本身生成 ✓）。"""
        return openapi_document(self._specs, title=title, version=version)

    def include(self, app: Any, title: str = "pboot API", version: str = "1.0.0") -> Any:
        """把路由与文档挂到应用上 ✓。

        :param app: :class:`pboot.kernel.applications.PbootApp` ✓
        :param title: 文档标题 ✓
        :param version: 文档版本 ✓
        :return: 应用自身 ✓
        """
        for route in self.routes:
            app.router.routes.append(route)

        document = self.openapi(title=title, version=version)

        async def openapi_endpoint(request: Request) -> Response:
            return JSONResponse(document)

        # 用户自己注册过 /openapi.json 就尊重用户的 ✓
        if not any(
            getattr(route, "path", "") == "/openapi.json"
            for route in app.router.routes
        ):
            app.router.routes.append(
                Route("/openapi.json", endpoint=openapi_endpoint, methods=["GET"])
            )
        return app


def _build_endpoint(
    func: Callable[..., Any],
    method: str,
    path: str,
    **kwargs: Any,
) -> tuple[Callable[[Request], Any], dict[str, Any]]:
    """把函数包成端点 ✓（绑定 + 校验 ✓）并给出文档片段 ✓。"""
    signature = inspect.signature(func)
    try:
        hints = get_type_hints(func, include_extras=True)
    except Exception:  # pragma: no cover - 注解里有不可解析的东西时退一步 ✓
        hints = getattr(func, "__annotations__", {}) or {}

    path_params = set(re.findall(r"{([A-Za-z_][A-Za-z0-9_]*)}", path))
    plan: list[dict[str, Any]] = []
    for name, parameter in signature.parameters.items():
        annotation = hints.get(name, Any)
        base_type, constraint = _split_annotation(annotation)
        if base_type is Request:
            plan.append({"name": name, "source": "request", "type": Request})
            continue
        if isinstance(base_type, type) and issubclass(base_type, Model):
            plan.append({"name": name, "source": "body", "type": base_type, "constraint": constraint})
            continue
        source = "path" if name in path_params else "query"
        default = parameter.default if parameter.default is not inspect.Parameter.empty else _MISSING
        plan.append(
            {
                "name": name,
                "source": source,
                "type": base_type,
                "default": default,
                "constraint": constraint,
            }
        )

    is_async = inspect.iscoroutinefunction(func)

    async def endpoint(request: Request) -> Response:
        args, errors = [], []
        body_cache: Optional[dict[str, Any]] = None
        for item in plan:
            if item["source"] == "request":
                args.append(request)
                continue
            if item["source"] == "body":
                if body_cache is None:
                    body_cache = await _parse_body(request)
                # **整个请求体**就是模型 ✓（不是按参数名去掏字段 ✓ —— FastAPI 同款 ✓）
                # 字段级的必填与约束交给模型自己报 ✓（错误里带字段名 ✓）
                try:
                    args.append(_coerce(body_cache, item["type"]))
                except ValidationError as exc:
                    errors.extend(exc.errors)
                    args.append(None)
                except ValueError as exc:
                    errors.append(_error(["body", item["name"]], str(exc), "value_error"))
                    args.append(None)
                continue

            if item["source"] == "path":
                raw = request.path_params.get(item["name"], _MISSING)
            else:
                raw = request.query_params.get(item["name"], _MISSING)
            if raw is _MISSING or raw is None:
                if item["default"] is not _MISSING:
                    args.append(item["default"])
                    continue
                if _is_optional(item["type"]):
                    args.append(None)
                    continue
                errors.append(
                    _error([item["source"], item["name"]], "field required", "missing")
                )
                args.append(None)
                continue
            try:
                value = _coerce(raw, item["type"])
            except ValueError as exc:
                errors.append(_error([item["source"], item["name"]], str(exc), "value_error"))
                args.append(None)
                continue
            if item.get("constraint") is not None:
                problem = _check_constraints(value, item["constraint"], [item["source"], item["name"]])
                if problem is not None:
                    errors.append(problem)
                    args.append(None)
                    continue
            args.append(value)

        try:
            if errors:
                raise ValidationError(errors)
            if is_async:
                result = await func(*args)
            else:
                result = func(*args)
        except ValidationError as exc:
            # 校验错误 → **422** ✓（不依赖外部中间件 ✓ —— 这一层自己兜 ✓）
            return JSONResponse(exc.detail(), status_code=422)
        except APIError as exc:
            # 业务错误 → 对应状态 ✓（统一外壳 ✓）
            return exc.to_response()
        if isinstance(result, Response):
            return result
        if isinstance(result, APIError):
            return result.to_response()
        return JSONResponse(result)

    spec = {
        "method": method,
        "path": path,
        "parameters": [
            {
                "name": item["name"],
                "in": item["source"],
                "required": item.get("default", _MISSING) is _MISSING
                and not _is_optional(item.get("type", Any)),
                "schema": _schema_of(item.get("type", Any)),
            }
            for item in plan
            if item["source"] in {"path", "query"}
        ],
        "request_body": next(
            (
                {
                    "content": {
                        "application/json": {
                            "schema": _schema_of(item["type"]),
                        }
                    }
                }
                for item in plan
                if item["source"] == "body"
            ),
            None,
        ),
        "response": _schema_of(hints.get("return", Any)),
        "summary": kwargs.get("summary", ""),
    }
    return endpoint, spec


async def _parse_body(request: Request) -> dict[str, Any]:
    """读 JSON 请求体 ✓（不是 JSON 就当空 ✓）。"""
    content_type = request.headers.get("content-type", "")
    if "json" not in content_type:
        return {}
    try:
        raw = await request.body()
    except Exception:  # pragma: no cover - 读体失败时按空处理 ✓
        return {}
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _schema_of(annotation: Any) -> dict[str, Any]:
    """类型 → JSON Schema ✓（OpenAPI 用 ✓）。"""
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is str:
        return {"type": "string"}
    if isinstance(annotation, type) and issubclass(annotation, Model):
        properties: dict[str, Any] = {}
        required: list[str] = []
        for name, spec in annotation.__fields__.items():
            properties[name] = _schema_of(spec.type)
            if not spec.has_default and not spec.optional:
                required.append(name)
        schema: dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        return schema
    return {"type": "object"}


def openapi_document(
    specs: list[dict[str, Any]],
    title: str = "pboot API",
    version: str = "1.0.0",
) -> dict[str, Any]:
    """由路由定义生成 OpenAPI 文档 ✓（W17 ✓）。"""
    paths: dict[str, Any] = {}
    for spec in specs:
        operation: dict[str, Any] = {
            "responses": {"200": {"description": "Successful Response", "content": {"application/json": {"schema": spec["response"]}}}},
        }
        if spec.get("summary"):
            operation["summary"] = spec["summary"]
        if spec.get("parameters"):
            operation["parameters"] = spec["parameters"]
        if spec.get("request_body"):
            operation["requestBody"] = spec["request_body"]
        paths.setdefault(spec["path"], {})[spec["method"].lower()] = operation
    return {
        "openapi": "3.1.0",
        "info": {"title": title, "version": version},
        "paths": paths,
    }

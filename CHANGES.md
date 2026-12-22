# Changelog

## 4.2.1

-   **请求体缓冲键收敛为常量**：新增 `pboot.kernel.requests.BUFFERED_BODY_KEY`
    （`"pboot_buffered_body"`），中间件把整份请求体读进内存后挂在这个 scope 键上。
-   **`Request.stream()` 优先取 scope 里的缓冲体**：只要 scope 带这个键且本次请求还没
    读过 body，就直接用它，**不再碰 `receive`**。`receive` 是单次消费的通道，还有别的
    使用者在等它（`StreamingResponse` / `FileResponse` 在 ASGI spec < 2.4 时会起一个
    `listen_for_disconnect` 循环等 `http.disconnect`）——谁把 body 读走的同时又把
    `receive` 换成一个立刻返回的转发通道，那个循环就会空转把事件循环饿死。这条保护让
    "缓冲过 body"的请求在框架内部任何位置再读 body 都走内存，不会动 `receive`。

## 4.2.0

-   **新增 FastAPI 风格的 API 层**（`pboot/kernel/api.py` ✓）—— pboot **24/24 全覆盖** ✓
    -   `Model` / `Field` ✓：**声明式模型** ✓ 约束（`required` / `min` / `max` /
        `pattern` / `oneof` / `email` ✓）→ 任一不满足就是 **422** ✓ 消息带**字段名** ✓
    -   `APIRouter` ✓：装饰器式路由 ✓（`@router.get("/items/{item_id}")` ✓）
        → **自动绑定** ✓（path / query / body 三处来源 ✓ 按**类型注解**决定 ✓）
        → **自动转换** ✓（`int` / `float` / `bool` / `str` ✓ 转不了就 **422** ✓）
        → **缺省值** ✓（参数缺失用默认值 ✓ 参数存在**不覆盖**显式值 ✓）
    -   **OpenAPI** ✓：由路由定义**本身**生成 ✓（`/openapi.json` ✓ 路径参数进
        `parameters` ✓ 请求体与响应 schema 来自类型注解 ✓）
    -   `ValidationError` / `APIError` ✓（错误体与 FastAPI 对齐 ✓）
-   测试 `tests/test_web_behavior_api.py`（9 项 ✓）→ **1532 项全绿** ✓（+2 xfailed ✓）

## 4.1.0

-   **W 规范第二轮**（行为规范 W01~W24 ✓）：补齐 **W04 / W08 / W15 / W23** ✓ → **21/24** ✓
    -   W04 路由冲突：同一方法 + 同一路径重复注册 → **启动即报错** ✓（不静默覆盖 ✓）
    -   W08 内部错误不泄漏：未分类异常 → **500 + `{"code":5000,"message":"内部错误"}`** ✓（细节只进日志 ✓）
    -   W15 生命周期钩子：`on_startup` / `on_shutdown` ✓ 启动按注册顺序 ✓ **停止按逆序** ✓
    -   W23 客户端断开：每请求挂 `CancellationToken` ✓（`request.state["cancel_token"]` ✓）
        下游组件开工前 `raise_if_cancelled()` ✓ → 跟着中止 ✓ 而不是跑到底 ✓
-   新增 `pboot.kernel.cancellation` 模块 ✓（`CancellationToken` ✓ `RequestCancelledError` ✓）
-   顺手修：测试里遗留的 `Starlette` 字样改成 `PbootApp` ✓

## 4.0.0

-   Import package renamed to ``pboot.kernel``; the application class is
    ``PbootApp`` and the deprecation warning ``PbootDeprecationWarning``.
-   Routing, middleware, exception handlers, template rendering, static files
    and the test client ship in one package.
-   Request signing and cookie serialisation are implemented in-tree on top of
    ``hashlib``, ``hmac``, ``base64``, ``zlib`` and ``json``; the encoding is
    stable across releases, so cookies signed by an older build still load.
-   Runtime dependencies are the pboot siblings only: ``pboot-aio``,
    ``pboot-typing`` and ``pboot-view``.

_This changelog starts at the current major release; earlier numbering is retired._

# Changelog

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

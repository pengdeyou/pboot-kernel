# pboot-kernel

pboot 自己的 **ASGI 内核**：路由（前缀树）、中间件栈、请求/响应对象、WebSocket、
静态文件、后台任务、进程内测试客户端。`pboot-web` 直接构建在它之上，中间不经过任何
外部 ASGI 框架。

| 事实 | 值 |
| --- | --- |
| 导入包 | `pboot.kernel` |
| 版本 | 4.0.0 |
| Python | >= 3.11 |
| 运行时依赖 | `pboot-aio`、`pboot-typing`、`pboot-view` |
| 许可 | BSD-3-Clause |

## 分布式事务 / 锁（分布式锁 + TCC + Saga）

`pboot/kernel/distributed/` ✓ —— 与 Go / Java / PHP / Rust **同口径** ✓
（家族规范 `gboot-cloud/docs/DISTRIBUTED-BEHAVIOR.md` 的 D01~D20 ✓）。

| 组件 | 类 | 关键口径 |
|---|---|---|
| 分布式锁 | `MemoryLock` | **不可重入** ✓ · TTL 到期自动释放 ✓ · 释放恰好一次 ✓ · `expire()` 手动推进租约 ✓ |
| TCC | `Tcc` | Try/Confirm/Cancel ✓ · Cancel 逆序 ✓ · 幂等重放 ✓ · 阶段日志 ✓ |
| Saga | `Saga` | 逆序补偿 ✓ · 补偿不完整报 **partial** ✓ · 补偿幂等 ✓ |
| 事务日志 | `MemoryTxLog` | 每个阶段都记 ✓ · 终态也记 ✓ |

```python
from pboot.kernel.distributed import Tcc

tcc = Tcc("order").participant("stock", try_fn, confirm_fn, cancel_fn)
state, error = tcc.execute("tx-1")   # committed / rolled-back ✓
```

## 链路追踪（W3C Trace Context）

`pboot/kernel/observe/` ✓ —— 与 Go / Java / PHP / Rust **同口径** ✓
（家族规范 `gboot-cloud/docs/TRACE-BEHAVIOR.md` 的 T01~T20 ✓）。

| 组件 | 类 | 关键口径 |
|---|---|---|
| 上下文 | `TraceContext` | `traceparent` 解析与格式化 ✓ · 全零非法 ✓ · 版本处理 ✓ |
| baggage | `Baggage` | 透传业务上下文 ✓ · 按 key 排序输出 ✓ |
| 段 | `Span` | 属性覆盖写 ✓ · 结束后禁写 ✓ · 错误标记 ✓ |
| 追踪器 | `Tracer` | 入站提取 ✓ · 采样以入站为准 ✓ · **不采样仍返回段** ✓ |

```python
from pboot.kernel.observe import Tracer

tracer = Tracer("shop")
span = tracer.start_request("GET /order", traceparent)
span.attribute("user.id", "u1")
tracer.end(span)
```

## 微服务治理（熔断 / 限流 / 舱壁 / 重试）

`pboot/kernel/resilience/` ✓ —— 与 Go / Java / PHP / Rust **同口径** ✓
（家族规范 `gboot-cloud/docs/RESILIENCE-BEHAVIOR.md` 的 M01~M20 ✓）。

| 组件 | 类 | 关键口径 |
|---|---|---|
| 熔断 | `Breaker` | **失败率 + 最小调用数**判定 ✓（不是连续失败计数 ✓）· 三态 closed/open/half-open ✓ |
| 限流 | `Limiter` | 令牌桶 ✓ 按 key 隔离 ✓ 桶数有上限 ✓ |
| 舱壁 | `Bulkhead` | 并发上限 ✓ 满了直接拒 ✓ 手动 acquire/release ✓ |
| 重试 | `Retry` | **总尝试次数**（含首次 ✓）· 只重试幂等操作 ✓ 退避递增 ✓ |

```python
from pboot.kernel.resilience import Breaker, Limiter

breaker = Breaker()          # 50% / 20 次 / 10 秒 / 3 个探针 ✓
if breaker.allow():
    try:
        result = call_downstream()
        breaker.record_success()
    except Exception:
        breaker.record_failure()
        raise
```

## 在 pboot 栈中的位置

```
pboot-aio  pboot-typing  pboot-view
        \       |        /
         pboot-kernel      ← 本包：ASGI 内核
              ↑
          pboot-web        ← 应用框架（Flask 风格 + 类型驱动）
```

`pboot-web` 不是"薄薄一层适配"，它复用内核的路由、请求/响应、测试客户端，
只在其上增加应用对象、蓝图、上下文、会话、CLI 与类型驱动层。所以内核的行为就是
框架的行为，不会出现"上层与内核两套实现逐渐分叉"。

## 安装

```console
$ pip install pboot-kernel
```

写中间件、写一个直接跑在 `pboot-server` 上的 ASGI 应用、或者只想用轻量内核时单独安装。
需要 OpenTelemetry / YAML 的中间件时用 `pboot-kernel[full]`。

## 最小应用

```python
from pboot.kernel.applications import PbootApp
from pboot.kernel.responses import JSONResponse
from pboot.kernel.routing import Route


async def homepage(request):
    return JSONResponse({"hello": "world"})


app = PbootApp(routes=[Route("/", homepage)])
```

跑起来：

```console
$ pip install pboot
$ pboot --interface asgi app:app --port 8000
```

测试：

```python
from pboot.kernel.testclient import TestClient

client = TestClient(app)
assert client.get("/").json() == {"hello": "world"}
```

`TestClient` 在进程内跑 ASGI，同步接口、异步应用，不需要起服务器，也不占端口。

## 路由

| 类 | 用途 |
| --- | --- |
| `Route` | 方法 + 路径 → ASGI 应用，支持 `methods`、`name`、`include_in_schema` |
| `WebSocketRoute` | WebSocket 端点 |
| `Mount` | 把一个子 ASGI 应用挂在某路径前缀下 |
| `Host` | 按 `Host` 头分流（多租户、子域名） |
| `Router` | 以上路由的容器，负责匹配与 `url_path_for` 反向查找 |

路径参数用 `{name}` 与转换器：`{id:int}`、`{slug:str}`、`{path:path}`、`{uuid:uuid}`；
`Convertor` 可自定义。匹配走编译后的前缀树，不逐条全表扫描。转换器会把参数转成对应类型
（`{id:int}` 匹配到的 `request.path_params["user_id"]` 是 `int`），拼字符串前记得自己 `str()`。

```python
Route("/users/{user_id:int}", show_user, methods=["GET", "HEAD"])
Mount("/static", app=StaticFiles(directory="static"), name="static")
```

`Router.url_path_for("user-detail", user_id=7)` 生成路径；路由重名会在启动时直接报错，
不会留到线上才发现 404。

## 请求与响应

`Request` 是**懒构造**的：headers、cookies、query params、body、form 都只在第一次访问时解析。
`await request.body()`、`await request.form()`、`await request.json()` 按需读取；
`request.stream()` 返回原始字节流，适合大文件上传与代理转发。

```python
from pboot.kernel.requests import Request
from pboot.kernel.responses import PlainTextResponse


async def upload(request: Request):
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
    return PlainTextResponse(f"{total} bytes")
```

响应族：`Response`、`HTMLResponse`、`PlainTextResponse`、`JSONResponse`、
`RedirectResponse`（默认 307）、`StreamingResponse`、`FileResponse`（`Range`、ETag、`304`）。

请求体上限由 `PbootApp(max_body_size=...)` 或 `RequestBodyLimitMiddleware` 控制，
超限返回 `413`，不会先把整个 body 读进内存再判断。

## 中间件

```python
from pboot.kernel.applications import PbootApp
from pboot.kernel.middleware import Middleware
from pboot.kernel.middleware.cors import CORSMiddleware

app = PbootApp(middleware=[Middleware(CORSMiddleware, allow_origins=["*"])])
```

按列表顺序**由外到内**包裹。自带：

- `CORSMiddleware`、`GZipMiddleware`、`TrustedHostMiddleware`、`HTTPSRedirectMiddleware`
- `SessionMiddleware`（签名 Cookie 会话）
- `AuthenticationMiddleware` + `authentication.py`（`AuthCredentials`、`UnauthenticatedUser`）
- `RequestBodyLimitMiddleware`、`ServerErrorMiddleware`、`ExceptionMiddleware`
- `OpenTelemetryMiddleware`（需 `full` extra）
- `WSGIMiddleware`（把 WSGI 应用套进 ASGI；新代码建议直接用 `a2wsgi`）

自定义中间件就是一个 `(app, **options) -> asgi_app` 的可调用对象：

```python
import pboot.aio


class TimingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = pboot.aio.current_time()

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append(
                    (b"x-elapsed", f"{pboot.aio.current_time() - started:.4f}".encode())
                )
            await send(message)

        await self.app(scope, receive, send_wrapper)
```

跨包契约键 `starlette.exception_handlers`、`starlette.max_body_size`、
`starlette._body_limit_responder`、`starlette.opentelemetry` 在 `scope` 里保持原样——
第三方 ASGI 中间件按这些字符串读写，改名只会破坏别人的代码，对运行时没有收益。

## 端点类与后台任务

```python
from pboot.kernel.background import BackgroundTask
from pboot.kernel.endpoints import HTTPEndpoint
from pboot.kernel.responses import JSONResponse


class Items(HTTPEndpoint):
    async def get(self, request):
        return JSONResponse([])

    async def post(self, request):
        return JSONResponse({}, status_code=201, background=BackgroundTask(send_mail))
```

`HTTPEndpoint` 按 HTTP 方法分派到同名方法；`WebSocketEndpoint` 对应 `on_connect` /
`on_receive` / `on_disconnect`。`BackgroundTask` 在响应发出之后执行，异常只记日志，
不会改变已经发出去的响应。

## 异常与错误页

`HTTPException(status_code, detail, headers)` 与 `WebSocketException(code, reason)`；
`PbootApp(exception_handlers={404: handler, Exception: fallback})` 注册处理器。
`debug=True` 时 500 返回带 traceback 的 HTML 页，`debug=False` 只回纯文本。

## 测试

```console
$ git clone https://gitee.com/pboot-org/pboot-kernel.git
$ cd pboot-kernel
$ uv sync --group dev
$ uv run pytest -q
```

- `trio` 用于异步后端对照：同一套内核语义在 Trio 上也要成立。
- `blockbuster` 提供"事件循环里不许阻塞调用"的 fixture。
- `itsdangerous` 只做**测试参照**：`tests/test_signer.py` 断言本包的签名结果与它逐字节一致。

## 边界

- 内核**不**提供 Flask 风格的 `request` / `session` 全局代理、蓝图、模板渲染入口——那是 `pboot-web`。
- 内核**不**解析类型标注做参数校验——那是 `pboot-validator` 与 `pboot-web` 的路由层。
- 内核**不**是服务器：监听端口、HTTP/2、TLS 由 `pboot-server` 负责。

## 版本

内核随 `pboot-web` 一起发版，主版本号独立演进（当前 4.x）。`pboot-web>=7` 要求
`pboot-kernel>=4`；跨主版本升级先看 `pboot-web` 的 `CHANGES.rst`。

## 许可证

BSD-3-Clause。见 [LICENSE.md](LICENSE.md)。
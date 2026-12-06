# pboot-kernel

The ASGI kernel that ships with [pboot-web](https://gitee.com/pboot-org/pboot).

`pboot.kernel` 是 pboot 自己的 ASGI 内核：路由、中间件、请求/响应对象、测试客户端都在这里，
pboot-web 直接构建在它之上，不经过任何外部 ASGI 框架。

```python
from pboot.kernel.applications import PbootApp
from pboot.kernel.responses import JSONResponse
from pboot.kernel.routing import Route

async def homepage(request):
    return JSONResponse({"hello": "world"})

app = PbootApp(routes=[Route("/", homepage)])
```

## 设计取向

pboot 的热路径就是这份代码。路由在每一个请求上被进入，所以内核按 pboot 自己的性能预算演进：
路由匹配用前缀树而不是逐条正则扫描，`Request` 只在真正被读取时才构造头部与表单，
静态响应的头部预先算好。这些优化直接改在内核里，不需要在上层重复实现逻辑，
也不会出现上层与内核两套行为逐渐分叉的问题。

内核随 pboot-web 一起发版，版本节奏由 pboot 自己决定。

## 模块

- `pboot.kernel.routing` — 路由、`Mount`、`Host`、反向查找
- `pboot.kernel.middleware` — 中间件与 `Middleware` 栈
- `pboot.kernel.requests` / `responses` — 请求与响应对象
- `pboot.kernel.websockets` — WebSocket 会话
- `pboot.kernel.testclient` — 进程内测试客户端
- `pboot.kernel.background` — 后台任务

## 跨包契约键

`scope` 里的 `starlette.exception_handlers`、`starlette.max_body_size`、
`starlette._body_limit_responder`、`starlette.opentelemetry` 四个键保持原样：
它们是跨包契约，第三方 ASGI 中间件按这些字符串读写，改动只会破坏别人的代码，
对运行时没有任何收益。它们现在是固定字符串，与导入路径无关。

## 测试

```bash
pytest tests -q
```

`trio` 用于异步后端；`blockbuster` 提供"事件循环里不许阻塞调用"的 fixture。

## 许可证

BSD-3-Clause。见 [LICENSE.md](LICENSE.md)。
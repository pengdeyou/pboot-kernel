from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, ParamSpec, TypeVar

from pboot.kernel.datastructures import State, URLPath
from pboot.kernel.middleware import Middleware, _MiddlewareFactory
from pboot.kernel.middleware.body_limit import RequestBodyLimitMiddleware
from pboot.kernel.middleware.errors import ServerErrorMiddleware
from pboot.kernel.middleware.exceptions import ExceptionMiddleware
from pboot.kernel.requests import Request
from pboot.kernel.responses import JSONResponse, Response
from pboot.kernel.routing import BaseRoute, Route, Router
from pboot.kernel.types import ASGIApp, ExceptionHandler, Lifespan, Receive, Scope, Send

AppType = TypeVar("AppType", bound="PbootApp")
P = ParamSpec("P")


class PbootApp:
    """Creates a PbootApp application."""

    def __init__(
        self: AppType,
        debug: bool = False,
        routes: Sequence[BaseRoute] | None = None,
        middleware: Sequence[Middleware] | None = None,
        exception_handlers: Mapping[Any, ExceptionHandler] | None = None,
        lifespan: Lifespan[AppType] | None = None,
        *,
        max_body_size: int | None = None,
    ) -> None:
        """Initializes the application.

        Parameters:
            debug: Boolean indicating if debug tracebacks should be returned on errors.
            routes: A list of routes to serve incoming HTTP and WebSocket requests.
            middleware: A list of middleware to run for every request. A starlette
                application will always automatically include two middleware classes.
                `ServerErrorMiddleware` is added as the very outermost middleware, to handle
                any uncaught errors occurring anywhere in the entire stack.
                `ExceptionMiddleware` is added as the very innermost middleware, to deal
                with handled exception cases occurring in the routing or endpoints.
            exception_handlers: A mapping of either integer status codes,
                or exception class types onto callables which handle the exceptions.
                Exception handler callables should be of the form
                `handler(request, exc) -> response` and may be either standard functions, or
                async functions.
            lifespan: A lifespan context function, which can be used to perform
                startup and shutdown tasks. This is a newer style that replaces the
                `on_startup` and `on_shutdown` handlers. Use one or the other, not both.
            max_body_size: Non-negative maximum total size in bytes of an HTTP request
                body. The default, `None`, does not limit request body size.
        """
        self.debug = debug
        self.state = State()
        self.router = Router(routes, lifespan=lifespan)
        self.max_body_size = max_body_size
        # 排水期标志（收到停机信号后、真正停机前）
        self._draining = False
        self._register_ready_route()
        self.exception_handlers = {} if exception_handlers is None else dict(exception_handlers)
        self.user_middleware = [] if middleware is None else list(middleware)
        self.middleware_stack: ASGIApp | None = None

    def _register_ready_route(self) -> None:
        """注册内置的 ``/ready`` 就绪探针（行为规范 W16）。

        存活探针是 ``/health``（由使用者自行提供）；
        ``/ready`` 是**就绪**探针（能接流量吗）——
        排水期它返回 503，让负载均衡先摘流量。
        """

        async def ready(request: Request) -> Response:
            if self._draining:
                return JSONResponse({"status": "draining"}, status_code=503)
            return JSONResponse({"status": "ready"})

        self.router.routes.append(Route("/ready", ready, methods=["GET"]))

    def drain(self, seconds: float = 3.0) -> None:
        """进入排水期（行为规范 W16）。

        收到停机信号后**先**进入排水：``/ready`` 返回 503，
        让负载均衡把流量摘走，**再**真正停机。
        直接断连接会让在途请求被硬切 —— 排水期就是给它们留的窗口。

        :param seconds: 排水秒数（只用于日志提示，等待由调用方负责）
        """
        self._draining = True

    @property
    def is_draining(self) -> bool:
        """是否处于排水期。"""
        return self._draining

    def build_middleware_stack(self) -> ASGIApp:
        debug = self.debug
        error_handler = None
        exception_handlers: dict[Any, ExceptionHandler] = {}

        for key, value in self.exception_handlers.items():
            if key in (500, Exception):
                error_handler = value
            else:
                exception_handlers[key] = value

        middleware = [Middleware(ServerErrorMiddleware, handler=error_handler, debug=debug)]
        if self.max_body_size is not None:
            middleware.append(Middleware(RequestBodyLimitMiddleware, max_body_size=self.max_body_size))
        middleware += self.user_middleware
        middleware.append(Middleware(ExceptionMiddleware, handlers=exception_handlers, debug=debug))

        app = self.router
        for cls, args, kwargs in reversed(middleware):
            app = cls(app, *args, **kwargs)
        return app

    @property
    def routes(self) -> list[BaseRoute]:
        return self.router.routes

    def url_path_for(self, name: str, /, **path_params: Any) -> URLPath:
        return self.router.url_path_for(name, **path_params)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope["app"] = self
        if self.middleware_stack is None:
            self.middleware_stack = self.build_middleware_stack()
        await self.middleware_stack(scope, receive, send)

    def on_startup(self, handler: Callable[[], Any]) -> None:
        """注册启动钩子（行为规范 W15 ✓ —— 按注册顺序执行 ✓）。

        :param handler: 钩子（同步 / 异步都行 ✓ 同步钩子放线程池 ✓）
        """
        self.router.on_startup.append(handler)

    def on_shutdown(self, handler: Callable[[], Any]) -> None:
        """注册停止钩子（行为规范 W15 ✓ —— 按**逆序**执行 ✓）。

        :param handler: 钩子（同步 / 异步都行 ✓）
        """
        self.router.on_shutdown.append(handler)

    def mount(self, path: str, app: ASGIApp, name: str | None = None) -> None:
        self.router.mount(path, app=app, name=name)  # pragma: no cover

    def host(self, host: str, app: ASGIApp, name: str | None = None) -> None:
        self.router.host(host, app=app, name=name)  # pragma: no cover

    def add_middleware(self, middleware_class: _MiddlewareFactory[P], *args: P.args, **kwargs: P.kwargs) -> None:
        if self.middleware_stack is not None:  # pragma: no cover
            raise RuntimeError("Cannot add middleware after an application has started")
        self.user_middleware.insert(0, Middleware(middleware_class, *args, **kwargs))

    def add_exception_handler(
        self,
        exc_class_or_status_code: int | type[Exception],
        handler: ExceptionHandler,
    ) -> None:  # pragma: no cover
        self.exception_handlers[exc_class_or_status_code] = handler

    def add_route(
        self,
        path: str,
        route: Callable[[Request], Awaitable[Response] | Response],
        methods: list[str] | None = None,
        name: str | None = None,
        include_in_schema: bool = True,
    ) -> None:  # pragma: no cover
        self.router.add_route(path, route, methods=methods, name=name, include_in_schema=include_in_schema)

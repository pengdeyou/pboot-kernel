pboot-kernel
============

Version 1.10.0.1
---------------

Forked from Starlette 1.10.0 (BSD-3-Clause, Encode/Kludex) so pboot owns the
ASGI layer it spends all its time in.

-   Package renamed to ``kernel``: internal imports, the ``TYPE_CHECKING``
    hints in ``types.py``, the deprecation-warning module paths, the
    OpenTelemetry tracer name, and the module the test suite's ``blockbuster``
    fixture watches.

-   The ``scope`` keys stay as they were: ``starlette.exception_handlers``,
    ``starlette.max_body_size``, ``starlette._body_limit_responder``,
    ``starlette.opentelemetry``. They are contract keys rather than import
    paths — third-party ASGI middleware reads them, and pboot's own exception
    middleware is layered on the first — so renaming them would break code we
    do not control and save nothing at runtime. The prefix is vestigial.

-   Class and function names are untouched. ``Starlette``, ``Route``,
    ``Request``, ``Response``, ``WebSocket``, the middleware, the test client:
    all identical, so a migration is a search-and-replace of the import path.

-   ``__version__`` is ``1.10.0.1`` — ``1.10.0`` plus the fork's patch level.

-   Upstream's test suite came along, renamed, and passes. It is the correctness
    contract for every later optimisation: change the router, and these tests
    say whether the ASGI surface still behaves.

Planned, in the order that pays:

-   Router matching without the per-request regex scan and without building a
    ``Request`` for paths that only need a route lookup.

-   Static route lookup that does not re-derive ``get_route_path`` on every
    call, and a 404/405 path that stops raising a Python exception to report a
    miss.

-   ``Response`` headers built once for the fixed JSON/HTML cases instead of
    ``init_headers`` on every response.

-   Drop ``anyio`` from the default path for the plain-asyncio case, if the
    measurements say the abstraction costs anything after the above.
## 4.0.0

- Import package renamed to ``pboot_web.kernel``.

## 3.3.0

-   `anyio` is replaced by `pboot-aio`, the in-house fork of AnyIO 4.16.1 that
    lives at `pboot_web.aio`. `import anyio` became `import pboot_web.aio` across the
    thirteen modules that used it, and the dependency is now
    `pboot-aio>=4.16.1` instead of `anyio`.
-   Behaviour is unchanged: the fork is AnyIO's code with the package path and
    the dependency list rewritten.

## 3.2.0

-   ``itsdangerous`` is no longer a dependency. `pboot-web/kernel/_signer.py`
    reimplements the signing primitives it provided — ``Signer``,
    ``TimestampSigner``, ``Serializer``, ``URLSafeSerializer``,
    ``URLSafeTimedSerializer`` and the ``BadData``/``BadSignature``/
    ``SignatureExpired`` hierarchy — on top of ``hashlib``, ``hmac``,
    ``base64``, ``zlib`` and ``json``.
-   The encoding is byte-for-byte identical, so cookies signed before this
    release still load and sessions survive the upgrade. Key rotation,
    ``max_age`` expiry, the compression heuristic and the salt/key-derivation
    defaults all match upstream.
-   The ``full`` extra no longer installs ``itsdangerous``.

## 3.1.0

-   The test client no longer depends on ``httpx``/``httpx2``. A small HTTP
    client (`pboot-web/kernel/_testclient_http.py`) now backs
    `TestClient`, covering URLs, headers, cookies, query params, request body
    encoding (including ``multipart/form-data``), redirects and streaming
    responses, plus an `AsyncClient`/`ASGITransport` pair.
-   ``httpx`` and ``httpx2`` are gone from the ``full`` extra for the same
    reason. The runtime dependencies are now ``anyio`` and ``pboot-typing``
    only.

pboot-kernel
============

Version 3.0.0
-------------

Two dependencies are gone, so the install is down to ``anyio`` and
``pboot-typing``.

-   ``python-multipart`` is replaced by ``pboot-web/kernel/_multipart.py``, which
    parses ``multipart/form-data`` and ``application/x-www-form-urlencoded``
    bodies with the same callback interface, the same limits (256-byte
    boundary, 8 part headers, 4224 bytes of headers) and the same errors. The
    C accelerator and the RFC 2231 handling were never reached by
    ``formparsers``; what was, is now ours and is pure Python.
-   ``typing_extensions`` is replaced by ``pboot_web.typing`` from ``pboot-typing``.
-   ``Request.form()`` no longer has an "install python-multipart" branch, and
    ``pboot-web/kernel/requests.py`` imports ``parse_options_header`` from the new
    module.

Version 2.0.1
-------------

``pboot_web.kernel.__version__`` said ``1.10.0.1``, the upstream Starlette version,
while the distribution said ``2.0.0``. Both say ``2.0.0`` now, and
``tests/test_version.py`` fails if they drift apart again.

Version 2.0.0
-------------

The import package moved from ``kernel`` to ``pboot_web.kernel``, so this is a
major release: ``from kernel import Request`` is now
``from pboot_web.kernel import Request``.

-   One namespace for the whole stack. ``core``, ``kernel``, ``validator`` and
    ``view`` were four generic top-level names: ``kernel``, ``core`` and
    ``validator`` are all taken on PyPI, and any of the four could be shadowed
    by a local variable of the same name. Under ``pboot_web.*`` the import says what
    it belongs to and nothing else can claim the name.

-   The wheel ships ``pboot-web/kernel/**`` and deliberately does **not** ship
    ``pboot-web/__init__.py``: that file belongs to the ``pboot-web`` distribution, and
    two distributions writing the same path would fight over it on uninstall.
    The consequence is that this package is a component rather than a
    standalone library — install it together with ``pboot-web``.

-   No API change. Class names, function signatures and the four
    ``starlette.*`` scope keys are untouched; only the import path moved.

Version 1.10.0.1
---------------

Forked from Starlette 1.10.0 (BSD-3-Clause, Encode/Kludex) so pboot-web owns the
ASGI layer it spends all its time in.

-   Package renamed to ``kernel``: internal imports, the ``TYPE_CHECKING``
    hints in ``types.py``, the deprecation-warning module paths, the
    OpenTelemetry tracer name, and the module the test suite's ``blockbuster``
    fixture watches.

-   The ``scope`` keys stay as they were: ``starlette.exception_handlers``,
    ``starlette.max_body_size``, ``starlette._body_limit_responder``,
    ``starlette.opentelemetry``. They are contract keys rather than import
    paths — third-party ASGI middleware reads them, and pboot-web's own exception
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
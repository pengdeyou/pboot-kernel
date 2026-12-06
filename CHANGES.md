# Changelog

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

# pboot-kernel

The ASGI kernel that ships with [pboot-web](https://gitee.com/pboot-org/pboot).

It is a fork of **Starlette 1.10.0** (BSD-3-Clause, Encode/Kludex) with the
import package moved under the `pboot-web` namespace, as `pboot_web.kernel`. Same routing, same middleware, same
request/response objects, same test client — pboot-web calls it exactly the way it
called starlette, so the rename is the only thing that changed.

```python
from pboot_web.kernel.applications import Starlette
from pboot_web.kernel.responses import JSONResponse
from pboot_web.kernel.routing import Route

async def homepage(request):
    return JSONResponse({"hello": "world"})

app = Starlette(routes=[Route("/", homepage)])
```

## Why a fork

pboot-web's hot path *is* this code. Starlette's router is entered on every request,
and the twenty performance passes on pboot-web were spent working around decisions
it makes for everyone: a linear regex scan per request, `Request` objects built
on paths that never look at them, headers recomputed for static responses. Those
were fixable from the outside, but only by duplicating logic, and every
duplication is a place where pboot-web and starlette can drift apart.

Owning the fork means the next round of optimisation edits the router itself
instead of shadowing it, and it means the ASGI layer ships on pboot-web's release
cadence rather than someone else's.

## What changed relative to Starlette 1.10.0

- The import package is `kernel`, everywhere: internal imports, the type
  hints in `types.py`, the deprecation warning module paths, the OpenTelemetry
  tracer name.
- `__version__` is `1.10.0.1`.
- Upstream's own test suite is included and renamed; it is the correctness
  contract for the fork.

Deliberately **not** renamed: the `scope` keys `starlette.exception_handlers`,
`starlette.max_body_size`, `starlette._body_limit_responder` and
`starlette.opentelemetry`. Those are cross-package contract keys — third-party
ASGI middleware reads them, and pboot-web's own middleware layer sits on the first
one. Renaming them would break other people's code for zero runtime gain; the
prefix is now a historical string, not an import path.

Class and function names are unchanged (`Starlette`, `Route`, `Request`,
`Response`, `WebSocket`, …). The fork is meant to be a drop-in at the import
level first, and to diverge only where there is a measured reason.

## Tests

```bash
pytest tests -q
```

`trio` is needed for the async backends; `blockbuster` enables the "no blocking
calls in the event loop" fixture.

## Licence

BSD-3-Clause, same as upstream. See [LICENSE.md](LICENSE.md).
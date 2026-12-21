"""链路追踪内核 ✓ —— 行为规范 T01~T20 ✓。

与 Go / Java / PHP / Rust **同口径** ✓（家族规范 ``TRACE-BEHAVIOR.md`` ✓）。

**零依赖** ✓ —— 不引 opentelemetry ✓ —— 与 ``middleware.opentelemetry``
（三方 SDK 集成 ✓）**并存** ✓ —— 那个管接 SDK ✓ 这个管家族内核口径 ✓。
"""

from __future__ import annotations

from pboot.kernel.observe.baggage import BAGGAGE_HEADER, Baggage
from pboot.kernel.observe.span import STATUS_ERROR, STATUS_OK, STATUS_UNSET, Span
from pboot.kernel.observe.trace_context import (
    FLAGS_SAMPLED,
    TRACE_HEADER,
    TraceContext,
    new_span_id,
    new_trace_id,
)
from pboot.kernel.observe.tracer import Tracer

__all__ = [
    "BAGGAGE_HEADER",
    "Baggage",
    "FLAGS_SAMPLED",
    "STATUS_ERROR",
    "STATUS_OK",
    "STATUS_UNSET",
    "Span",
    "TRACE_HEADER",
    "TraceContext",
    "Tracer",
    "new_span_id",
    "new_trace_id",
]

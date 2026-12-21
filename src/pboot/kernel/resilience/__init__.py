"""微服务治理组件 —— 行为规范 M01~M20 ✓。

熔断 / 限流 / 舱壁 / 重试 ✓ —— 与 Go / Java / PHP / Rust 语义一致 ✓
（家族规范见 gboot-cloud 仓的 docs/RESILIENCE-BEHAVIOR.md ✓）。
"""

from __future__ import annotations

from pboot.kernel.resilience.breaker import Breaker, BreakerOpenError, BreakerState
from pboot.kernel.resilience.bulkhead import Bulkhead
from pboot.kernel.resilience.limiter import Limiter
from pboot.kernel.resilience.retry import Retry

__all__ = [
    "Breaker",
    "BreakerOpenError",
    "BreakerState",
    "Bulkhead",
    "Limiter",
    "Retry",
]

"""分布式事务与锁 ✓ —— 行为规范 D01~D20 ✓。

与 Go / Java / PHP / Rust **同口径** ✓（家族规范 ``DISTRIBUTED-BEHAVIOR.md`` ✓）。

**零依赖** ✓ —— 不引 Seata ✓
"""

from __future__ import annotations

from pboot.kernel.distributed.lock import LockHandle, MemoryLock
from pboot.kernel.distributed.transaction import MemoryTxLog, Saga, Tcc

__all__ = ["LockHandle", "MemoryLock", "MemoryTxLog", "Saga", "Tcc"]

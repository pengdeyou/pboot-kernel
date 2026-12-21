"""并发隔离舱 —— 行为规范 M12~M13 ✓。

舱满 → **直接拒绝** ✓ 而不是排队等 ✓（保护下游 ✓）。
"""

from __future__ import annotations

import threading

__all__ = ["Bulkhead"]


class Bulkhead:
    """并发隔离舱 ✓（M12~M13 ✓）。

    :param limit: 最大并发数 ✓（M12 ✓）
    """

    def __init__(self, limit: int = 1) -> None:
        self.limit = limit if limit > 0 else 1
        self._in_use = 0
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        """占一个位 ✓（M12 ✓ 满员时返回 False ✓）。"""
        with self._lock:
            if self._in_use >= self.limit:
                return False
            self._in_use += 1
            return True

    def release(self) -> None:
        """归还一个位 ✓（M13 ✓ **不会变成负数** ✓）。"""
        with self._lock:
            if self._in_use > 0:
                self._in_use -= 1

    @property
    def in_use(self) -> int:
        """当前占用数 ✓。"""
        with self._lock:
            return self._in_use

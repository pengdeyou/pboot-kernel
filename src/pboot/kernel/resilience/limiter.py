"""令牌桶限流器 —— 行为规范 M08~M11 ✓。

统一用**令牌桶** ✓ —— 不是固定窗口计数器 ✓
（固定窗口在边界会放过双倍流量 ✓）。

按 key 隔离 ✓（M10 ✓）—— 每个来源一个桶 ✓。
"""

from __future__ import annotations

import time
from collections.abc import Callable

__all__ = ["Limiter"]


class Limiter:
    """令牌桶限流器 ✓（M08~M11 ✓）。

    :param rate: 每秒补充的令牌数 ✓（长期平均 ✓）
    :param burst: 桶容量 ✓（允许的突发 ✓）
    :param max_keys: 桶数上限 ✓（M11 ✓ 防内存涨 ✓）
    """

    def __init__(self, rate: float = 100, burst: int = 100, max_keys: int = 10000) -> None:
        self.rate = rate if rate > 0 else 100
        self.burst = float(burst) if burst > 0 else 100.0
        self.max_keys = max_keys if max_keys > 0 else 10000
        # key → (令牌数, 最后活跃时刻) ✓
        self._buckets: dict[str, tuple[float, float]] = {}

    def try_acquire(self, key: str = "default") -> bool:
        """尝试取 1 个令牌 ✓（M09 ✓）。"""
        return self.try_acquire_n(key, 1)

    def try_acquire_n(self, key: str, permits: int) -> bool:
        """尝试取 n 个令牌 ✓（M09 ✓ **要么全给要么不给** ✓）。

        :param key: 来源标识 ✓（M10 ✓）
        :param permits: 令牌数 ✓
        """
        if permits <= 0:
            return False
        now = time.monotonic()
        bucket = self._bucket_for(key, now)
        if bucket is None:
            # M11：超过上限且清理后仍超 → **直接放行** ✓
            # （限流是保护服务 ✓ 不能把自己变成拒绝服务目标 ✓）
            return True
        tokens, at = bucket
        refilled = tokens + self._refill(at, now)
        if refilled < permits:
            self._buckets[key] = (min(self.burst, refilled), now)
            return False
        self._buckets[key] = (refilled - permits, now)
        return True

    def available(self, key: str = "default") -> float:
        """当前可用令牌数 ✓（供监控 ✓）。"""
        now = time.monotonic()
        bucket = self._buckets.get(key)
        if bucket is None:
            return self.burst
        tokens, at = bucket
        return min(self.burst, tokens + self._refill(at, now))

    def cleanup(self, idle: float = 600.0) -> int:
        """清理长时间没动的桶 ✓（M11 ✓）。

        :param idle: 多久没动算过期（秒 ✓）
        :return: 清掉几个桶 ✓
        """
        now = time.monotonic()
        stale = [key for key, (_, at) in self._buckets.items() if now - at >= idle]
        for key in stale:
            self._buckets.pop(key, None)
        return len(stale)

    def _bucket_for(self, key: str, now: float) -> tuple[float, float] | None:
        """取（或建）某个来源的桶 ✓（M10 ✓ M11 ✓）。"""
        bucket = self._buckets.get(key)
        if bucket is not None:
            return bucket
        if len(self._buckets) >= self.max_keys:
            self.cleanup(600.0)
            if len(self._buckets) >= self.max_keys:
                return None
        created = (self.burst, now)
        self._buckets[key] = created
        return created

    def _refill(self, at: float, now: float) -> float:
        """按时间补充令牌 ✓（M08 ✓）。"""
        elapsed = now - at
        if elapsed <= 0:
            return 0.0
        return min(self.burst, elapsed * self.rate)

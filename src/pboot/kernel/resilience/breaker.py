"""熔断器（三态：CLOSED / OPEN / HALF_OPEN）—— 行为规范 M01~M07 ✓。

判定口径是**失败率 + 最小调用数** ✓（M02 ✓）—— 不是连续失败计数 ✓
（连续计数会被"成功一次就清零"骗过去 ✓）。

**没有后台定时线程** ✓ —— 状态在每次调用前**惰性推进** ✓（M04 ✓）。

熔断的目的不是「快速失败」本身，而是**不让已经坏掉的下游继续被压** ✓。
"""

from __future__ import annotations

import time
from typing import Callable, TypeVar

__all__ = ["Breaker", "BreakerState", "BreakerOpenError"]

T = TypeVar("T")


class BreakerState:
    """熔断状态 ✓。"""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half-open"


class BreakerOpenError(Exception):
    """熔断打开时抛出的异常 ✓（M07 ✓）。"""


class Breaker:
    """熔断器 ✓（M01~M07 ✓）。

    :param failure_rate_threshold: 失败率阈值百分比 ✓（M02 ✓）
    :param minimum_calls: 判定前的最小调用数 ✓（M02 ✓）
    :param cooldown_seconds: 打开持续时间（秒 ✓ M03 ✓）
    :param half_open_max_calls: 半开探针数 ✓（M05 ✓）
    """

    def __init__(
        self,
        failure_rate_threshold: int = 50,
        minimum_calls: int = 20,
        cooldown_seconds: int = 10,
        half_open_max_calls: int = 3,
    ) -> None:
        # M03：默认参数 ✓
        self.failure_rate_threshold = failure_rate_threshold if failure_rate_threshold > 0 else 50
        self.minimum_calls = minimum_calls if minimum_calls > 0 else 20
        self.cooldown_seconds = cooldown_seconds if cooldown_seconds > 0 else 10
        self.half_open_max_calls = half_open_max_calls if half_open_max_calls > 0 else 3
        self._state = BreakerState.CLOSED
        self._calls = 0
        self._failures = 0
        self._opened_at = 0.0
        self._probes = 0

    def allow(self) -> bool:
        """判断这次调用是否放行 ✓（M01 ✓ M04 ✓ M05 ✓ M07 ✓）。

        打开时返回 False ✓ —— **调用方不要打下游** ✓。
        """
        self._advance()
        if self._state == BreakerState.CLOSED:
            return True
        if self._state == BreakerState.OPEN:
            return False
        # 半开 ✓
        if self._probes >= self.half_open_max_calls:
            return False
        self._probes += 1
        return True

    def record_success(self) -> None:
        """记一次成功 ✓（M05 ✓ M06 ✓）。"""
        # M04：记结果前也**惰性推进** ✓（否则冷却期到了但状态还是 open ✗）
        self._advance()
        if self._state == BreakerState.HALF_OPEN:
            self._reset()
            self._state = BreakerState.CLOSED
            return
        if self._state == BreakerState.CLOSED:
            self._calls += 1
            # M02：失败率要**持续评估** ✓ —— 成功也可能是"最后一次触发" ✓
            if self._calls >= self.minimum_calls and (
                self._failures * 100 // self._calls >= self.failure_rate_threshold
            ):
                self._trip()

    def record_failure(self) -> None:
        """记一次失败 ✓（M02 ✓）。"""
        # M04：记结果前也**惰性推进** ✓
        self._advance()
        if self._state == BreakerState.HALF_OPEN:
            self._trip()
            return
        self._calls += 1
        self._failures += 1
        # M02：累计调用数 ≥ 最小调用数 **且** 失败率 ≥ 阈值 → 打开 ✓
        if self._calls >= self.minimum_calls and (
            self._failures * 100 // self._calls >= self.failure_rate_threshold
        ):
            self._trip()

    def state(self) -> str:
        """当前状态 ✓（读取时也**惰性推进** ✓ M04 ✓）。"""
        self._advance()
        return self._state

    @property
    def calls(self) -> int:
        """累计调用数 ✓。"""
        return self._calls

    @property
    def failures(self) -> int:
        """累计失败数 ✓。"""
        return self._failures

    def reset_state(self) -> None:
        """强制重置为 closed ✓（运维/测试用 ✓ M06 ✓）。"""
        self._reset()
        self._state = BreakerState.CLOSED

    def call(
        self,
        action: Callable[[], T],
        fallback: Callable[[], T] | None = None,
    ) -> T:
        """在熔断保护下执行 ✓（M07 ✓）。

        :param action: 实际操作 ✓
        :param fallback: 熔断打开时的兜底 ✓（None 则抛异常 ✓）
        """
        if not self.allow():
            if fallback is not None:
                return fallback()
            raise BreakerOpenError("熔断器已打开")
        try:
            result = action()
        except Exception:
            self.record_failure()
            raise
        self.record_success()
        return result

    def _advance(self) -> None:
        """惰性推进 ✓（M04 ✓）。"""
        if (
            self._state == BreakerState.OPEN
            and (time.monotonic() - self._opened_at) >= self.cooldown_seconds
        ):
            self._state = BreakerState.HALF_OPEN
            self._probes = 0

    def _trip(self) -> None:
        """打开熔断 ✓。"""
        self._state = BreakerState.OPEN
        self._opened_at = time.monotonic()
        self._probes = 0

    def _reset(self) -> None:
        """清空统计 ✓（M06 ✓）。"""
        self._calls = 0
        self._failures = 0
        self._probes = 0

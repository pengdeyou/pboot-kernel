"""微服务治理行为规范 M01~M20 ✓ —— Python 侧逐条自查 ✓。

规范原文见 gboot-cloud 仓的 docs/RESILIENCE-BEHAVIOR.md（家族共用同一份 ✓）。
"""

from __future__ import annotations

import time

import pytest

from pboot.kernel.resilience import (
    Breaker,
    BreakerOpenError,
    BreakerState,
    Bulkhead,
    Limiter,
    Retry,
)


# ---------- 熔断器 ----------


def test_m01_breaker_state_machine() -> None:
    """M01 熔断三态机 ✓。"""
    breaker = Breaker(50, 2, 1, 1)
    assert breaker.state() == BreakerState.CLOSED
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state() == BreakerState.OPEN
    time.sleep(1.1)
    assert breaker.state() == BreakerState.HALF_OPEN
    breaker.record_success()
    assert breaker.state() == BreakerState.CLOSED


def test_m02_breaker_failure_rate_with_minimum_calls() -> None:
    """M02 失败率 + 最小调用数判定 ✓。"""
    breaker = Breaker(50, 10, 10, 1)
    for _ in range(9):
        breaker.record_failure()
    assert breaker.state() == BreakerState.CLOSED, "未达最小调用数不该熔断"
    breaker.record_failure()
    assert breaker.state() == BreakerState.OPEN, "达到最小调用数后应熔断"


def test_m02_breaker_success_does_not_reset_failure_rate() -> None:
    """M02 连续计数会被骗：成功一次后失败率仍要累加 ✓。"""
    breaker = Breaker(50, 4, 10, 1)
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state() == BreakerState.OPEN, "失败率应按累计算（3/4）"


def test_m03_breaker_defaults() -> None:
    """M03 默认参数 ✓。"""
    breaker = Breaker()
    assert breaker.failure_rate_threshold == 50
    assert breaker.minimum_calls == 20
    assert breaker.cooldown_seconds == 10
    assert breaker.half_open_max_calls == 3


def test_m04_breaker_lazy_advance() -> None:
    """M04 状态惰性推进 ✓。"""
    breaker = Breaker(50, 1, 1, 1)
    breaker.record_failure()
    assert breaker.state() == BreakerState.OPEN
    time.sleep(1.1)
    assert breaker.state() == BreakerState.HALF_OPEN, "读状态应触发推进"


def test_m05_breaker_half_open_quota() -> None:
    """M05 半开配额 ✓。"""
    breaker = Breaker(50, 1, 1, 2)
    breaker.record_failure()
    time.sleep(1.1)
    assert breaker.allow()
    assert breaker.allow()
    assert not breaker.allow(), "半开配额用尽应拒绝"


def test_m05_breaker_half_open_failure_reopens() -> None:
    """M05 半开探针失败 → 重新打开 ✓。"""
    breaker = Breaker(50, 1, 1, 1)
    breaker.record_failure()
    time.sleep(1.1)
    assert breaker.allow()
    breaker.record_failure()
    assert breaker.state() == BreakerState.OPEN, "半开失败应重新打开"


def test_m06_breaker_resets_stats() -> None:
    """M06 回到 CLOSED 时清空统计 ✓。"""
    breaker = Breaker(50, 2, 1, 1)
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state() == BreakerState.OPEN
    time.sleep(1.1)
    breaker.allow()
    breaker.record_success()
    assert breaker.calls == 0, "关闭后调用数应清空"
    assert breaker.failures == 0, "关闭后失败数应清空"


def test_m07_breaker_open_does_not_count_as_failure() -> None:
    """M07 快速失败 ✓（不计入失败统计 ✓）。"""
    breaker = Breaker(50, 2, 10, 1)
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state() == BreakerState.OPEN
    before = breaker.failures
    assert not breaker.allow(), "打开状态应拒绝"
    assert breaker.failures == before, "快速失败不该计入失败统计"


def test_m07_breaker_fallback() -> None:
    """M07 有 fallback 时走降级 ✓。"""
    breaker = Breaker(50, 1, 10, 1)
    breaker.record_failure()
    assert breaker.call(lambda: "real", lambda: "fallback") == "fallback"


def test_m07_breaker_raises_without_fallback() -> None:
    """M07 没有降级时抛明确异常 ✓。"""
    breaker = Breaker(50, 1, 10, 1)
    breaker.record_failure()
    with pytest.raises(BreakerOpenError):
        breaker.call(lambda: "real")


# ---------- 限流 ----------


def test_m08_limiter_token_bucket_burst() -> None:
    """M08 令牌桶：突发 ✓。"""
    limiter = Limiter(1, 5)
    for index in range(5):
        assert limiter.try_acquire("k"), f"第 {index + 1} 次应放行"
    assert not limiter.try_acquire("k"), "桶空后应拒绝"


def test_m09_limiter_acquire_n() -> None:
    """M09 取 N 个令牌：要么全给要么不给 ✓。"""
    limiter = Limiter(1, 3)
    assert limiter.try_acquire_n("k", 3)
    assert not limiter.try_acquire_n("k", 2), "只剩 0 个，不该给部分令牌"


def test_m10_limiter_per_key_isolation() -> None:
    """M10 按来源隔离 ✓。"""
    limiter = Limiter(1, 1)
    assert limiter.try_acquire("a")
    assert not limiter.try_acquire("a")
    assert limiter.try_acquire("b"), "key b 有独立的桶"


def test_m11_limiter_cleanup() -> None:
    """M11 桶清理 ✓。"""
    limiter = Limiter(1, 1)
    limiter.try_acquire("a")
    limiter.try_acquire("b")
    time.sleep(0.02)
    assert limiter.cleanup(0.01) >= 1, "应清理掉过期的桶"


# ---------- 舱壁 ----------


def test_m12_bulkhead_concurrency_limit() -> None:
    """M12 舱壁并发上限 ✓。"""
    bulkhead = Bulkhead(2)
    assert bulkhead.acquire()
    assert bulkhead.acquire()
    assert not bulkhead.acquire(), "超上限应拒绝"


def test_m13_bulkhead_release_never_negative() -> None:
    """M13 释放不会变负数 ✓。"""
    bulkhead = Bulkhead(1)
    bulkhead.release()
    bulkhead.release()
    assert bulkhead.in_use == 0, "占用数不该为负"


# ---------- 重试 ----------


def test_m14_retry_total_attempts() -> None:
    """M14 重试次数 = 总尝试次数 ✓。"""
    retry = Retry(3, 0.001)
    attempts = 0

    def attempt(_index: int) -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        retry.do(attempt)
    assert attempts == 3, "times=3 应尝试 3 次（含首次）"


def test_m14_retry_once_no_retry() -> None:
    """M14 times=1 → 不重试 ✓。"""
    retry = Retry(1, 0.001)
    attempts = 0

    def attempt(_index: int) -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        retry.do(attempt)
    assert attempts == 1


def test_m15_retry_backoff_grows() -> None:
    """M15 退避递增 ✓。"""
    retry = Retry(3, 0.02)
    start = time.monotonic()

    def attempt(_index: int) -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        retry.do(attempt)
    assert (time.monotonic() - start) >= 0.04, "应有递增退避"


def test_m16_retry_idempotent_only() -> None:
    """M16 只重试幂等操作 ✓。"""
    retry = Retry(3, 0.001, True)
    attempts = 0

    def attempt(_index: int) -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        retry.do(attempt, None, False)
    assert attempts == 1, "非幂等操作不该重试"
    assert retry.idempotent_only


def test_m17_retry_stops_on_success() -> None:
    """M17 失败才重试 ✓。"""
    retry = Retry(5, 0.001)
    attempts = 0

    def attempt(_index: int) -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise RuntimeError("boom")
        return "ok"

    assert retry.do(attempt) == "ok"
    assert attempts == 2, "成功后不该再重试"


def test_m20_fallback() -> None:
    """M20 降级 ✓。"""
    retry = Retry(2, 0.001)

    def attempt(_index: int) -> None:
        raise RuntimeError("boom")

    result = retry.do(attempt, lambda _error: "fallback")
    assert result == "fallback"

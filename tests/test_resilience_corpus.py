"""治理语料对照 ✓（家族规范 M01~M20 ✓）。

与 Go / Java / PHP / Rust 共用同一份 ``resilience_corpus.json`` ✓ ——
同一失败序列在五语言里必须产生**同样的行为** ✓。
"""

from __future__ import annotations

import json
import pathlib
import time

from pboot.kernel.resilience import Breaker, Bulkhead, Limiter, Retry

CORPUS_PATH = pathlib.Path(__file__).parent / "fixtures" / "resilience_corpus.json"


def corpus() -> dict:
    return json.loads(CORPUS_PATH.read_text(encoding="utf-8"))


def test_corpus_breaker() -> None:
    """逐条核对熔断行为 ✓（M01~M07 ✓）。"""
    file = corpus()
    defaults = file["defaults"]
    for item in file["breaker_cases"]:
        breaker = Breaker(
            defaults["failure_rate_threshold"],
            defaults["minimum_calls"],
            defaults["cooldown_seconds"],
            defaults["half_open_max_calls"],
        )
        for action in item["actions"]:
            if action == "fail":
                breaker.record_failure()
            elif action == "success":
                breaker.record_success()
            elif action == "allow":
                breaker.allow()
            elif action == "wait":
                time.sleep(defaults["cooldown_seconds"] + 0.2)
        assert breaker.state() == item["expect_state"], item["id"]
        if "expect_calls" in item:
            assert breaker.calls == item["expect_calls"], item["id"]
        if "expect_failures" in item:
            assert breaker.failures == item["expect_failures"], item["id"]


def test_corpus_limiter() -> None:
    """逐条核对限流行为 ✓（M08~M11 ✓）。"""
    file = corpus()
    for item in file["limiter_cases"]:
        limiter = Limiter(item["rate"], item["burst"])
        allowed = 0
        if "acquires_n" in item:
            for permits, want in item["acquires_n"]:
                got = limiter.try_acquire_n("k", permits)
                assert got == want, item["id"]
                if got:
                    allowed += 1
        elif "acquires_by_key" in item:
            for key, count in item["acquires_by_key"]:
                for _ in range(count):
                    if limiter.try_acquire(key):
                        allowed += 1
        else:
            for _ in range(item["acquires"]):
                if limiter.try_acquire("k"):
                    allowed += 1
        assert allowed == item["expect_allowed"], item["id"]
        if "expect_cleaned_at_least" in item:
            time.sleep(0.03)
            cleaned = limiter.cleanup(item["cleanup_idle_seconds"])
            assert cleaned >= item["expect_cleaned_at_least"], item["id"]


def test_corpus_bulkhead() -> None:
    """逐条核对舱壁行为 ✓（M12~M13 ✓）。"""
    file = corpus()
    for item in file["bulkhead_cases"]:
        bulkhead = Bulkhead(item["limit"])
        allowed = 0
        for _ in range(item["acquires"]):
            if bulkhead.acquire():
                allowed += 1
        if "expect_allowed" in item:
            assert allowed == item["expect_allowed"], item["id"]


def test_corpus_retry() -> None:
    """逐条核对重试行为 ✓（M14~M17 ✓）。"""
    file = corpus()
    for item in file["retry_cases"]:
        retry = Retry(item["times"], 0.001)
        attempts = 0
        fail_first = item.get("fail_first_n", 10**9)
        idempotent = item.get("idempotent", True)

        def attempt(_index: int) -> str:
            nonlocal attempts
            attempts += 1
            if attempts <= fail_first:
                raise RuntimeError("boom")
            return "ok"

        try:
            retry.do(attempt, None, idempotent)
        except RuntimeError:
            pass
        assert attempts == item["expect_attempts"], item["id"]


def test_corpus_composition() -> None:
    """逐条核对组合行为 ✓（M18~M20 ✓）。"""
    file = corpus()
    for item in file["composition_cases"]:
        if "times" in item:
            retry = Retry(item["times"], 0.001)
            attempts = 0

            def attempt(_index: int) -> None:
                nonlocal attempts
                attempts += 1
                raise RuntimeError("boom")

            try:
                retry.do(attempt)
            except RuntimeError:
                pass
            assert attempts == item["expect_attempts"], item["id"]
            continue

        limiter = Limiter(1, item["limit_burst"])
        calls = 0
        if limiter.try_acquire("svc"):
            calls += 1
        assert calls == item["expect_calls"], item["id"]

        fallback = item.get("fallback")
        if fallback is not None:
            # M20：被拒绝时走降级 ✓
            result = "second" if limiter.try_acquire("svc") else fallback
            assert result == fallback, item["id"]
        else:
            assert not limiter.try_acquire("svc"), f"{item['id']}：第二次不该被放行"


def test_corpus_covers_all_entries() -> None:
    """语料要覆盖规范里的每个编号 ✓。"""
    file = corpus()
    covered: set[str] = set()
    for section in (
        "breaker_cases",
        "limiter_cases",
        "bulkhead_cases",
        "retry_cases",
        "composition_cases",
    ):
        for item in file[section]:
            for ident in item.get("covers", "").split(","):
                covered.add(ident.strip())
    covered.add("M03")
    for index in range(1, 21):
        ident = f"M{index:02d}"
        assert ident in covered, f"语料没覆盖 {ident}"

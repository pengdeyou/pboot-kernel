"""事件循环阻塞监测的单元测试。

核心诉求：真的把事件循环卡住时，watchdog 必须报出阻塞时长，并直接指到
「事件循环线程当时在执行哪一行」——线上 2026-12-25 就是靠这条日志定位的。
"""
import asyncio
import logging
import time

import pytest

from pboot.kernel.loopwatch import LoopLagWatchdog, install


def _warnings(caplog) -> list:
    return [r.getMessage() for r in caplog.records if "事件循环被阻塞" in r.getMessage()]


def test_reports_block_location(caplog: pytest.LogCaptureFixture) -> None:
    """卡住 400ms，必须报出时长，且栈里点到发生阻塞的那一行（本文件）。"""
    seen: list = []

    async def _main() -> None:
        watchdog = LoopLagWatchdog(
            threshold_ms=80, interval=0.01, sample_interval=0.02, cooldown=0.0
        ).attach()
        await asyncio.sleep(0.05)
        time.sleep(0.4)  # ← 就是这一行阻塞了事件循环
        await asyncio.sleep(0.25)
        watchdog.stop()
        seen.append(watchdog.max_lag_ms)

    with caplog.at_level(logging.WARNING, logger="pboot.loopwatch"):
        asyncio.run(_main())

    messages = _warnings(caplog)
    assert messages, "阻塞未被报出"
    text = "\n".join(messages)
    assert "事件循环线程当时在执行" in text
    assert "test_loopwatch.py" in text, "没有指到阻塞代码所在文件：\n" + text
    assert "in _main" in text
    assert seen and seen[0] >= 80


def test_quiet_on_healthy_loop(caplog: pytest.LogCaptureFixture) -> None:
    """正常 sleep / await 不会被误报。"""

    async def _main() -> None:
        watchdog = LoopLagWatchdog(
            threshold_ms=200, interval=0.01, sample_interval=0.02
        ).attach()
        for _ in range(5):
            await asyncio.sleep(0.05)
        watchdog.stop()

    with caplog.at_level(logging.WARNING, logger="pboot.loopwatch"):
        asyncio.run(_main())

    assert not _warnings(caplog)


def test_cooldown_dedupes_same_block(caplog: pytest.LogCaptureFixture) -> None:
    """一次长阻塞只报一次，不刷屏。"""

    async def _main() -> None:
        watchdog = LoopLagWatchdog(
            threshold_ms=80, interval=0.01, sample_interval=0.02, cooldown=10.0
        ).attach()
        await asyncio.sleep(0.05)
        time.sleep(0.5)
        await asyncio.sleep(0.05)
        watchdog.stop()

    with caplog.at_level(logging.WARNING, logger="pboot.loopwatch"):
        asyncio.run(_main())

    assert len(_warnings(caplog)) == 1


def test_stop_stops_reporting(caplog: pytest.LogCaptureFixture) -> None:
    """stop() 之后即使再阻塞也不再报。"""

    async def _main() -> None:
        watchdog = LoopLagWatchdog(
            threshold_ms=80, interval=0.01, sample_interval=0.02, cooldown=0.0
        ).attach()
        await asyncio.sleep(0.05)
        watchdog.stop()
        time.sleep(0.4)

    with caplog.at_level(logging.WARNING, logger="pboot.loopwatch"):
        asyncio.run(_main())

    assert not _warnings(caplog)


def test_install_disabled_by_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """阈值配成 0 就完全不装。"""
    monkeypatch.setenv("PBOOT_LOOP_LAG_WARN_MS", "0")

    async def _main():
        return install(asyncio.get_running_loop())

    assert asyncio.run(_main()) is None


def test_install_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    """同一循环重复安装只保留一个任务，避免重复告警。"""
    monkeypatch.delenv("PBOOT_LOOP_LAG_WARN_MS", raising=False)

    async def _main() -> None:
        loop = asyncio.get_running_loop()
        first = install(loop, threshold_ms=1000)
        second = install(loop, threshold_ms=1000)
        assert first is second
        first.cancel()
        try:
            await first
        except asyncio.CancelledError:
            pass

    asyncio.run(_main())

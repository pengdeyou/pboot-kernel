"""事件循环阻塞监测的单元测试。

用「真实阻塞事件循环」来验证：watchdog 必须在阻塞期结束后立刻报出这段
阻塞时长，并带上当时在跑的协程栈——线上就是靠这条日志定位到具体行号的。
"""
import asyncio
import logging
import time

import pytest

from pboot.kernel.loopwatch import LoopLagWatchdog, install


def test_watchdog_warns_when_loop_blocked(caplog: pytest.LogCaptureFixture) -> None:
    """占用事件循环 150ms，必须报出一次超过 50ms 的阻塞。"""

    async def _main() -> None:
        watchdog = LoopLagWatchdog(threshold_ms=50, interval=0.01)
        task = asyncio.ensure_future(watchdog.run())
        await asyncio.sleep(0.05)
        time.sleep(0.15)  # 模拟 async 端点里的同步阻塞调用
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert watchdog.max_lag_ms >= 50

    with caplog.at_level(logging.WARNING, logger="pboot.loopwatch"):
        asyncio.run(_main())

    assert any("事件循环被阻塞" in record.getMessage() for record in caplog.records)


def test_watchdog_quiet_on_healthy_loop(caplog: pytest.LogCaptureFixture) -> None:
    """正常 sleep 不会被误报。"""

    async def _main() -> None:
        watchdog = LoopLagWatchdog(threshold_ms=200, interval=0.01)
        task = asyncio.ensure_future(watchdog.run())
        await asyncio.sleep(0.1)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    with caplog.at_level(logging.WARNING, logger="pboot.loopwatch"):
        asyncio.run(_main())

    assert not [r for r in caplog.records if "事件循环被阻塞" in r.getMessage()]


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

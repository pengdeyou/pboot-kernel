"""事件循环阻塞监测（Loop Lag Watchdog）。

为什么需要它
------------
pboot 的 ``async`` 端点跑在事件循环线程里。只要有人在里面做了同步阻塞调用
（同步 ORM 取连接、requests/urllib、time.sleep、大文件 IO），整个进程的
HTTP 与 WebSocket 会一起停摆：这期间所有请求都没有响应，CPU 却接近 0，
日志里也没有异常——事后只能靠 py-spy 之类工具抓栈。

2026-12-25 的线上事故就是这样：``/api/iot/ws`` 在 async 端点里同步取数据库
连接，连接池被打满后每次等 30 秒，全站 ``/api`` 超时、App 语音入口被误判成
「未配置」，二十多分钟才定位到具体行号。

这个模块在事件循环里挂一个心跳任务：每 ``interval`` 醒一次，实测「应该醒来的
时间」与「实际醒来的时间」之差。超过阈值就打一条 WARNING，并附上当时所有协程
的栈，一眼能看出是谁卡住了循环。

开关
----
``PBOOT_LOOP_LAG_WARN_MS``
    阈值（毫秒），默认 ``1000``；设为 ``0`` 关闭监测。
``PBOOT_LOOP_LAG_STACKS``
    是否为 ``0`` 时只报阻塞时长、不打印协程栈（默认开启打印）。

开销：正常情况下每 250ms 一次 ``sleep``，几乎为零；只有真的发生阻塞时才去
抓栈，且最多抓 ``_MAX_TASKS`` 个协程。
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Optional

logger = logging.getLogger("pboot.loopwatch")

DEFAULT_INTERVAL = 0.25
DEFAULT_THRESHOLD_MS = 1000
_MAX_TASKS = 20
_MAX_FRAMES = 6
_ATTR = "_pboot_loopwatch_task"


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _format_task_stacks(loop: asyncio.AbstractEventLoop) -> str:
    """把当前未完成的协程栈压缩成几行文本（只在检测到阻塞时调用）。"""
    try:
        tasks = [t for t in asyncio.all_tasks(loop) if not t.done()]
    except RuntimeError:  # 循环已关闭
        return ""
    tasks.sort(key=lambda t: str(t.get_name() or ""))
    out: list[str] = []
    for task in tasks[:_MAX_TASKS]:
        try:
            frames = task.get_stack(limit=_MAX_FRAMES)
        except Exception:  # noqa: BLE001 —— 抓栈失败不能影响告警
            continue
        if not frames:
            continue
        out.append("  task=%r" % (task.get_name(),))
        for frame in frames[::-1]:
            code = frame.f_code
            out.append(
                "    %s:%s in %s"
                % (code.co_filename, frame.f_lineno, code.co_name)
            )
    if len(tasks) > _MAX_TASKS:
        out.append("  ...（共 %d 个协程，只列前 %d 个）" % (len(tasks), _MAX_TASKS))
    return "\n".join(out)


class LoopLagWatchdog:
    """事件循环心跳：发现阻塞就告警并打印当时在跑的协程栈。"""

    def __init__(
        self,
        threshold_ms: int = DEFAULT_THRESHOLD_MS,
        interval: float = DEFAULT_INTERVAL,
        stacks: bool = True,
        log: Optional[logging.Logger] = None,
    ) -> None:
        self.threshold_ms = int(threshold_ms)
        self.interval = max(0.001, float(interval))
        self.stacks = bool(stacks)
        self.log = log or logger
        self.max_lag_ms: float = 0.0

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        interval = self.interval
        last = loop.time()
        while True:
            await asyncio.sleep(interval)
            now = loop.time()
            # 减去本次 sleep 的应有时长，剩下的就是事件循环被占用的时间
            lag = now - last - interval
            last = now
            if lag <= 0:
                continue
            lag_ms = lag * 1000.0
            if lag_ms >= self.threshold_ms:
                self.max_lag_ms = max(self.max_lag_ms, lag_ms)
                self.warn(lag_ms, loop)

    def warn(self, lag_ms: float, loop: asyncio.AbstractEventLoop) -> None:
        msg = (
            "[pboot] 事件循环被阻塞 %.0f ms（阈值 %d ms）："
            "这段时间同进程的 HTTP/WebSocket 全部无法处理，"
            "通常是 async 端点里做了同步阻塞调用（同步 DB/HTTP/sleep）"
            % (lag_ms, self.threshold_ms)
        )
        if self.stacks:
            stacks = _format_task_stacks(loop)
            if stacks:
                msg = msg + "\n当时还在跑的协程：\n" + stacks
        self.log.warning(msg)


def install(
    loop: Optional[asyncio.AbstractEventLoop] = None,
    *,
    threshold_ms: Optional[int] = None,
    interval: float = DEFAULT_INTERVAL,
) -> Any:
    """在指定（或当前）事件循环上装看门狗，重复调用返回同一个 task。

    ``PBOOT_LOOP_LAG_WARN_MS=0`` 时直接返回 ``None``，完全不装。
    """
    th = (
        _env_int("PBOOT_LOOP_LAG_WARN_MS", DEFAULT_THRESHOLD_MS)
        if threshold_ms is None
        else int(threshold_ms)
    )
    if th <= 0:
        return None
    stacks = _env_int("PBOOT_LOOP_LAG_STACKS", 1) != 0
    loop = loop or asyncio.get_event_loop()
    existing = getattr(loop, _ATTR, None)
    if existing is not None and not existing.done():
        return existing
    task = loop.create_task(
        LoopLagWatchdog(th, interval, stacks).run(), name="pboot-loopwatch"
    )
    setattr(loop, _ATTR, task)
    # 用 print 而不是 logger.debug：启动期 logging 未必配好，这条要能在服务日志里看到
    print(
        "[pboot] 事件循环阻塞监测已开启（阈值 %d ms，PBOOT_LOOP_LAG_WARN_MS=0 关闭）" % th,
        flush=True,
    )
    return task

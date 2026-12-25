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

它怎么工作
----------
两件东西配合：

1. 事件循环里的心跳协程 ``_beat_loop``：每 ``interval`` 醒一次刷新一个时间戳。
2. 一个独立的后台线程 ``_watch``：每 ``sample_interval`` 检查时间戳是否过期。

心跳过期说明事件循环线程没在跑 Python 协程——这时后台线程可以用
``sys._current_frames()`` 直接把**事件循环线程当时的调用栈**抓下来，指到
具体文件行号。只用协程栈是不够的：阻塞时其他协程都停在 await 上，真正的
元凶往往排在 ``_MAX_TASKS`` 之外，看起来一片正常（2026-12-25 第一次上线
这个模块时就踩过这个坑）。

开关
----
``PBOOT_LOOP_LAG_WARN_MS``
    阈值（毫秒），默认 ``1000``；设为 ``0`` 关闭监测。
``PBOOT_LOOP_LAG_STACKS``
    设为 ``0`` 时只报阻塞时长、不打印栈（默认打印）。

开销：心跳是一次 ``sleep``；后台线程默认每 100ms 做一次 ``monotonic()``
比较，只有超阈值时才抓栈，且同一处阻塞在 ``cooldown`` 内只报一次。
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
from typing import Any, Optional

logger = logging.getLogger("pboot.loopwatch")

DEFAULT_INTERVAL = 0.25
DEFAULT_SAMPLE_INTERVAL = 0.1
DEFAULT_THRESHOLD_MS = 1000
DEFAULT_COOLDOWN = 3.0
_MAX_TASKS = 8
_MAX_FRAMES = 8
_MAX_BLOCK_FRAMES = 14
_ATTR = "_pboot_loopwatch_watchdog"

# 这些帧只是「事件循环调度壳」，对定位没帮助，报告里去掉
_NOISE_SUFFIXES = (
    "asyncio/base_events.py",
    "asyncio/events.py",
    "asyncio/selector_events.py",
    "selectors.py",
    "threading.py",
)
_NOISE_NAMES = frozenset(
    {"_run_once", "run_forever", "run", "_run", "select", "_process_events", "main"}
)


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _is_noise(frame) -> bool:
    code = frame.f_code
    filename = code.co_filename.replace("\\", "/")
    if any(filename.endswith(s) for s in _NOISE_SUFFIXES):
        return True
    return code.co_name in _NOISE_NAMES


def _format_block_stack(frames: list) -> str:
    """把事件循环线程的调用栈格式化成「最内层在最下面」的几行。"""
    kept = [f for f in frames if not _is_noise(f)][-_MAX_BLOCK_FRAMES:]
    out: list[str] = []
    for frame in kept:
        code = frame.f_code
        out.append(
            "    %s:%s in %s" % (code.co_filename, frame.f_lineno, code.co_name)
        )
    return "\n".join(out)


def _format_task_stacks(loop: asyncio.AbstractEventLoop) -> str:
    """把当前未完成的协程栈压缩成几行文本（只在检测到阻塞时调用）。"""
    try:
        tasks = [t for t in asyncio.all_tasks(loop) if not t.done()]
    except RuntimeError:  # 循环已关闭
        return ""
    out: list[str] = []
    for task in tasks[:_MAX_TASKS]:
        try:
            frames = task.get_stack(limit=_MAX_FRAMES)
        except Exception:  # noqa: BLE001 —— 抓栈失败不能影响告警
            continue
        if not frames:
            continue
        code = frames[-1].f_code
        out.append(
            "  task=%r 停在 %s:%s in %s"
            % (task.get_name(), code.co_filename, frames[-1].f_lineno, code.co_name)
        )
    if len(tasks) > _MAX_TASKS:
        out.append("  ...（共 %d 个协程，只列前 %d 个）" % (len(tasks), _MAX_TASKS))
    return "\n".join(out)


class LoopLagWatchdog:
    """心跳协程 + 采样线程：发现阻塞就报时长，并打印循环线程当时在执行哪一行。"""

    def __init__(
        self,
        threshold_ms: int = DEFAULT_THRESHOLD_MS,
        interval: float = DEFAULT_INTERVAL,
        stacks: bool = True,
        log: Optional[logging.Logger] = None,
        sample_interval: float = DEFAULT_SAMPLE_INTERVAL,
        cooldown: float = DEFAULT_COOLDOWN,
    ) -> None:
        self.threshold_ms = int(threshold_ms)
        self.interval = max(0.001, float(interval))
        self.sample_interval = max(0.01, float(sample_interval))
        self.cooldown = max(0.0, float(cooldown))
        self.stacks = bool(stacks)
        self.log = log or logger
        self.max_lag_ms: float = 0.0
        self._beat: float = time.monotonic()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_tid: int = 0
        self._stop = threading.Event()
        self._last_report = 0.0
        self._task: Optional[asyncio.Task] = None
        self._thread: Optional[threading.Thread] = None

    # ---------------- 生命周期 ----------------

    def attach(self, loop: Optional[asyncio.AbstractEventLoop] = None) -> "LoopLagWatchdog":
        """在当前（或指定）事件循环上启用监测，幂等。"""
        loop = loop or asyncio.get_event_loop()
        self._loop = loop
        self._loop_tid = threading.get_ident()
        self._beat = time.monotonic()
        self._stop.clear()
        if self._task is None or self._task.done():
            self._task = loop.create_task(self._beat_loop(), name="pboot-loopwatch")
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._watch, name="pboot-loopwatch-sampler", daemon=True
            )
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        task = self._task
        if task is not None and not task.done():
            try:
                task.cancel()
            except Exception:  # noqa: BLE001
                pass
        self._task = None

    @property
    def task(self) -> Optional[asyncio.Task]:
        return self._task

    # ---------------- 心跳 / 采样 ----------------

    async def _beat_loop(self) -> None:
        interval = self.interval
        while True:
            self._beat = time.monotonic()
            await asyncio.sleep(interval)

    async def run(self) -> None:
        """兼容旧用法的协程入口：只做心跳刷新（采样由后台线程负责）。"""
        await self._beat_loop()

    def _watch(self) -> None:
        while not self._stop.wait(self.sample_interval):
            lag = time.monotonic() - self._beat
            if lag * 1000.0 < self.threshold_ms:
                continue
            now = time.monotonic()
            if now - self._last_report < self.cooldown:
                continue
            self._last_report = now
            try:
                self.warn(lag * 1000.0, self._loop)
            except Exception:  # noqa: BLE001 —— 监测自身绝不能把进程搞挂
                pass

    # ---------------- 报告 ----------------

    def loop_thread_stack(self) -> list:
        """抓事件循环线程当前调用栈（帧列表，外层在前）。"""
        frame = sys._current_frames().get(self._loop_tid)
        frames: list = []
        while frame is not None:
            frames.append(frame)
            frame = frame.f_back
        frames.reverse()
        return frames

    def warn(self, lag_ms: float, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        self.max_lag_ms = max(self.max_lag_ms, lag_ms)
        msg = (
            "[pboot] 事件循环被阻塞 %.0f ms（阈值 %d ms）："
            "这段时间同进程的 HTTP/WebSocket 全部无法处理，"
            "通常是 async 端点里做了同步阻塞调用（同步 DB/HTTP/sleep）"
            % (lag_ms, self.threshold_ms)
        )
        if self.stacks:
            frames = self.loop_thread_stack()
            block = _format_block_stack(frames)
            if block:
                msg = msg + "\n事件循环线程当时在执行（最内层在最后一行）：\n" + block
            loop = loop or self._loop
            if loop is not None:
                tasks = _format_task_stacks(loop)
                if tasks:
                    msg = msg + "\n当时还在跑的协程：\n" + tasks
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
    if existing is not None and existing.task is not None and not existing.task.done():
        return existing.task
    watchdog = LoopLagWatchdog(th, interval, stacks).attach(loop)
    setattr(loop, _ATTR, watchdog)
    # 用 print 而不是 logger.debug：启动期 logging 未必配好，这条要能在服务日志里看到
    print(
        "[pboot] 事件循环阻塞监测已开启（阈值 %d ms，PBOOT_LOOP_LAG_WARN_MS=0 关闭）" % th,
        flush=True,
    )
    return watchdog.task

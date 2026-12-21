"""分布式锁（进程内实现，零依赖）—— 行为规范 D01~D06 ✓。

语义 ✓：

- D01：拿不到就**直接拒** ✓ 不排队等 ✓
- D02：释放通过句柄 ✓ **恰好一次** ✓ 重复释放不会变负 ✓
- D03：每把锁有 **TTL** ✓ 持有者崩溃后自动过期 ✓（防死锁 ✓）
- D04：**不可重入** ✓ 同一 key 再拿一次 → 失败 ✓
- D05：按 **key** 隔离 ✓ 不同 key 互不干扰 ✓
- D06：锁的可见性 ✓ 查询与获取共用同一份状态 ✓

**注意**：多副本部署时每个副本各算各的 ✓ —— 真分布式锁要接 Redis ✓
（接口已留好 ✓ 实现自己接 ✓）。
"""

from __future__ import annotations

import secrets
import threading
import time

__all__ = ["MemoryLock", "LockHandle"]


class LockHandle:
    """锁的句柄 ✓ —— 行为规范 D02 ✓。

    释放通过句柄 ✓（**恰好一次** ✓ 重复释放是**无操作** ✓ 不抛错 ✓）。
    """

    __slots__ = ("_lock", "_key", "_token", "_released")

    def __init__(self, lock: "MemoryLock", key: str, token: str) -> None:
        self._lock = lock
        self._key = key
        self._token = token
        self._released = False

    @property
    def key(self) -> str:
        """锁的键 ✓。"""
        return self._key

    def unlock(self) -> None:
        """释放锁 ✓（D02 ✓ —— **恰好一次** ✓ 重复释放无操作 ✓）。"""
        if self._released:
            # D02：重复释放**无操作** ✓ 不抛错 ✓
            return
        self._released = True
        self._lock._release(self._key, self._token)


class MemoryLock:
    """分布式锁 ✓（D01~D06 ✓）。

    :param ttl: 锁的存活时长（秒 ✓ D03 ✓）
    """

    def __init__(self, ttl: float = 30.0) -> None:
        self.ttl = ttl
        self._held: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def try_lock(self, key: str) -> LockHandle | None:
        """试拿锁 ✓（D01 ✓ —— 拿不到返回 None ✓）。

        :param key: 锁的键 ✓
        :return: 句柄 ✓；拿不到时为 None ✓
        """
        with self._lock:
            self._expire(key)
            if key in self._held:
                # D04：**不可重入** ✓
                return None
            token = secrets.token_hex(8)
            self._held[key] = (time.monotonic(), token)
            return LockHandle(self, key, token)

    def lock(self, key: str, timeout: float | None = None) -> LockHandle | None:
        """阻塞拿锁 ✓（D01 ✓ —— 带超时 ✓）。

        :param key: 锁的键 ✓
        :param timeout: 最长等待秒数 ✓（None = 一直等 ✓）
        :return: 句柄 ✓；超时返回 None ✓
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            handle = self.try_lock(key)
            if handle is not None:
                return handle
            if deadline is not None and time.monotonic() >= deadline:
                return None
            time.sleep(0.001)

    def locked(self, key: str) -> bool:
        """该键是否被锁着 ✓（D06 ✓）。"""
        with self._lock:
            self._expire(key)
            return key in self._held

    def expire(self, key: str) -> None:
        """手动推进租约到**已过期** ✓（D03 ✓ —— 模拟持有者崩溃 ✓ 不用真等 ✓）。

        :param key: 锁的键 ✓
        """
        with self._lock:
            entry = self._held.get(key)
            if entry is None:
                return
            # 把持有时间推到过去 ✓ → 下次检查判定为已过期 ✓
            self._held[key] = (time.monotonic() - self.ttl - 1.0, entry[1])

    def _release(self, key: str, token: str) -> None:
        """释放 ✓（D02 ✓ —— 只释放**自己持有的** ✓）。"""
        with self._lock:
            entry = self._held.get(key)
            if entry is None:
                return
            # D02：只释放自己那把 ✓（不能误删别人的锁 ✓）
            if entry[1] != token:
                return
            del self._held[key]

    def _expire(self, key: str) -> None:
        """清理过期锁 ✓（D03 ✓）。"""
        entry = self._held.get(key)
        if entry is None:
            return
        if time.monotonic() - entry[0] >= self.ttl:
            del self._held[key]

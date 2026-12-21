"""重试策略 —— 行为规范 M14~M17 ✓。

**times 是总尝试次数** ✓（含首次 ✓ M14 ✓）—— times=1 表示不重试 ✓。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

__all__ = ["Retry"]

T = TypeVar("T")


class Retry:
    """重试策略 ✓（M14~M17 ✓）。

    :param times: **总尝试次数**（含首次 ✓ M14 ✓）
    :param backoff: 初始退避（秒 ✓ M15 ✓）
    :param idempotent_only: 只对幂等操作重试 ✓（M16 ✓ 默认 True ✓）
    """

    def __init__(
        self,
        times: int = 3,
        backoff: float = 0.05,
        idempotent_only: bool = True,
    ) -> None:
        self.times = times if times > 0 else 1
        self.backoff = backoff if backoff > 0 else 0.05
        self.idempotent_only = idempotent_only

    def do(
        self,
        attempt: Callable[[int], T],
        fallback: Callable[[BaseException | None], T] | None = None,
        idempotent: bool = True,
    ) -> T:
        """按策略执行 ✓（M14~M17 ✓）。

        :param attempt: 每次真正执行的函数 ✓（参数是第几次 ✓）
        :param fallback: 全失败后的兜底 ✓（可为 None ✓）
        :param idempotent: 本次操作是否幂等 ✓（非幂等且只重试幂等 → 不重试 ✓ M16 ✓）
        """
        # M16：只重试幂等操作 ✓（非幂等 → 只跑一次 ✓）
        attempts = 1 if (self.idempotent_only and not idempotent) else self.times
        last_error: BaseException | None = None
        for index in range(attempts):
            if index > 0:
                # M15：退避**递增** ✓（指数退避 ✓）
                shift = min(index - 1, 20)
                time.sleep(self.backoff * (1 << shift))
            try:
                return attempt(index)
            except Exception as error:
                # M17：失败才重试 ✓
                last_error = error
        if fallback is not None:
            return fallback(last_error)
        if last_error is not None:
            raise last_error
        raise RuntimeError("重试策略未执行任何尝试")

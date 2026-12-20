from __future__ import annotations

from typing import Any

__all__ = ["CancellationToken", "RequestCancelledError"]


class RequestCancelledError(Exception):
    """请求已取消（客户端断开 ✓ —— 行为规范 W23 ✓）。

    客户端断开后**下游调用应当跟着中止** ✓ —— 数据库查询 / HTTP 调用
    白跑一遍就是纯浪费（连接、锁、带宽都搭进去了）。
    """


class CancellationToken:
    """请求取消令牌（行为规范 W23 ✓）。

    用法：

    1. 框架给每个请求挂一个令牌 ✓（``request.state["cancel_token"]`` ✓）
    2. 服务器层检测到客户端断开时调 :meth:`cancel` ✓
    3. **下游组件开工前先问一句** ✓：:meth:`raise_if_cancelled` ✓

    这样「客户端断开 → 上下文取消 → 下游跟着取消」是一条链 ✓
    而不是让每个下游组件各自去轮询连接状态 ✓。
    """

    __slots__ = ("_cancelled", "_reason")

    def __init__(self) -> None:
        self._cancelled = False
        self._reason: str = ""

    def cancel(self, reason: str = "客户端断开") -> None:
        """标记取消（幂等 ✓）。

        :param reason: 取消原因（便于日志 ✓）
        """
        self._cancelled = True
        self._reason = reason

    @property
    def cancelled(self) -> bool:
        """是否已取消。"""
        return self._cancelled

    @property
    def reason(self) -> str:
        """取消原因。"""
        return self._reason

    def raise_if_cancelled(self) -> None:
        """已取消就抛异常（下游组件开工前先问一句 ✓）。

        :raises RequestCancelledError: 上下文已取消 ✓
        """
        if self._cancelled:
            raise RequestCancelledError(self._reason or "请求已取消")

    def __repr__(self) -> str:
        return f"CancellationToken(cancelled={self._cancelled}, reason={self._reason!r})"

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, CancellationToken) and other._cancelled == self._cancelled

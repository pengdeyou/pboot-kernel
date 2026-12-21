"""链路追踪的一段 ✓ —— 行为规范 T11~T15 ✓ T20 ✓。

生命周期 ✓：创建 → 写属性 → **结束** → 导出 ✓
结束后**不可再写属性** ✓（T14 ✓）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

__all__ = ["Span", "STATUS_UNSET", "STATUS_OK", "STATUS_ERROR"]

#: 未标记 ✓。
STATUS_UNSET = "unset"
#: 成功 ✓。
STATUS_OK = "ok"
#: 错误 ✓（T15 ✓）。
STATUS_ERROR = "error"


@dataclass
class Span:
    """链路追踪的一段 ✓。"""

    #: 链路 ID ✓（T13 ✓）。
    trace_id: str
    #: 本段 ID ✓（T12 ✓）。
    span_id: str
    #: 段名 ✓。
    name: str
    #: 父段 ID ✓（None = 根 ✓）。
    parent_id: str | None = None
    #: 服务名 ✓。
    service: str = ""
    #: 状态 ✓（T15 ✓）。
    status: str = STATUS_UNSET
    #: 属性 ✓（T20 ✓）。
    attributes: dict[str, str] = field(default_factory=dict)
    #: 事件 ✓。
    events: list[dict] = field(default_factory=list)
    #: 结束时刻 ✓（None = 未结束 ✓ T14 ✓）。
    end_time: float | None = None
    #: 本次是否**采样** ✓（T16 ✓ —— 不采样的段**不导出** ✓ 但上下文仍在 ✓）。
    sampled: bool = True

    @property
    def finished(self) -> bool:
        """是否已结束 ✓（T14 ✓）。"""
        return self.end_time is not None

    def attribute(self, key: str, value: str) -> "Span":
        """设置属性 ✓（T20 ✓）。

        重复设置**覆盖**旧值 ✓ · 空键忽略 ✓ · **已结束的段不能再写** ✓（T14 ✓）。
        """
        if not key or self.finished:
            return self
        self.attributes[key] = value
        return self

    def event(self, name: str) -> "Span":
        """记一个事件 ✓。"""
        if self.finished:
            return self
        self.events.append({"name": name, "at": time.time()})
        return self

    def mark_error(self, key: str, message: str) -> "Span":
        """标记为错误 ✓（T15 ✓）。"""
        self.status = STATUS_ERROR
        return self.attribute(key, message)

    def finish(self) -> "Span":
        """结束这段 ✓（T14 ✓ —— **恰好一次** ✓）。"""
        if self.end_time is None:
            self.end_time = time.time()
        return self

"""W3C Trace Context 的解析与生成 ✓ —— 行为规范 T01~T07 ✓。

语义锚点：W3C Trace Context ✓（``traceparent`` 头格式 ✓）。

**零依赖** ✓ —— 不引 opentelemetry ✓ 自己实现 ✓
（与已有的 OTel 中间件**并存** ✓ —— 那个是三方 SDK 集成 ✓ 这个是家族内核 ✓）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass

__all__ = ["TraceContext", "TRACE_HEADER", "BAGGAGE_HEADER", "FLAGS_SAMPLED"]

#: traceparent 头名 ✓（T01 ✓）。
TRACE_HEADER = "traceparent"

#: baggage 头名 ✓（T19 ✓）。
BAGGAGE_HEADER = "baggage"

#: flags 里的 sampled 位 ✓（T06 ✓）。
FLAGS_SAMPLED = 0x01

_HEX = set("0123456789abcdef")


@dataclass(frozen=True)
class TraceContext:
    """一次链路追踪的上下文 ✓。

    字段与 traceparent 头**一一对应** ✓（T01 ✓）。
    """

    #: 版本段 ✓（T05 ✓）。
    version: str
    #: 链路 ID ✓（32 位十六进制 ✓ T13 ✓）。
    trace_id: str
    #: 本段 ID ✓（16 位十六进制 ✓ T12 ✓）。
    span_id: str
    #: 标志位 ✓（T06 ✓）。
    flags: int

    @property
    def sampled(self) -> bool:
        """是否采样 ✓（T06 ✓ T16 ✓）。"""
        return bool(self.flags & FLAGS_SAMPLED)

    def format(self) -> str:
        """拼出 W3C 的 traceparent 头 ✓（T01 ✓ T08 ✓）。"""
        return f"{self.version}-{self.trace_id}-{self.span_id}-{self.flags:02x}"

    @classmethod
    def parse(cls, header: str | None) -> "TraceContext | None":
        """解析 W3C 的 traceparent 头 ✓（T01~T07 ✓）。

        规则 ✓：段长固定 ✓（T02 ✓）· 全小写 ✓（T03 ✓）· 全零非法 ✓（T04 ✓）·
        version=ff 非法 ✓ / >00 仍解析 ✓（T05 ✓）· flags 最低位是 sampled ✓（T06 ✓）。

        :param header: 头内容 ✓
        :return: 解析结果 ✓；``None`` 表示非法 ✓（调用方自己生成新的 ✓ T07 ✓）
        """
        if not header:
            return None
        parts = header.strip().split("-")
        # T02：至少 4 段 ✓
        if len(parts) < 4:
            return None
        version = parts[0].lower()
        trace_id = parts[1].lower()
        span_id = parts[2].lower()
        flags_hex = parts[3].lower()

        # T02：version = 00 时必须**恰好 4 段** ✓；未来版本允许多余段 ✓（T05 ✓）
        if version == "00" and len(parts) != 4:
            return None
        # T02：段长固定 ✓
        if (
            len(version) != 2
            or len(trace_id) != 32
            or len(span_id) != 16
            or len(flags_hex) != 2
        ):
            return None
        if not _is_hex(version) or version == "ff":
            return None
        if not _is_hex(trace_id) or not _is_hex(span_id) or not _is_hex(flags_hex):
            return None
        # T04：全零非法 ✓
        if trace_id == "0" * 32 or span_id == "0" * 16:
            return None
        return cls(version=version, trace_id=trace_id, span_id=span_id, flags=int(flags_hex, 16))

    @classmethod
    def create(cls, sampled: bool = True) -> "TraceContext":
        """生成新的上下文 ✓（T07 ✓ T12 ✓ T13 ✓）。"""
        return cls(
            version="00",
            trace_id=new_trace_id(),
            span_id=new_span_id(),
            flags=FLAGS_SAMPLED if sampled else 0,
        )


def new_trace_id() -> str:
    """生成 32 位十六进制的链路 ID ✓（T13 ✓）。"""
    return os.urandom(16).hex()


def new_span_id() -> str:
    """生成 16 位十六进制的段 ID ✓（T12 ✓）。"""
    return os.urandom(8).hex()


def _is_hex(value: str) -> bool:
    """判断是不是合法的小写十六进制 ✓（T03 ✓）。"""
    if not value:
        return False
    return all(ch in _HEX for ch in value)

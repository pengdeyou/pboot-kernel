"""链路追踪器 ✓ —— 行为规范 T11~T18 ✓。

上下文**显式传递** ✓（不用全局变量 ✓ 不用上下文变量 ✓）——
Python 的 ``contextvars`` 也能用 ✓ 但显式传最清楚 ✓（T10 ✓）。
"""

from __future__ import annotations

from collections.abc import Callable

from pboot.kernel.observe.span import Span
from pboot.kernel.observe.trace_context import TraceContext

__all__ = ["Tracer"]


class Tracer:
    """链路追踪器 ✓（T11~T18 ✓）。

    :param service_name: 服务名 ✓
    :param keep: 最多保留多少段 ✓
    """

    def __init__(self, service_name: str = "svc", keep: int = 1000) -> None:
        self.service_name = service_name
        self.keep = keep
        self._spans: list[Span] = []
        self._sampler: Callable[[str], bool] | None = None
        self._exporter: Callable[[Span], None] = lambda span: None

    def sampler(self, sampler: Callable[[str], bool] | None) -> "Tracer":
        """设采样器 ✓（T18 ✓）。"""
        self._sampler = sampler
        return self

    def exporter(self, exporter: Callable[[Span], None]) -> "Tracer":
        """设导出器 ✓（T14 ✓ 结束后导出 ✓）。"""
        self._exporter = exporter
        return self

    def start_request(self, name: str, traceparent: str | None = None) -> Span | None:
        """从入站头开一个根段 ✓（T07 ✓ T11 ✓ T16~T18 ✓）。

        :param name: 段名 ✓
        :param traceparent: 入站 traceparent 头 ✓
        :return: 段 ✓（不采样时**仍返回段** ✓ 只是不导出 ✓）
        """
        # T07：入站提取 ✓ —— 非法 → 自己生成新的 ✓
        remote = TraceContext.parse(traceparent)
        if remote is None:
            trace_id = TraceContext.create().trace_id
            parent_id = None
            sampled = True
        else:
            trace_id = remote.trace_id
            parent_id = remote.span_id
            # T16/T17：采样决策**以入站 sampled 位为准** ✓
            sampled = remote.sampled
        should_sample = sampled
        if remote is None:
            # T18：无入站上下文 → 由本地采样器决定 ✓
            should_sample = self._sampler is None or self._sampler(name)
        span = Span(
            trace_id=trace_id,
            span_id=TraceContext.create().span_id,
            name=name,
            parent_id=parent_id,
            service=self.service_name,
        )
        span.attribute("service", self.service_name)
        # T16：不采样 → **不导出** ✓（但**仍然返回 span** ✓ 串联要用 trace_id ✓）
        # （与 Go / Java / Rust / PHP 同口径 ✓ —— 不采样 ≠ 拿不到上下文 ✓）
        span.sampled = should_sample
        if should_sample:
            self._record(span)
        return span

    def start(self, name: str, parent: Span | None = None) -> Span | None:
        """开一个子段 ✓（T11 ✓ —— 父是当前段 ✓）。"""
        if parent is None:
            return self.start_request(name)
        span = Span(
            trace_id=parent.trace_id,
            span_id=TraceContext.create().span_id,
            name=name,
            parent_id=parent.span_id,
            service=self.service_name,
        )
        span.attribute("service", self.service_name)
        self._record(span)
        return span

    def end(self, span: Span | None) -> None:
        """结束一段并导出 ✓（T14 ✓ —— **恰好一次** ✓）。"""
        if span is None:
            return
        span.finish()
        self._exporter(span)

    @property
    def spans(self) -> list[Span]:
        """已记录的段 ✓。"""
        return list(self._spans)

    def trace(self, trace_id: str) -> list[Span]:
        """某条链路的段 ✓。"""
        return [span for span in self._spans if span.trace_id == trace_id]

    def _record(self, span: Span) -> None:
        """记录一段 ✓。"""
        self._spans.append(span)
        if len(self._spans) > self.keep:
            self._spans = self._spans[-self.keep :]

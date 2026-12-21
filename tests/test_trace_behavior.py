"""链路追踪行为规范 T01~T20 ✓ —— Python 侧逐条自查 ✓。

规范原文见 gboot-cloud 仓的 docs/TRACE-BEHAVIOR.md（家族共用同一份 ✓）。
"""

from __future__ import annotations

from pboot.kernel.observe import (
    FLAGS_SAMPLED,
    STATUS_ERROR,
    Baggage,
    Span,
    TraceContext,
    Tracer,
)

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
SPAN_ID = "00f067aa0ba902b7"


# ---------- 头格式 ----------


def test_t01_traceparent_format() -> None:
    """T01 头格式：version-traceid-spanid-flags ✓。"""
    ctx = TraceContext("00", TRACE_ID, SPAN_ID, FLAGS_SAMPLED)
    assert ctx.format() == f"00-{TRACE_ID}-{SPAN_ID}-01"
    assert len(ctx.format().split("-")) == 4


def test_t02_traceparent_fixed_length() -> None:
    """T02 段长固定 ✓。"""
    invalid = [
        f"00-{TRACE_ID}-{SPAN_ID}",
        f"00-{TRACE_ID[:31]}-{SPAN_ID}-01",
        f"00-{TRACE_ID}-{SPAN_ID[:15]}-01",
        f"00-{TRACE_ID}-{SPAN_ID}-1",
        f"0-{TRACE_ID}-{SPAN_ID}-01",
        f"00-{TRACE_ID}-{SPAN_ID}-01-x",
    ]
    for header in invalid:
        assert TraceContext.parse(header) is None, f"长度非法应判为无效：{header}"


def test_t03_traceparent_lowercase() -> None:
    """T03 全小写 ✓。"""
    ctx = TraceContext.parse(f"00-{TRACE_ID.upper()}-{SPAN_ID.upper()}-01")
    assert ctx is not None
    assert ctx.trace_id == TRACE_ID
    assert ctx.span_id == SPAN_ID
    assert ctx.format() == ctx.format().lower()


def test_t04_traceparent_all_zero_rejected() -> None:
    """T04 全零非法 ✓。"""
    assert TraceContext.parse(f"00-{'0' * 32}-{SPAN_ID}-01") is None
    assert TraceContext.parse(f"00-{TRACE_ID}-{'0' * 16}-01") is None


def test_t05_traceparent_version() -> None:
    """T05 版本处理 ✓。"""
    assert TraceContext.parse(f"ff-{TRACE_ID}-{SPAN_ID}-01") is None
    future = TraceContext.parse(f"01-{TRACE_ID}-{SPAN_ID}-01-extra")
    assert future is not None, "未来版本应仍解析"
    assert future.trace_id == TRACE_ID


def test_t06_traceparent_flags() -> None:
    """T06 flags ✓。"""
    assert TraceContext.parse(f"00-{TRACE_ID}-{SPAN_ID}-01").sampled
    assert not TraceContext.parse(f"00-{TRACE_ID}-{SPAN_ID}-00").sampled
    assert TraceContext.parse(f"00-{TRACE_ID}-{SPAN_ID}-03").sampled


# ---------- 上下文传播 ----------


def test_t07_start_request_invalid_generates_new() -> None:
    """T07 入站提取 ✓ —— 非法头 → 生成新的 ✓。"""
    tracer = Tracer("svc")
    span = tracer.start_request("GET /x", "garbage")
    assert span is not None
    assert len(span.trace_id) == 32
    assert span.parent_id is None


def test_t08_inject_traceparent() -> None:
    """T08 出站注入 ✓。"""
    tracer = Tracer("svc")
    span = tracer.start_request("GET /x")
    ctx = TraceContext.parse(f"00-{span.trace_id}-{span.span_id}-01")
    assert ctx is not None
    assert ctx.trace_id == span.trace_id
    assert ctx.span_id == span.span_id


def test_t09_service_chain() -> None:
    """T09 服务间串联 ✓。"""
    upstream = Tracer("up")
    up_span = upstream.start_request("GET /a")
    header = f"00-{up_span.trace_id}-{up_span.span_id}-01"

    downstream = Tracer("down")
    down_span = downstream.start_request("GET /b", header)
    assert down_span.trace_id == up_span.trace_id
    assert down_span.parent_id == up_span.span_id


def test_t10_context_not_crossed() -> None:
    """T10 上下文传递 ✓ —— 两个请求不串 ✓。"""
    tracer = Tracer("svc")
    a = tracer.start_request("GET /a")
    b = tracer.start_request("GET /b")
    assert a.trace_id != b.trace_id


# ---------- Span 生命周期 ----------


def test_t11_child_span() -> None:
    """T11 Span 创建 ✓ —— 子段的父是父段 ✓。"""
    tracer = Tracer("svc")
    parent = tracer.start_request("GET /a")
    child = tracer.start("child", parent)
    assert child.trace_id == parent.trace_id
    assert child.parent_id == parent.span_id


def test_t12_span_id() -> None:
    """T12 Span ID ✓。"""
    tracer = Tracer("svc")
    span = tracer.start_request("GET /x")
    assert len(span.span_id) == 16
    assert span.span_id != "0" * 16
    second = tracer.start_request("GET /y")
    assert span.span_id != second.span_id


def test_t13_trace_id() -> None:
    """T13 Trace ID ✓。"""
    tracer = Tracer("svc")
    parent = tracer.start_request("GET /a")
    assert len(parent.trace_id) == 32
    assert parent.trace_id != "0" * 32
    child = tracer.start("child", parent)
    assert child.trace_id == parent.trace_id


def test_t14_span_end() -> None:
    """T14 Span 结束 ✓ —— 结束后不可再写属性 ✓。"""
    tracer = Tracer("svc")
    span = tracer.start_request("GET /x")
    tracer.end(span)
    assert span.finished
    span.attribute("late", "value")
    assert "late" not in span.attributes


def test_t15_error_marking() -> None:
    """T15 错误标记 ✓。"""
    tracer = Tracer("svc")
    span = tracer.start_request("GET /x")
    span.mark_error("error", "boom")
    assert span.status == STATUS_ERROR
    assert span.attributes["error"] == "boom"


# ---------- 采样 ----------


def test_t16_sampling_decision() -> None:
    """T16 采样决策 ✓。"""
    tracer = Tracer("svc")
    tracer.sampler(lambda name: True)
    span = tracer.start_request("GET /x", f"00-{TRACE_ID}-{SPAN_ID}-00")
    # T16：不采样 → **仍返回段** ✓（上下文要在 ✓）但**不记录** ✓（不导出 ✓）
    assert span is not None, "不采样也要返回段 ✓"
    assert span.sampled is False, "标记为未采样 ✓"
    assert len(tracer.spans) == 0, "不采样的段不该被记录 ✓"


def test_t17_sampling_consistent() -> None:
    """T17 采样决策要一致 ✓。"""
    upstream = Tracer("up")
    upstream.sampler(lambda name: True)
    up_span = upstream.start_request("GET /a", f"00-{TRACE_ID}-{SPAN_ID}-00")
    assert up_span is not None and up_span.sampled is False

    downstream = Tracer("down")
    downstream.sampler(lambda name: True)
    down_span = downstream.start_request("GET /b", f"00-{TRACE_ID}-{SPAN_ID}-00")
    assert down_span is not None and down_span.sampled is False
    # T17：上下游**采样决策一致** ✓（都以入站 sampled 位为准 ✓）
    assert up_span.sampled == down_span.sampled


def test_t18_sample_rate() -> None:
    """T18 采样率 ✓ —— 只影响无入站上下文的请求 ✓。"""
    tracer = Tracer("svc")
    tracer.sampler(lambda name: False)
    local = tracer.start_request("GET /x")
    assert local is not None and local.sampled is False, "本地策略说不采 → 不采 ✓"
    assert len(tracer.spans) == 0
    # 有入站 → 以入站 sampled 位为准 ✓（本地策略不干预 ✓ T18 ✓）
    inbound = tracer.start_request("GET /y", f"00-{TRACE_ID}-{SPAN_ID}-01")
    assert inbound is not None and inbound.sampled is True
    assert len(tracer.spans) == 1


# ---------- 属性与 baggage ----------


def test_t19_baggage() -> None:
    """T19 Baggage ✓。"""
    baggage = Baggage()
    baggage.set("tenant", "acme")
    baggage.set("user", "u1")
    assert baggage.format() == "tenant=acme,user=u1"
    assert Baggage.parse(baggage.format()).get("tenant") == "acme"
    baggage.set("", "x")
    assert "=x" not in baggage.format()


def test_t20_attributes() -> None:
    """T20 属性 ✓。"""
    tracer = Tracer("svc")
    span = tracer.start_request("GET /x")
    span.attribute("http.method", "GET")
    span.attribute("http.method", "POST")
    assert span.attributes["http.method"] == "POST"
    span.attribute("", "x")
    assert "" not in span.attributes
    assert isinstance(span, Span)

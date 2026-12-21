"""链路追踪语料对照 ✓（T01~T20 ✓）。

与 Go / Java / PHP / Rust 跑**同一份语料** ✓ ——
同一个 traceparent 必须解析出**同样的** trace-id / span-id / sampled ✓。
"""

from __future__ import annotations

import json
from pathlib import Path

from pboot.kernel.observe import (
    STATUS_ERROR,
    STATUS_UNSET,
    Baggage,
    TraceContext,
    Tracer,
    new_span_id,
    new_trace_id,
)

CORPUS_PATH = Path(__file__).resolve().parent / "fixtures" / "trace_corpus.json"


def corpus() -> dict:
    """读语料 ✓。"""
    return json.loads(CORPUS_PATH.read_text(encoding="utf-8"))


def test_corpus_parse() -> None:
    """逐条核对 traceparent 解析 ✓（T01~T07 ✓）。"""
    for item in corpus()["parse_cases"]:
        header = item.get("header", "")
        parsed = TraceContext.parse(header)
        assert (parsed is not None) == item["valid"], f"{item['id']} 解析结果"
        if parsed is not None:
            assert parsed.trace_id == item["trace_id"], f"{item['id']} trace-id"
            assert parsed.span_id == item["span_id"], f"{item['id']} span-id"
            assert parsed.sampled == item["sampled"], f"{item['id']} sampled"


def test_corpus_baggage() -> None:
    """逐条核对 baggage 解析 ✓（T19 ✓）。"""
    for item in corpus()["baggage_cases"]:
        baggage = Baggage.parse(item.get("header", ""))
        for key, want in item["expect"].items():
            assert baggage.get(key) == want, f"{item['id']} baggage {key}"
        assert len(baggage.values()) == len(item["expect"]), f"{item['id']} baggage 条目数"


def test_corpus_inject() -> None:
    """逐条核对出站注入 ✓（T08 ✓）。"""
    for item in corpus()["inject_cases"]:
        ctx = TraceContext(
            version="00",
            trace_id=item["trace_id"],
            span_id=item["span_id"],
            flags=1 if item["sampled"] else 0,
        )
        assert ctx.format() == item["expect_header"], f"{item['id']} 注入的头"


def test_corpus_chain() -> None:
    """逐条核对服务间串联 ✓（T09 ✓）。"""
    for item in corpus()["chain_cases"]:
        upstream = TraceContext(
            version="00",
            trace_id=item["upstream_trace_id"],
            span_id=item["upstream_span_id"],
            flags=1,
        )
        downstream = TraceContext.parse(upstream.format())
        assert downstream is not None, f"{item['id']} 下游应能解析上游注入的头 ✓"
        assert downstream.trace_id == item["expect_downstream_trace_id"], f"{item['id']} trace-id"
        assert downstream.span_id == item["expect_downstream_parent_id"], f"{item['id']} parent-id"


def test_generated_ids_are_valid() -> None:
    """生成的 ID 必须**合法且非全零** ✓（T04 ✓）。"""
    for _ in range(16):
        trace_id = new_trace_id()
        assert len(trace_id) == 32, "trace-id 是 32 位十六进制 ✓"
        assert trace_id.strip("0") != "", "trace-id 不能全零 ✓"
        span_id = new_span_id()
        assert len(span_id) == 16, "span-id 是 16 位十六进制 ✓"
        assert span_id.strip("0") != "", "span-id 不能全零 ✓"


def test_corpus_span() -> None:
    """逐条核对 span 行为 ✓（T11~T18 ✓）。"""
    for item in corpus()["span_cases"]:
        tracer = Tracer("svc")
        tracer.sampler(lambda name, allow=item["local_sampler"]: allow)
        inbound = item.get("inbound")
        span = tracer.start_request("GET /x", inbound)
        assert span is not None, f"{item['id']} 应返回 span ✓"
        assert span.sampled == item["expect_sampled"], f"{item['id']} 采样标记"
        if "expect_trace_id" in item:
            assert span.trace_id == item["expect_trace_id"], f"{item['id']} trace-id"
        # 空串 = 无父（根）✓ —— None 与 "" 都算「无父」✓
        parent = span.parent_id or ""
        assert parent == item.get("expect_parent_id", ""), f"{item['id']} parent-id"
        # 结束时才导出 ✓ —— 先结束再数 ✓
        tracer.end(span)
        assert len(tracer.spans) == item["expect_recorded"], f"{item['id']} 导出数"


def test_corpus_attribute() -> None:
    """逐条核对属性与状态 ✓（T14~T15 ✓ T20 ✓）。"""
    for item in corpus()["attribute_cases"]:
        tracer = Tracer("svc")
        tracer.sampler(lambda name: True)
        span = tracer.start_request("GET /x")
        assert span is not None
        if item.get("end_first"):
            # T14：先结束 ✓ 之后再写属性 ✓
            tracer.end(span)
        for attribute in item.get("attributes", []):
            if item.get("mark_error"):
                span.mark_error(attribute["key"], attribute["value"])
            else:
                span.attribute(attribute["key"], attribute["value"])
        for key, want in item["expect"].items():
            assert span.attributes.get(key) == want, f"{item['id']} 属性 {key}"
        if "expect_status" in item:
            want = STATUS_ERROR if item["expect_status"] == "error" else STATUS_UNSET
            assert span.status == want, f"{item['id']} 状态"


def test_corpus_id() -> None:
    """逐条核对 ID 格式 ✓（T12~T13 ✓）。"""
    for item in corpus()["id_cases"]:
        trace_id = new_trace_id()
        span_id = new_span_id()
        assert len(trace_id) == item["expect_trace_id_length"], f"{item['id']} trace-id 长度"
        assert len(span_id) == item["expect_span_id_length"], f"{item['id']} span-id 长度"
        if item.get("expect_not_all_zero"):
            assert trace_id.strip("0") != "", f"{item['id']} trace-id 不能全零"
            assert span_id.strip("0") != "", f"{item['id']} span-id 不能全零"

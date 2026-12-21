"""分布式事务与锁语料对照 ✓（家族规范 D01~D20 ✓）。

与 Go / Java / PHP / Rust 共用同一份 ``distributed_corpus.json`` ✓ ——
同一操作序列在五语言里必须产生**同样的行为** ✓。
"""

from __future__ import annotations

import json
import pathlib
import time

from pboot.kernel.distributed import MemoryLock, MemoryTxLog, Saga, Tcc

CORPUS_PATH = pathlib.Path(__file__).parent / "fixtures" / "distributed_corpus.json"


def corpus() -> dict:
    return json.loads(CORPUS_PATH.read_text(encoding="utf-8"))


def map_phases(log: list[str]) -> list[str]:
    """把日志映射成**阶段序列** ✓（各语言格式不同 ✓ 阶段语义相同 ✓）。"""
    out: list[str] = []
    for line in log:
        if line.startswith("try-failed:"):
            out.append("try-failed")
        elif line.startswith("confirm-failed:"):
            out.append("confirm-failed")
        elif line.startswith("try:"):
            out.append("try")
        elif line.startswith("confirm:"):
            out.append("confirm")
        elif line.startswith("cancel:"):
            out.append("cancel")
        elif line.startswith("compensate-failed:"):
            out.append("compensate-failed")
        elif line.startswith("compensated:"):
            out.append("compensated")
        elif line.startswith("done:"):
            out.append("done")
        elif line.startswith("failed:"):
            out.append("failed")
        elif line == "committed":
            out.append("committed")
        elif line == "rolled-back":
            out.append("rolled-back")
        elif line == "compensated":
            out.append("compensated")
        elif line == "partial":
            out.append("partial")
        elif line == "done":
            out.append("done")
    return out


def outcome(value: str | None):
    """把语料的 ok/fail 转成回调 ✓。"""
    if value is None:
        return None
    if value == "fail":

        def failing() -> None:
            raise RuntimeError("failed")

        return failing

    def succeeding() -> bool:
        return True

    return succeeding


def test_corpus_lock() -> None:
    """逐条核对锁行为 ✓（D01~D06 ✓）。"""
    for item in corpus()["lock_cases"]:
        lock = MemoryLock(0.5)
        handle = None
        acquired: list[bool] = []
        locked: list[bool] = []
        for operation in item["operations"]:
            parts = operation.split(":", 1)
            if parts[0] == "try":
                key = parts[1] if len(parts) > 1 else "k"
                handle = lock.try_lock(key)
                acquired.append(handle is not None)
            elif parts[0] == "release":
                if handle is not None:
                    handle.unlock()
                handle = None
            elif parts[0] == "expire":
                # D03：手动推进租约到已过期 ✓（模拟持有者崩溃 ✓ 不用真等 ✓）
                key = parts[1] if len(parts) > 1 else "k"
                lock.expire(key)
            elif parts[0] == "locked":
                key = parts[1] if len(parts) > 1 else "k"
                locked.append(lock.locked(key))
        for index, want in enumerate(item.get("expect_acquired", [])):
            assert acquired[index] == want, f"{item['id']} 第 {index + 1} 次"
        for index, want in enumerate(item.get("expect_locked", [])):
            assert locked[index] == want, f"{item['id']} 第 {index + 1} 次查询"


def test_corpus_tcc() -> None:
    """逐条核对 TCC 行为 ✓（D07~D12 ✓）。"""
    for item in corpus()["tcc_cases"]:
        log = MemoryTxLog()
        tcc = Tcc("corpus").log(log)
        if item.get("replay"):
            tcc = tcc.idempotent(True)
        for participant in item["participants"]:
            tcc = tcc.participant(
                participant["name"],
                outcome(participant["try"]),
                outcome(participant["confirm"]),
                outcome(participant["cancel"]),
            )
        state = tcc.execute("tx-1")
        assert state == item["expect_state"], item["id"]
        assert map_phases(log.entries("tx-1")) == item["expect_phases"], item["id"]
        if item.get("replay"):
            # D11：同 txID 重复执行 → 已提交 ✓ 不重复跑 ✓
            assert tcc.execute("tx-1") == item["expect_replay_state"], item["id"]


def test_corpus_saga() -> None:
    """逐条核对 Saga 行为 ✓（D13~D17 ✓）。"""
    for item in corpus()["saga_cases"]:
        log = MemoryTxLog()
        saga = Saga("corpus").log(log)
        if item.get("idempotent_compensation"):
            saga = saga.idempotent_compensation(True)
        for step in item["steps"]:
            saga = saga.step(
                step["name"],
                outcome(step["action"]),
                outcome(step["compensation"]),
            )
        state = saga.run()
        assert state == item["expect_state"], item["id"]
        assert map_phases(log.entries("corpus")) == item["expect_phases"], item["id"]


def test_corpus_error() -> None:
    """逐条核对失败信息 ✓（D20 ✓）。"""
    for item in corpus()["error_cases"]:
        message = ""
        if item["kind"] == "tcc":
            tcc = Tcc("corpus")
            for participant in item["participants"]:
                tcc = tcc.participant(
                    participant["name"],
                    outcome(participant["try"]),
                    outcome(participant["confirm"]),
                    outcome(participant["cancel"]),
                )
            tcc.execute("tx-err")
            message = str(tcc.last_error) if tcc.last_error else ""
        else:
            saga = Saga("corpus")
            for step in item["steps"]:
                saga = saga.step(
                    step["name"],
                    outcome(step["action"]),
                    outcome(step["compensation"]),
                )
            saga.run()
            message = str(saga.last_error) if saga.last_error else ""
        assert message != "", item["id"]
        for want in item.get("expect_error_contains", []):
            assert want in message, f"{item['id']}：{want} 不在 {message}"

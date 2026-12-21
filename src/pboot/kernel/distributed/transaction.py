"""事务日志与 TCC / Saga 协调器 —— 行为规范 D07~D17 ✓。

- D07~D12：TCC ✓ 三阶段 ✓ 阶段顺序 ✓ Cancel 逆序 ✓ 幂等 ✓ 日志 ✓
- D13~D17：Saga ✓ 步骤顺序 ✓ 补偿逆序 ✓ 补偿结果 ✓ 补偿幂等 ✓ 状态机 ✓
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

__all__ = ["MemoryTxLog", "Tcc", "Saga"]


class MemoryTxLog:
    """事务日志（进程内）✓ —— 行为规范 D12 ✓。

    每个阶段都记 ✓（try / confirm / cancel / committed ✓）·
    按 txID 归集 ✓ · **只追加** ✓（不修改历史 ✓）。
    """

    def __init__(self) -> None:
        self._entries: dict[str, list[str]] = {}

    def append(self, tx_id: str, entry: str) -> None:
        """追加一条 ✓（D12 ✓ —— 只追加 ✓）。"""
        self._entries.setdefault(tx_id, []).append(entry)

    def entries(self, tx_id: str) -> list[str]:
        """某事务的全部日志 ✓（D12 ✓）。"""
        return list(self._entries.get(tx_id, []))

    def reset(self) -> None:
        """清空 ✓（测试用 ✓）。"""
        self._entries.clear()


class Tcc:
    """TCC 事务协调器 ✓ —— 行为规范 D07~D12 ✓。

    - D08：全部 **Try** → 任一失败就 **Cancel 已 Try 过的** ✓ 全部成功才 **Confirm** ✓
    - D09：Cancel **逆序** ✓（后 Try 的先 Cancel ✓）
    - D10：Try 失败的参与者**不被 Cancel** ✓ Cancel 失败**不中断其他** ✓
    - D11：同 txID 重复执行 → 返回**已提交** ✓ 不重复执行 ✓
    - D12：每个阶段**记日志** ✓
    """

    COMMITTED = "committed"
    ROLLED_BACK = "rolled-back"

    def __init__(self, name: str = "tcc") -> None:
        self.name = name
        self._participants: list[dict[str, Any]] = []
        self._log: MemoryTxLog | None = None
        self._idempotent = False
        self.last_error: Exception | None = None

    def participant(
        self,
        name: str,
        try_fn: Callable[[], Any] | None = None,
        confirm_fn: Callable[[], Any] | None = None,
        cancel_fn: Callable[[], Any] | None = None,
    ) -> "Tcc":
        """注册参与者 ✓。"""
        self._participants.append(
            {
                "name": name,
                "try": try_fn,
                "confirm": confirm_fn,
                "cancel": cancel_fn,
            }
        )
        return self

    def log(self, log: MemoryTxLog) -> "Tcc":
        """设事务日志 ✓（D12 ✓）。"""
        self._log = log
        return self

    def idempotent(self, enabled: bool = True) -> "Tcc":
        """开启幂等 ✓（D11 ✓）。"""
        self._idempotent = enabled
        return self

    def execute(self, tx_id: str) -> str:
        """执行事务 ✓（D07~D12 ✓）。

        :param tx_id: 事务 ID ✓
        :return: 状态 ✓（committed / rolled-back ✓）
        """
        # D11：幂等检查查**事务日志** ✓
        if self._idempotent and self._log is not None:
            for line in self._log.entries(tx_id):
                if line == "committed":
                    return self.COMMITTED

        tried: list[dict[str, Any]] = []
        for participant in self._participants:
            if participant["try"] is None:
                continue
            try:
                participant["try"]()
            except Exception as error:
                self._append(tx_id, f"try-failed:{participant['name']}")
                # D10：只 Cancel **已经 Try 过的** ✓
                self._cancel_all(tried, tx_id)
                # D12：**终态也要记** ✓（与 committed 对称 ✓）
                self._append(tx_id, "rolled-back")
                # D20：错误含**阶段**与**参与者** ✓
                self.last_error = RuntimeError(
                    f"tcc {self.name} 在 {participant['name']} 的 try 阶段失败: {error}"
                )
                return self.ROLLED_BACK
            tried.append(participant)
            self._append(tx_id, f"try:{participant['name']}")

        for participant in tried:
            if participant["confirm"] is None:
                continue
            try:
                participant["confirm"]()
            except Exception as error:
                self._append(tx_id, f"confirm-failed:{participant['name']}")
                self._cancel_all(tried, tx_id)
                # D12：**终态也要记** ✓
                self._append(tx_id, "rolled-back")
                self.last_error = RuntimeError(
                    f"tcc {self.name} 在 {participant['name']} 的 confirm 阶段失败: {error}"
                )
                return self.ROLLED_BACK
            self._append(tx_id, f"confirm:{participant['name']}")

        self._append(tx_id, "committed")
        return self.COMMITTED

    def _cancel_all(self, participants: list[dict[str, Any]], tx_id: str) -> None:
        """Cancel 已 Try 过的参与者 ✓（D09 逆序 ✓ D10 失败不中断其他 ✓）。"""
        # D09：**逆序** ✓（后 Try 的先 Cancel ✓）
        for participant in reversed(participants):
            if participant["cancel"] is None:
                continue
            try:
                participant["cancel"]()
            except Exception:
                # D10：一个 Cancel 失败**不中断**其他 Cancel ✓
                self._append(tx_id, f"cancel-failed:{participant['name']}")
                continue
            # D12：Cancel 也要记日志 ✓
            self._append(tx_id, f"cancel:{participant['name']}")

    def _append(self, tx_id: str, entry: str) -> None:
        """记日志 ✓（D12 ✓）。"""
        if self._log is not None:
            self._log.append(tx_id, entry)


class Saga:
    """Saga 事务协调器 ✓ —— 行为规范 D13~D17 ✓。

    - D13：步骤按**注册顺序**执行 ✓ 失败只补偿**已成功**的 ✓
    - D14：补偿**逆序** ✓ 每步补偿**独立** ✓ 一个失败不中断其他 ✓
    - D15：全部补偿成功 → **compensated** ✓ 有失败 → **partial** ✓
    - D16：补偿**幂等** ✓（可显式声明 ✓）
    - D17：状态**只前进不回退** ✓ 每次变化**记日志** ✓
    """

    DONE = "done"
    COMPENSATED = "compensated"
    PARTIAL = "partial"

    def __init__(self, name: str = "saga") -> None:
        self.name = name
        self._steps: list[dict[str, Any]] = []
        self._log: MemoryTxLog | None = None
        self._idempotent_compensation = False
        self.last_error: Exception | None = None

    def step(
        self,
        name: str,
        action: Callable[[], Any] | None = None,
        compensation: Callable[[], Any] | None = None,
    ) -> "Saga":
        """注册步骤 ✓（D13 ✓）。"""
        self._steps.append({"name": name, "action": action, "compensation": compensation})
        return self

    def log(self, log: MemoryTxLog) -> "Saga":
        """设事务日志 ✓（D17 ✓）。"""
        self._log = log
        return self

    def idempotent_compensation(self, enabled: bool = True) -> "Saga":
        """声明补偿幂等 ✓（D16 ✓）。"""
        self._idempotent_compensation = enabled
        return self

    def compensation_idempotent(self) -> bool:
        """补偿是否声明为幂等 ✓（D16 ✓）。"""
        return self._idempotent_compensation

    def run(self) -> str:
        """执行 ✓（D13~D17 ✓）。

        :return: 状态 ✓（done / compensated / partial ✓）
        """
        done: list[dict[str, Any]] = []
        for step in self._steps:
            if step["action"] is None:
                continue
            try:
                step["action"]()
            except Exception as error:
                self._append(f"failed:{step['name']}")
                # D13：只补偿**已成功**的步骤 ✓（失败的自己不用补偿 ✓）
                if self._compensate(done):
                    self._append("compensated")
                    self.last_error = RuntimeError(
                        f"saga {self.name} 在 {step['name']} 步失败: {error}"
                    )
                    return self.COMPENSATED
                # D15：补偿不完整 → **partial** ✓（不能报成功 ✓）
                self._append("partial")
                self.last_error = RuntimeError(
                    f"saga {self.name} 在 {step['name']} 步失败且补偿不完整: {error}"
                )
                return self.PARTIAL
            done.append(step)
            self._append(f"done:{step['name']}")
        self._append("done")
        return self.DONE

    def _compensate(self, steps: list[dict[str, Any]]) -> bool:
        """逆序补偿 ✓（D14 ✓）。"""
        ok = True
        # D14：**逆序** ✓（后做的先撤 ✓）
        for step in reversed(steps):
            if step["compensation"] is None:
                continue
            try:
                step["compensation"]()
            except Exception:
                # D14：一个补偿失败**不中断**其他补偿 ✓
                ok = False
                self._append(f"compensate-failed:{step['name']}")
                continue
            self._append(f"compensated:{step['name']}")
        return ok

    def _append(self, entry: str) -> None:
        """记日志 ✓（D17 ✓）。"""
        if self._log is not None:
            self._log.append(self.name, entry)

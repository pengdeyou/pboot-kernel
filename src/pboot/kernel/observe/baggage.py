"""跨服务携带的业务上下文 ✓ —— 行为规范 T19 ✓。

格式：``key1=value1,key2=value2`` ✓。

**只放安全信息** ✓ —— baggage 会出现在**每一个**下游请求里 ✓。
"""

from __future__ import annotations

__all__ = ["Baggage", "BAGGAGE_HEADER"]

#: baggage 头名 ✓（T19 ✓）。
BAGGAGE_HEADER = "baggage"


class Baggage:
    """跨服务携带的业务上下文 ✓（T19 ✓）。"""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def set(self, key: str, value: str) -> "Baggage":
        """设置一项 ✓（T19 ✓）—— 空键忽略 ✓（T20 ✓ 同口径 ✓）。"""
        if not key:
            return self
        self._values[key] = value
        return self

    def get(self, key: str) -> str:
        """取一项 ✓（T19 ✓）。"""
        return self._values.get(key, "")

    def values(self) -> dict[str, str]:
        """取全部条目 ✓（供跨语言语料比对 ✓ —— 返回**副本** ✓ 改不到内部 ✓）。"""
        return dict(self._values)

    def copy(self) -> "Baggage":
        """复制一份 ✓（T19 ✓ 透传时不能改到原对象 ✓）。"""
        out = Baggage()
        out._values = dict(self._values)
        return out

    def format(self) -> str:
        """拼成头 ✓（T19 ✓）—— 按 key 排序 ✓ 输出要确定性 ✓。"""
        if not self._values:
            return ""
        return ",".join(f"{key}={self._values[key]}" for key in sorted(self._values))

    @classmethod
    def parse(cls, header: str | None) -> "Baggage":
        """解析 baggage 头 ✓（T19 ✓）。"""
        out = cls()
        if not header:
            return out
        for pair in header.split(","):
            pair = pair.strip()
            if not pair:
                continue
            index = pair.find("=")
            if index <= 0:
                continue
            key = pair[:index].strip()
            if not key:
                continue
            out._values[key] = pair[index + 1 :].strip()
        return out

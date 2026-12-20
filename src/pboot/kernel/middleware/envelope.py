from __future__ import annotations

"""统一响应外壳中间件（行为规范 W06 ✓ / W07 ✓）。

与家族其它实现一致 ✓（gboot / jboot / rsboot / phpboot ✓）：

- 形状：``{"code": …, "message": …, "data": …}`` ✓；
- **没有数据时不出现** ``data`` 字段 ✓（不是 ``data: null`` ✓）；
- ``code`` 是 4 位数字 ✓ —— **前 3 位是 HTTP 状态** ✓（失败是 ``状态码 * 10`` ✓
  如 ``4000`` ✓；成功沿用 3 位 ✓ 如 ``200`` ✓）；
- 已经是外壳的响应**不重复包** ✓；
- 非 JSON 响应**原样返回** ✓（不破坏静态文件 / SSE ✓）。

这是**可选**中间件 ✓ —— 默认不改变 pboot 原有的响应形状 ✓（不破坏既有代码 ✓），
需要统一外壳时挂上即可 ✓（与 phpboot 的 ``EnvelopeMiddleware`` 同一口径 ✓）。
"""

import json

from pboot.kernel.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from pboot.kernel.requests import Request
from pboot.kernel.responses import JSONResponse, Response


class EnvelopeMiddleware(BaseHTTPMiddleware):
    """把 JSON 响应包成家族统一外壳 ✓。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)

        # 只处理 JSON ✓（静态文件 / SSE / 文本原样返回 ✓）
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type:
            return response

        raw = await self._body_of(response)
        if raw is None:
            return response

        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            # 不是 JSON → 原样放回 ✓
            return self._raw_response(raw, response)
        if not isinstance(payload, dict):
            return self._raw_response(raw, response)
        # 已经是外壳 → 不重复包 ✓
        if "code" in payload and "message" in payload:
            return self._raw_response(raw, response)

        status = response.status_code
        envelope: dict[str, object] = {
            "code": status * 10 if status >= 400 else status,
            "message": "error" if status >= 400 else "success",
        }
        if payload:
            envelope["data"] = payload

        headers = self._headers_without(response, ("content-length", "content-type"))
        return JSONResponse(envelope, status_code=status, headers=headers)

    @staticmethod
    async def _body_of(response: Response) -> bytes | None:
        """取响应正文（普通响应直接取 ✓ 流式响应收起来 ✓）。"""
        body = getattr(response, "body", None)
        if body is not None:
            return bytes(body)
        iterator = getattr(response, "body_iterator", None)
        if iterator is None:
            return None
        chunks: list[bytes] = []
        async for chunk in iterator:
            chunks.append(bytes(chunk))
        return b"".join(chunks)

    @staticmethod
    def _headers_without(response: Response, drop: tuple[str, ...]) -> dict[str, str]:
        return {
            key: value
            for key, value in response.headers.items()
            if key.lower() not in drop
        }

    @classmethod
    def _raw_response(cls, raw: bytes, response: Response) -> Response:
        headers = cls._headers_without(response, ("content-length",))
        return Response(raw, status_code=response.status_code, headers=headers)

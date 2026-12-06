"""Form parsing without python-multipart.

The kernel needs two things from that library: a ``multipart/form-data``
boundary splitter and a ``Content-Type``/``Content-Disposition`` header
parser. Both are small, and the rest of the package — the C accelerator, the
RFC 2231 handling, the callback plumbing for every encoding — was never used.

The parser below keeps python-multipart's callback interface, so
``FormParser`` and ``MultiPartParser`` did not have to change shape: ``write()``
takes a chunk, ``finalize()`` closes the body, and the callbacks receive
``(data, start, end)`` slices. The limits are the same numbers python-multipart
uses; a body that violates them raises ``FormParserError``, which
``formparsers`` turns into a 400.
"""

from __future__ import annotations

import math

# python-multipart's limits, kept so existing tests and behaviour hold.
MAX_BOUNDARY_LENGTH = 256
MAX_HEADER_COUNT = 8
MAX_HEADER_SIZE = 4224


class FormParserError(ValueError):
    """Raised when the body is not a well-formed form payload."""


def _parse_param(value: str) -> list[str]:
    """Split a header value on ``;`` outside of double quotes."""
    value = ";" + value
    parts: list[str] = []
    start = 0
    while value.find(";", start) == start:
        start += 1
        end = value.find(";", start)
        ind, diff = start, 0
        while end > 0:
            diff += value.count('"', ind, end) - value.count('\\"', ind, end)
            if diff % 2 == 0:
                break
            end, ind = ind, value.find(";", end + 1)
        if end < 0:
            end = len(value)
        i = value.find("=", start, end)
        if i == -1:
            segment = value[start:end]
        else:
            segment = value[start:i].rstrip(" \t").lower() + "=" + value[i + 1 : end].lstrip(" \t")
        parts.append(segment.strip(" \t"))
        start = end
    return parts


def parse_options_header(value: str | bytes | None) -> tuple[bytes, dict[bytes, bytes]]:
    """Return ``(content_type, {parameter: value})`` for a header value."""
    if not value:
        return b"", {}
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    if ";" not in value:
        return value.lower().strip(" \t").encode("latin-1"), {}

    content_type, *segments = _parse_param(value)
    options: dict[bytes, bytes] = {}
    for segment in segments:
        key, _, val = segment.partition("=")
        # RFC 7578 §4.2 forbids the RFC 5987/2231 extended syntax in
        # multipart/form-data, so the plain parameter wins.
        if "*" in key:
            continue
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            val = val[1:-1].replace("\\\\", "\\").replace('\\"', '"')
        # IE used to send the whole path instead of the file name.
        if key == "filename" and (val[1:3] == ":\\" or val[:2] == "\\\\"):
            val = val.split("\\")[-1]
        options[key.encode("latin-1")] = val.encode("latin-1")
    return content_type.lower().encode("latin-1"), options


_PREAMBLE = 0
_AFTER_BOUNDARY = 1
_HEADERS = 2
_PART_DATA = 3
_DONE = 4


def _noop(*args: object) -> None:
    return None


class _Parser:
    def __init__(self, callbacks: dict[str, object] | None = None, max_size: float = math.inf) -> None:
        if not isinstance(max_size, (int, float)) or max_size < 1:
            raise ValueError(f"max_size must be a positive number, not {max_size!r}")
        self.callbacks = {} if callbacks is None else callbacks
        self.max_size = max_size
        self._received = 0

    def _callback(self, name: str) -> object:
        return self.callbacks.get(name, _noop)

    def write(self, data: bytes) -> int:
        self._received += len(data)
        if self._received > self.max_size:
            raise FormParserError(f"Maximum form size exceeded: {self.max_size}")
        return len(data)

    def finalize(self) -> None:
        raise NotImplementedError


class QuerystringParser(_Parser):
    """``application/x-www-form-urlencoded``."""

    def __init__(self, callbacks: dict[str, object] | None = None, max_size: float = math.inf) -> None:
        super().__init__(callbacks, max_size)
        self._body = bytearray()

    def write(self, data: bytes) -> int:
        super().write(data)
        self._body += data
        return len(data)

    def finalize(self) -> None:
        if not self._body:
            return
        on_field_start = self._callback("on_field_start")
        on_field_name = self._callback("on_field_name")
        on_field_data = self._callback("on_field_data")
        on_field_end = self._callback("on_field_end")
        for part in bytes(self._body).split(b"&"):
            if not part:
                continue
            on_field_start()
            name, _, value = part.partition(b"=")
            if name:
                on_field_name(name, 0, len(name))
            if value:
                on_field_data(value, 0, len(value))
            on_field_end()
        self._body.clear()


class MultipartParser(_Parser):
    """``multipart/form-data``.

    Everything is buffered and split on the boundary, which is what the
    callback interface asks for anyway: the parts are handed out as byte
    slices, and file data is spooled by ``MultiPartParser`` as it arrives.
    """

    def __init__(
        self,
        boundary: str | bytes,
        callbacks: dict[str, object] | None = None,
        max_size: float = math.inf,
        *,
        max_header_count: int = MAX_HEADER_COUNT,
        max_header_size: int = MAX_HEADER_SIZE,
    ) -> None:
        super().__init__(callbacks, max_size)
        if isinstance(boundary, str):
            boundary = boundary.encode("latin-1")
        if not boundary:
            raise FormParserError("Empty boundary")
        if len(boundary) > MAX_BOUNDARY_LENGTH:
            raise FormParserError(f"Boundary is too long: {len(boundary)} > {MAX_BOUNDARY_LENGTH}")
        self.boundary = boundary
        self.max_header_count = max_header_count
        self.max_header_size = max_header_size
        self._dash_boundary = b"--" + boundary
        self._part_delimiter = b"\r\n--" + boundary
        self._buf = bytearray()
        self._state = _PREAMBLE

    def write(self, data: bytes) -> int:
        super().write(data)
        self._buf += data
        self._feed(final=False)
        return len(data)

    def finalize(self) -> None:
        self._feed(final=True)
        if self._state is not _DONE:
            raise FormParserError("Unexpected end of multipart body")

    def _feed(self, *, final: bool) -> None:
        while self._state is not _DONE:
            if self._state is _PREAMBLE:
                if not self._skip_preamble(final=final):
                    return
            elif self._state is _AFTER_BOUNDARY:
                if not self._after_boundary(final=final):
                    return
            elif self._state is _HEADERS:
                if not self._read_headers(final=final):
                    return
            else:
                if not self._read_data(final=final):
                    return

    def _skip_preamble(self, *, final: bool) -> bool:
        index = self._buf.find(self._dash_boundary)
        while index > 0 and self._buf[index - 2 : index] != b"\r\n":
            index = self._buf.find(self._dash_boundary, index + 1)
        if index < 0:
            if final:
                raise FormParserError("No boundary found in multipart body")
            keep = len(self._dash_boundary) + 4
            if len(self._buf) > keep:
                del self._buf[: len(self._buf) - keep]
            return False
        del self._buf[: index + len(self._dash_boundary)]
        self._state = _AFTER_BOUNDARY
        return True

    def _after_boundary(self, *, final: bool) -> bool:
        if len(self._buf) < 2:
            if final:
                raise FormParserError("Unexpected end of multipart body")
            return False
        if self._buf[:2] == b"--":
            del self._buf[:2]
            self._state = _DONE
            self._callback("on_end")()
            return False
        index = 0
        while index < len(self._buf) and self._buf[index : index + 1] in (b" ", b"\t"):
            index += 1
        if len(self._buf) < index + 2:
            if final:
                raise FormParserError("Unexpected end of multipart body")
            return False
        if self._buf[index : index + 2] != b"\r\n":
            raise FormParserError("Malformed boundary line")
        del self._buf[: index + 2]
        self._state = _HEADERS
        self._callback("on_part_begin")()
        return True

    def _read_headers(self, *, final: bool) -> bool:
        end = self._buf.find(b"\r\n\r\n")
        if end < 0:
            if len(self._buf) > self.max_header_size + 4:
                raise FormParserError(f"Part headers exceed {self.max_header_size} bytes")
            if final:
                raise FormParserError("Unexpected end of multipart body")
            return False
        if end > self.max_header_size:
            raise FormParserError(f"Part headers exceed {self.max_header_size} bytes")
        block = bytes(self._buf[:end])
        del self._buf[: end + 4]
        self._emit_headers(block)
        self._state = _PART_DATA
        return True

    def _emit_headers(self, block: bytes) -> None:
        on_field = self._callback("on_header_field")
        on_value = self._callback("on_header_value")
        on_end = self._callback("on_header_end")
        count = 0
        size = 0
        for line in block.split(b"\r\n") if block else ():
            if not line:
                continue
            size += len(line)
            if size > self.max_header_size:
                raise FormParserError(f"Part headers exceed {self.max_header_size} bytes")
            name, separator, value = line.partition(b":")
            if not separator or not name.strip():
                raise FormParserError("Malformed part header")
            count += 1
            if count > self.max_header_count:
                raise FormParserError(f"Too many part headers: more than {self.max_header_count}")
            name = name.strip()
            value = value.strip()
            on_field(name, 0, len(name))
            on_value(value, 0, len(value))
            on_end()
        self._callback("on_headers_finished")()

    def _read_data(self, *, final: bool) -> bool:
        index = self._buf.find(self._part_delimiter)
        if index < 0:
            if final:
                raise FormParserError("Unexpected end of multipart body")
            keep = len(self._part_delimiter) + 4
            if len(self._buf) > keep:
                cut = len(self._buf) - keep
                self._callback("on_part_data")(self._buf, 0, cut)
                del self._buf[:cut]
            return False
        if index:
            self._callback("on_part_data")(self._buf, 0, index)
        del self._buf[: index + len(self._part_delimiter)]
        self._state = _AFTER_BOUNDARY
        self._callback("on_part_end")()
        return True
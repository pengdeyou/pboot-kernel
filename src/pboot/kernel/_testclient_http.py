"""A minimal HTTP client used by :mod:`pboot.kernel.testclient`.

It exists so that the test client does not pull a whole third-party HTTP stack
(``httpx2`` → ``httpcore2`` → ``idna`` → ``truststore``) into the runtime
dependencies of ``pboot-kernel``. Only the surface the test client needs is
implemented: URL handling, case-insensitive headers, a cookie container, query
params, request body encoding (including ``multipart/form-data`` for
``files=``), redirect following, buffered and streaming responses, plus an
asynchronous client that talks ASGI directly.
"""

from __future__ import annotations

import json as jsonlib
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Generator, Iterable, Iterator, Mapping, Sequence
import mimetypes
import os
from http import HTTPStatus
from types import GeneratorType
from typing import Any, TypeVar, cast
from urllib.parse import quote, unquote, urlencode, urlsplit, urljoin

from pboot.kernel.types import ASGIApp, Message, Receive, Scope, Send

DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443, "ws": 80, "wss": 443}

_PATH_SAFE = "/%:@!$&'()*+,;=~-._"

_RequestData = Mapping[str, "str | bytes | Iterable[str | bytes]"] | Sequence["tuple[str, str | bytes]"]
_QueryParamTypes = (
    "Mapping[str, str | int | float | bool | None | Sequence[str | int | float | bool | None]]"
    " | Sequence[tuple[str, str | int | float | bool | None]]"
)
CookieTypes = "Mapping[str, str] | Cookies | Sequence[tuple[str, str]]"


class _UseClientDefault:
    """Sentinel telling the client to fall back to its own default."""

    def __bool__(self) -> bool:  # pragma: no cover - never used as a truthy value
        raise TypeError("UseClientDefault cannot be used as a boolean.")


USE_CLIENT_DEFAULT = _UseClientDefault()


# --------------------------------------------------------------------------- URL


class URL:
    """A small, immutable-enough URL value object.

    ``str(url)`` returns the percent-encoded form, ``url.path`` is decoded and
    ``url.query``/``url.raw_path`` are ``bytes`` — the same shapes the ASGI
    scope builder in the test client consumes.
    """

    __slots__ = ("_scheme", "_host", "_port", "_path", "_raw_path_str", "_query", "_userinfo")

    def __init__(self, url: str | URL = "") -> None:
        self._scheme = "http"
        self._host = ""
        self._port: int | None = None
        self._path = "/"
        self._raw_path_str = "/"
        self._query = ""
        self._userinfo = ""
        if isinstance(url, URL):
            self._scheme = url._scheme
            self._host = url._host
            self._port = url._port
            self._path = url._path
            self._raw_path_str = url._raw_path_str
            self._query = url._query
            self._userinfo = url._userinfo
        elif url:
            parts = urlsplit(url)
            if parts.scheme:
                self._scheme = parts.scheme.lower()
            self._host = parts.hostname or ""
            try:
                self._port = parts.port
            except ValueError:  # pragma: no cover - malformed port
                self._port = None
            if parts.username is not None:
                userinfo = parts.username
                if parts.password is not None:
                    userinfo = f"{userinfo}:{parts.password}"
                self._userinfo = userinfo
            self._raw_path_str = _normalize_path(parts.path) if parts.path else "/"
            self._path = unquote(self._raw_path_str)
            self._query = parts.query

    # -- components ---------------------------------------------------------

    @property
    def scheme(self) -> str:
        return self._scheme

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int | None:
        if self._port == DEFAULT_PORTS.get(self._scheme):
            return None
        return self._port

    @property
    def raw_host(self) -> bytes:
        return self._host.encode("ascii")

    @property
    def userinfo(self) -> str:
        return self._userinfo

    @property
    def path(self) -> str:
        return self._path

    @property
    def query(self) -> bytes:
        return self._query.encode("ascii")

    @property
    def raw_path(self) -> bytes:
        path = self._raw_path_str.encode("ascii")
        if self._query:
            return path + b"?" + self._query.encode("ascii")
        return path

    @property
    def netloc(self) -> str:
        host = self._host
        if ":" in host:
            host = f"[{host}]"
        if self._port is not None:
            return f"{host}:{self._port}"
        return host

    @property
    def params(self) -> dict[str, Any]:  # pragma: no cover - convenience only
        params: dict[str, Any] = {}
        if self._query:
            from urllib.parse import parse_qs

            params = parse_qs(self._query)
        return params

    # -- operations ---------------------------------------------------------

    def copy_with(self, *, path: str | None = None, query: str | None = None) -> URL:
        new = URL(self)
        if path is not None:
            new._raw_path_str = _normalize_path(path)
            new._path = unquote(new._raw_path_str)
        if query is not None:
            new._query = query
        return new

    def merge_params(self, params: Any) -> URL:
        extra = _encode_query(params)
        if not extra:
            return self
        query = f"{self._query}&{extra}" if self._query else extra
        return self.copy_with(query=query)

    def __str__(self) -> str:
        prefix = f"{self._userinfo}@" if self._userinfo else ""
        url = f"{self._scheme}://{prefix}{self.netloc}{self._raw_path_str}"
        if self._query:
            url = f"{url}?{self._query}"
        return url

    def __repr__(self) -> str:
        return f"URL({str(self)!r})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, URL):
            return str(self) == str(other)
        if isinstance(other, str):
            return str(self) == other
        return NotImplemented

    def __hash__(self) -> int:
        return hash(str(self))


def _normalize_path(path: str) -> str:
    if not path.startswith("/"):
        path = "/" + path
    # Keep existing escapes intact, percent-encode everything else.
    return quote(path, safe=_PATH_SAFE + "%")


def _encode_query(params: Any) -> str:
    if not params:
        return ""
    items: list[tuple[str, str]] = []
    if isinstance(params, Mapping):
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, (list, tuple)):
                items.extend((str(key), _scalar(item)) for item in value if item is not None)
            else:
                items.append((str(key), _scalar(value)))
    else:
        for key, value in params:
            items.append((str(key), _scalar(value)))
    return urlencode(items, doseq=False, quote_via=quote)


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, bytes):
        return value.decode()
    return str(value)


# ------------------------------------------------------------------------ Headers


class Headers:
    """Case-insensitive, order-preserving header container."""

    __slots__ = ("_list",)

    def __init__(self, headers: Any = None) -> None:
        if headers is None:
            self._list: list[tuple[str, str]] = []
        elif isinstance(headers, Headers):
            self._list = list(headers._list)
        elif isinstance(headers, Mapping):
            self._list = [(str(key), str(value)) for key, value in headers.items()]
        else:
            self._list = [(_dec(k), _dec(v)) for k, v in headers]

    def multi_items(self) -> list[tuple[str, str]]:
        return list(self._list)

    def items(self) -> list[tuple[str, str]]:
        seen: dict[str, list[str]] = {}
        for key, value in self._list:
            seen.setdefault(key.lower(), []).append(value)
        return [(key, ", ".join(values)) for key, values in seen.items()]

    def get(self, key: str, default: Any = None) -> Any:
        lowered = key.lower()
        values = [value for name, value in self._list if name.lower() == lowered]
        return ", ".join(values) if values else default

    def get_list(self, key: str) -> list[str]:
        lowered = key.lower()
        return [value for name, value in self._list if name.lower() == lowered]

    def __getitem__(self, key: str) -> str:
        value = self.get(key)
        if value is None:
            raise KeyError(key)
        return cast(str, value)

    def __setitem__(self, key: str, value: str) -> None:
        lowered = key.lower()
        self._list = [(name, existing) for name, existing in self._list if name.lower() != lowered]
        self._list.append((key, value))

    def __delitem__(self, key: str) -> None:
        lowered = key.lower()
        remaining = [(name, value) for name, value in self._list if name.lower() != lowered]
        if len(remaining) == len(self._list):
            raise KeyError(key)
        self._list = remaining

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        lowered = key.lower()
        return any(name.lower() == lowered for name, _ in self._list)

    def __iter__(self) -> Iterator[str]:
        return iter([key for key, _ in self.items()])

    def __len__(self) -> int:
        return len(self.items())

    def keys(self) -> list[str]:
        return list(iter(self))

    def values(self) -> list[str]:
        return [value for _, value in self.items()]

    def copy(self) -> Headers:
        return Headers(self)

    def update(self, headers: Any = None) -> None:
        for key, value in Headers(headers).multi_items():
            self[key] = value

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Headers):
            return self.multi_items() == other.multi_items()
        return NotImplemented

    def __repr__(self) -> str:
        return f"Headers({self.multi_items()!r})"


def _dec(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("latin-1")
    return str(value)


# ------------------------------------------------------------------------ Cookies


_COOKIE_TOKEN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")


def _domain_matches(host: str, domain: str) -> bool:
    domain = domain.lstrip(".").lower()
    host = host.lower()
    if host == domain or host.endswith("." + domain):
        return True
    # RFC 2965: a single-label host also matches the ".local" variant.
    if "." not in host and domain == f"{host}.local":
        return True
    return False


_COOKIE_OCTAL = re.compile(r"\\([0-3][0-7]{2})")


def _unquote_cookie_value(value: str) -> str:
    def replace_octal(match: re.Match[str]) -> str:
        return chr(int(match.group(1), 8))

    value = _COOKIE_OCTAL.sub(replace_octal, value)
    return value.replace('\\"', '"').replace("\\\\", "\\")


def _quote_cookie_value(value: str) -> str:
    if _COOKIE_TOKEN.match(value or ""):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


class Cookies:
    """A flat cookie container — domain and path are accepted but not filtered."""

    __slots__ = ("_data", "_secure")

    def __init__(self, cookies: Any = None) -> None:
        self._data: dict[str, str] = {}
        self._secure: set[str] = set()
        if cookies is None:
            return
        if isinstance(cookies, Cookies):
            self._data.update(cookies._data)
            self._secure.update(cookies._secure)
        elif isinstance(cookies, Mapping):
            self._data.update({str(key): str(value) for key, value in cookies.items()})
        else:
            for key, value in cookies:
                self._data[str(key)] = str(value)

    def set(self, name: str, value: str, domain: str = "", path: str = "/", secure: bool = False) -> None:
        self._data[name] = value
        if secure:
            self._secure.add(name)
        else:
            self._secure.discard(name)

    def get(self, name: str, default: Any = None) -> Any:
        return self._data.get(name, default)

    def delete(self, name: str, domain: str | None = None, path: str | None = None) -> None:
        self._data.pop(name, None)
        self._secure.discard(name)

    def update(self, cookies: Any = None) -> None:
        self._data.update(Cookies(cookies)._data)

    def clear(self, domain: str | None = None, path: str | None = None) -> None:
        self._data.clear()
        self._secure.clear()

    def __getitem__(self, name: str) -> str:
        return self._data[name]

    def __setitem__(self, name: str, value: str) -> None:
        self._data[name] = value

    def __delitem__(self, name: str) -> None:
        del self._data[name]

    def __contains__(self, name: object) -> bool:
        return name in self._data

    def __iter__(self) -> Iterator[str]:
        return iter(list(self._data))

    def __len__(self) -> int:
        return len(self._data)

    def items(self) -> list[tuple[str, str]]:
        return list(self._data.items())

    def keys(self) -> list[str]:
        return list(self._data)

    def values(self) -> list[str]:
        return list(self._data.values())

    def set_cookie_header(self, scheme: str = "https") -> str:
        if scheme == "https":
            items = self._data.items()
        else:
            items = [(name, value) for name, value in self._data.items() if name not in self._secure]
        return "; ".join(f"{name}={_quote_cookie_value(value)}" for name, value in items)

    def extract_cookies(self, headers: Headers, host: str | None = None) -> None:
        for header in headers.get_list("set-cookie"):
            # Parsed by hand: cookie values may contain '=' (signed sessions do),
            # which ``http.cookies`` refuses to read.
            name_value, _, attribute_string = header.partition(";")
            name, separator, value = name_value.partition("=")
            name = name.strip()
            if not separator or not name:
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                value = _unquote_cookie_value(value[1:-1])
            attributes = [attribute.strip().lower() for attribute in attribute_string.split(";") if attribute.strip()]
            max_age = None
            secure = False
            domain = None
            for attribute in attributes:
                key, _, raw = attribute.partition("=")
                key = key.strip()
                if key == "max-age":
                    max_age = raw.strip()
                elif key == "secure":
                    secure = True
                elif key == "domain":
                    domain = raw.strip()
            if domain and host and not _domain_matches(host, domain):
                continue
            if max_age is not None and max_age.strip() == "0":
                self._data.pop(name, None)
                self._secure.discard(name)
                continue
            self._data[name] = value
            if secure:
                self._secure.add(name)
            else:
                self._secure.discard(name)

    def __repr__(self) -> str:
        return f"Cookies({self._data!r})"


# ------------------------------------------------------------------------ Streams


class ByteStream:
    """A buffered byte stream."""

    def __init__(self, content: bytes = b"") -> None:
        self._content = content

    def __iter__(self) -> Iterator[bytes]:
        if self._content:
            yield self._content

    def close(self) -> None:
        pass


class SyncByteStream:
    """Base class for streams the response iterates over."""

    def __iter__(self) -> Iterator[bytes]:  # pragma: no cover - abstract
        raise NotImplementedError

    def close(self) -> None:
        pass

    def __enter__(self) -> SyncByteStream:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


# ------------------------------------------------------------------ Request/Response


class Request:
    __slots__ = ("method", "url", "headers", "extensions", "content", "stream")

    def __init__(
        self,
        method: str,
        url: str | URL,
        headers: Any = None,
        content: bytes = b"",
        extensions: dict[str, Any] | None = None,
        stream: Any = None,
    ) -> None:
        self.method = method.upper()
        self.url = url if isinstance(url, URL) else URL(url)
        self.headers = Headers(headers)
        self.content = content
        self.extensions = extensions or {}
        self.stream = stream

    def read(self) -> Any:
        if self.stream is not None:
            return self.stream
        return self.content

    def __repr__(self) -> str:
        return f"<Request {self.method} {self.url}>"


class Response:
    """An HTTP response, either buffered or streaming."""

    def __init__(
        self,
        status_code: int,
        headers: Any = None,
        *,
        content: bytes | None = None,
        stream: SyncByteStream | None = None,
        url: str | URL | None = None,
        request: Request | None = None,
        extensions: dict[str, Any] | None = None,
        history: list[Response] | None = None,
        http_version: str = "HTTP/1.1",
    ) -> None:
        self.status_code = status_code
        self.headers = Headers(headers)
        self.url = url if isinstance(url, URL) else (URL(url) if url is not None else None)
        self.request = request
        self.extensions = extensions or {}
        self.history = history or []
        self.http_version = http_version
        self._stream = stream
        self._content = content

    # -- body ---------------------------------------------------------------

    @property
    def content(self) -> bytes:
        if self._content is None:
            self._content = _decode_body(b"".join(self.iter_raw()), self.headers.get("content-encoding"))
        return self._content

    @content.setter
    def content(self, value: bytes) -> None:
        self._content = value

    @property
    def encoding(self) -> str:
        content_type = self.headers.get("content-type", "")
        match = re.search(r'charset="?([^";]+)"?', content_type)
        return match.group(1) if match else "utf-8"

    @property
    def charset_encoding(self) -> str:
        return self.encoding

    @property
    def text(self) -> str:
        return self.content.decode(self.encoding, errors="replace")

    def json(self, **kwargs: Any) -> Any:
        if not self.content:
            return None
        return jsonlib.loads(self.content, **kwargs)

    def read(self) -> bytes:
        return self.content

    def iter_raw(self) -> Generator[bytes, None, None]:
        content = self._content
        if content is not None:
            def _buffered() -> Generator[bytes, None, None]:
                if content:
                    yield content

            return _buffered()
        if self._stream is None:  # pragma: no cover - defensive
            return iter([])  # type: ignore[return-value]
        return iter(self._stream)

    def iter_bytes(self, chunk_size: int | None = None) -> Generator[bytes, None, None]:
        encoding = self.headers.get("content-encoding")
        if encoding:
            data = _decode_body(b"".join(self.iter_raw()), encoding)
            if chunk_size is None:
                if data:
                    yield data
            else:
                for index in range(0, len(data), chunk_size):
                    yield data[index : index + chunk_size]
            return
        for chunk in self.iter_raw():
            if chunk_size is None:
                yield chunk
            else:
                for index in range(0, len(chunk), chunk_size):
                    yield chunk[index : index + chunk_size]

    def iter_text(self) -> Generator[str, None, None]:
        for chunk in self.iter_bytes():
            yield chunk.decode(self.encoding, errors="replace")

    def iter_lines(self) -> Generator[str, None, None]:
        buffered = b""
        for chunk in self.iter_bytes():
            buffered += chunk
            while b"\n" in buffered:
                line, buffered = buffered.split(b"\n", 1)
                yield line.rstrip(b"\r").decode(self.encoding, errors="replace")
        if buffered:
            yield buffered.rstrip(b"\r").decode(self.encoding, errors="replace")

    # -- helpers ------------------------------------------------------------

    @property
    def reason_phrase(self) -> str:
        try:
            return HTTPStatus(self.status_code).phrase
        except ValueError:  # pragma: no cover - non-standard status code
            return ""

    @property
    def cookies(self) -> Cookies:
        cookies = Cookies()
        cookies.extract_cookies(self.headers, host=self.url.host if self.url is not None else None)
        return cookies

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300

    @property
    def is_redirect(self) -> bool:
        return self.status_code in {301, 302, 303, 307, 308} and "location" in self.headers

    @property
    def is_client_error(self) -> bool:
        return 400 <= self.status_code < 500

    @property
    def is_server_error(self) -> bool:
        return 500 <= self.status_code < 600

    def raise_for_status(self) -> Response:
        if self.status_code >= 400:
            raise HTTPStatusError(f"{self.status_code} response for {self.url}", response=self)
        return self

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"<Response [{self.status_code}]>"


def _decode_body(data: bytes, encoding: str | None) -> bytes:
    if not data or not encoding:
        return data
    encoding = encoding.lower().strip()
    if encoding in {"identity", ""}:
        return data
    if encoding == "gzip":
        import gzip

        return gzip.decompress(data)
    if encoding == "deflate":
        import zlib

        try:
            return zlib.decompress(data)
        except zlib.error:  # pragma: no cover - raw deflate stream
            return zlib.decompress(data, -zlib.MAX_WBITS)
    if encoding == "br":
        try:
            import brotli  # type: ignore[import-not-found]
        except ModuleNotFoundError:  # pragma: no cover - optional
            return data
        return brotli.decompress(data)
    if encoding == "zstd":
        try:
            import zstandard  # type: ignore[import-not-found]
        except ModuleNotFoundError:  # pragma: no cover - optional
            return data
        return zstandard.ZstdDecompressor().decompress(data)
    return data  # pragma: no cover - unknown encoding


class HTTPStatusError(Exception):
    def __init__(self, message: str, response: Response) -> None:
        super().__init__(message)
        self.response = response


# ------------------------------------------------------------------- body encoding


def _encode_auth(auth: Any) -> str:
    import base64

    if isinstance(auth, (tuple, list)) and len(auth) == 2:
        user, password = auth
        raw = f"{user}:{password}".encode()
        return "Basic " + base64.b64encode(raw).decode()
    if hasattr(auth, "get_auth_header"):  # pragma: no cover - custom auth objects
        return cast(str, auth.get_auth_header())
    raise TypeError(f"Unsupported auth value: {auth!r}")  # pragma: no cover


def _iter_pairs(data: Any) -> Iterator[tuple[str, Any]]:
    if data is None:
        return
    if isinstance(data, Mapping):
        for key, value in data.items():
            yield str(key), value
    else:
        for key, value in data:
            yield str(key), value


def _iter_file_values(value: Any) -> Iterator[Any]:
    if isinstance(value, (list, tuple)) and value and all(
        isinstance(item, tuple) or hasattr(item, "read") for item in value
    ):
        yield from value
    else:
        yield value


def _encode_multipart(data: Any, files: Any, boundary: bytes) -> bytes:
    chunks: list[bytes] = []
    delimiter = b"--" + boundary

    for name, value in _iter_pairs(data):
        values = value if isinstance(value, (list, tuple)) else [value]
        for item in values:
            chunks.append(delimiter)
            chunks.append(f'Content-Disposition: form-data; name="{name}"'.encode())
            chunks.append(b"")
            chunks.append(item if isinstance(item, bytes) else str(item).encode())

    for name, value in _iter_pairs(files):
        for item in _iter_file_values(value):
            if isinstance(item, tuple):
                parts = list(item)
                filename = parts[0]
                content = parts[1]
                content_type = parts[2] if len(parts) > 2 else None
                extra_headers = parts[3] if len(parts) > 3 else None
            else:
                filename = os.path.basename(getattr(item, "name", "upload"))
                content = item
                content_type = None
                extra_headers = None
            if content_type is None:
                content_type = mimetypes.guess_type(str(filename))[0] or "application/octet-stream"
            if hasattr(content, "read"):
                content = content.read()
            if isinstance(content, str):
                content = content.encode()
            chunks.append(delimiter)
            if filename is None:
                disposition = f'Content-Disposition: form-data; name="{name}"'
            else:
                disposition = f'Content-Disposition: form-data; name="{name}"; filename="{filename}"'
            chunks.append(disposition.encode())
            for header_name, header_value in Headers(extra_headers).multi_items():
                chunks.append(f"{header_name}: {header_value}".encode())
            chunks.append(f"Content-Type: {content_type}".encode())
            chunks.append(b"")
            chunks.append(content)

    chunks.append(delimiter + b"--")
    chunks.append(b"")
    return b"\r\n".join(chunks)


def encode_request(
    *,
    content: Any = None,
    data: Any = None,
    files: Any = None,
    json: Any = None,
    headers: Headers,
) -> tuple[bytes | Iterator[bytes] | None, bytes | None]:
    """Return ``(body, boundary)`` for the given request arguments."""

    if json is not None:
        body = jsonlib.dumps(json, separators=(",", ":"), ensure_ascii=False).encode()
        if "content-type" not in headers:
            headers["content-type"] = "application/json"
        return body, None

    if files:
        boundary = f"pboot-{abs(hash(object())):x}".encode()
        body = _encode_multipart(data, files, boundary)
        headers["content-type"] = f"multipart/form-data; boundary={boundary.decode()}"
        return body, boundary

    if data is not None and isinstance(data, GeneratorType):
        # An iterable body: sent chunk by chunk, without a Content-Length.
        return cast("Iterator[bytes]", data), None

    if data is not None and isinstance(data, (bytes, bytearray, memoryview, str)):
        # A pre-encoded body handed over as ``data=``.
        return (data.encode() if isinstance(data, str) else bytes(data)), None

    if data is not None:
        items: list[tuple[str, str]] = []
        for key, value in _iter_pairs(data):
            if isinstance(value, (list, tuple)):
                items.extend((key, _scalar(item)) for item in value)
            else:
                items.append((key, _scalar(value)))
        if "content-type" not in headers:
            headers["content-type"] = "application/x-www-form-urlencoded"
        return urlencode(items, quote_via=quote).encode(), None

    if content is None:
        return None, None
    if isinstance(content, str):
        return content.encode(), None
    if isinstance(content, (bytes, bytearray, memoryview)):
        return bytes(content), None
    if isinstance(content, GeneratorType):
        return cast("Iterator[bytes]", content), None
    if isinstance(content, Iterable):
        return iter([item if isinstance(item, bytes) else str(item).encode() for item in content]), None
    return None, None  # pragma: no cover - unsupported content type


# ------------------------------------------------------------------------- Client


class BaseTransport:
    def handle_request(self, request: Request) -> Response:  # pragma: no cover - abstract
        raise NotImplementedError

    async def handle_async_request(self, request: Request) -> Response:  # pragma: no cover - abstract
        raise NotImplementedError

    def close(self) -> None:
        pass


class Client:
    """A synchronous HTTP client bound to a transport."""

    def __init__(
        self,
        *,
        base_url: str = "",
        headers: Any = None,
        transport: BaseTransport | None = None,
        follow_redirects: bool = False,
        cookies: Any = None,
    ) -> None:
        self.base_url = URL(base_url) if base_url else URL("")
        if base_url and not self.base_url._raw_path_str.endswith("/"):
            self.base_url = self.base_url.copy_with(path=self.base_url._raw_path_str + "/")
        self.headers = Headers(headers)
        self.cookies = Cookies(cookies)
        self.follow_redirects = follow_redirects
        self._transport = transport or BaseTransport()
        self._state: dict[str, Any] = {}

    # -- url ----------------------------------------------------------------

    def _merge_url(self, url: str | URL) -> URL:
        target = url if isinstance(url, URL) else URL(url)
        if target.host:
            return target
        base = self.base_url
        if not base.host:
            return target
        merged = URL(f"{base.scheme}://{base.netloc}")
        merged._raw_path_str = base._raw_path_str + target._raw_path_str.lstrip("/")
        merged._path = unquote(merged._raw_path_str)
        merged._query = target._query
        return merged

    # -- request building ---------------------------------------------------

    def build_request(
        self,
        method: str,
        url: str | URL,
        *,
        content: Any = None,
        data: Any = None,
        files: Any = None,
        json: Any = None,
        params: Any = None,
        headers: Any = None,
        cookies: Any = None,
        auth: Any = None,
        extensions: dict[str, Any] | None = None,
    ) -> Request:
        target = self._merge_url(url).merge_params(params)

        merged_headers = self.headers.copy()
        for header_name, header_value in Headers(headers).multi_items():
            if header_name.lower() in {"accept", "accept-encoding", "connection", "host", "authorization"}:
                merged_headers[header_name] = header_value
            else:
                merged_headers._list.append((header_name, header_value))
        if "host" not in merged_headers:
            merged_headers["host"] = target.netloc
        if "accept" not in merged_headers:
            merged_headers["accept"] = "*/*"
        if "accept-encoding" not in merged_headers:
            merged_headers["accept-encoding"] = "gzip, deflate, zstd"
        if "connection" not in merged_headers:
            merged_headers["connection"] = "keep-alive"
        if auth is not None and auth is not USE_CLIENT_DEFAULT and "authorization" not in merged_headers:
            merged_headers["authorization"] = _encode_auth(auth)

        body, _boundary = encode_request(content=content, data=data, files=files, json=json, headers=merged_headers)

        jar = Cookies(self.cookies)
        jar.update(cookies)
        if len(jar):
            merged_headers["cookie"] = jar.set_cookie_header(target.scheme)

        stream = None
        if body is not None and not isinstance(body, bytes):
            stream = body
            body_bytes = b""
        else:
            body_bytes = body or b""

        if stream is not None:
            merged_headers["transfer-encoding"] = "chunked"
        elif body_bytes and "content-length" not in merged_headers:
            merged_headers["content-length"] = str(len(body_bytes))

        return Request(
            method,
            target,
            headers=merged_headers,
            content=body_bytes,
            extensions=extensions,
            stream=stream,
        )

    # -- sending ------------------------------------------------------------

    def send(
        self,
        request: Request,
        *,
        stream: bool = False,
        follow_redirects: Any = USE_CLIENT_DEFAULT,
    ) -> Response:
        follow = self.follow_redirects if follow_redirects is USE_CLIENT_DEFAULT else bool(follow_redirects)
        history: list[Response] = []

        while True:
            response = self._transport.handle_request(request)
            response.request = request
            response.url = request.url
            self.cookies.extract_cookies(response.headers)

            if not follow or not response.is_redirect or len(history) >= 20:
                break

            history.append(response)
            response.read()
            response.close()

            location = response.headers["location"]
            url = self._merge_url(urljoin(str(request.url), location))
            method = request.method
            content: bytes | None = request.content or None
            drop_body = False
            if response.status_code == 303 and method != "HEAD":
                method, drop_body = "GET", True
            elif response.status_code in (301, 302) and method not in {"GET", "HEAD"}:
                method, drop_body = "GET", True
            if drop_body:
                content = None
            carried = [
                (name, value)
                for name, value in request.headers.multi_items()
                if name.lower() not in {"host", "cookie", "content-type", "content-length", "transfer-encoding"}
            ]
            request = self.build_request(method, url, headers=carried, content=content)

        if history:
            response.history = history
        if not stream:
            # Buffer the body right away: server-side exceptions surface here,
            # exactly like a non-streaming request in httpx.
            response.read()
            response.close()
        return response

    def request(
        self,
        method: str,
        url: str | URL,
        *,
        content: Any = None,
        data: Any = None,
        files: Any = None,
        json: Any = None,
        params: Any = None,
        headers: Any = None,
        cookies: Any = None,
        auth: Any = None,
        follow_redirects: Any = USE_CLIENT_DEFAULT,
        timeout: Any = None,
        extensions: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> Response:
        request = self.build_request(
            method,
            url,
            content=content,
            data=data,
            files=files,
            json=json,
            params=params,
            headers=headers,
            cookies=cookies,
            auth=auth,
            extensions=extensions,
        )
        return self.send(request, stream=stream, follow_redirects=follow_redirects)

    def get(self, url: str | URL, **kwargs: Any) -> Response:
        return self.request("GET", url, **kwargs)

    def options(self, url: str | URL, **kwargs: Any) -> Response:
        return self.request("OPTIONS", url, **kwargs)

    def head(self, url: str | URL, **kwargs: Any) -> Response:
        return self.request("HEAD", url, **kwargs)

    def post(self, url: str | URL, **kwargs: Any) -> Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str | URL, **kwargs: Any) -> Response:
        return self.request("PUT", url, **kwargs)

    def patch(self, url: str | URL, **kwargs: Any) -> Response:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str | URL, **kwargs: Any) -> Response:
        return self.request("DELETE", url, **kwargs)

    def stream(self, method: str, url: str | URL, **kwargs: Any) -> _StreamContextManager:
        return _StreamContextManager(self, method, url, kwargs)

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


class _StreamContextManager:
    def __init__(self, client: Client, method: str, url: str | URL, kwargs: dict[str, Any]) -> None:
        self._client = client
        self._method = method
        self._url = url
        self._kwargs = kwargs
        self._response: Response | None = None

    def __enter__(self) -> Response:
        request = self._client.build_request(self._method, self._url, **self._kwargs)
        self._response = self._client.send(request, stream=True)
        return self._response

    def __exit__(self, *args: Any) -> None:
        if self._response is not None:
            self._response.close()


# ------------------------------------------------------------------- async client


class ASGITransport(BaseTransport):
    """Runs an ASGI application in-process and buffers its response."""

    def __init__(self, app: ASGIApp, raise_app_exceptions: bool = True, root_path: str = "") -> None:
        self.app = app
        self.raise_app_exceptions = raise_app_exceptions
        self.root_path = root_path

    async def handle_async_request(self, request: Request) -> Response:
        scheme = request.url.scheme
        port = request.url.port or DEFAULT_PORTS.get(scheme, 80)
        headers = [(key.lower().encode(), value.encode()) for key, value in request.headers.multi_items()]
        scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": request.method,
            "headers": headers,
            "scheme": scheme,
            "path": request.url.path,
            "raw_path": request.url.raw_path.split(b"?", 1)[0],
            "query_string": request.url.query,
            "root_path": self.root_path,
            "client": ("127.0.0.1", 123),
            "server": (request.url.host, port),
            "state": {},
        }

        body = request.read()
        if not isinstance(body, bytes):  # pragma: no cover - streaming bodies are rare here
            body = b"".join(body)

        request_sent = False
        status_code = 500
        response_headers: list[tuple[bytes, bytes]] = []
        chunks: list[bytes] = []

        import anyio

        response_complete = anyio.Event()

        async def receive() -> Message:
            nonlocal request_sent
            if request_sent:
                # Wait for the response instead of disconnecting immediately, so
                # that exceptions raised by the application are not cancelled.
                await response_complete.wait()
                return {"type": "http.disconnect"}
            request_sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: Message) -> None:
            nonlocal status_code, response_headers
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_headers = list(message.get("headers", []))
            elif message["type"] == "http.response.body":
                chunks.append(bytes(message.get("body", b"")))
                if not message.get("more_body", False):
                    response_complete.set()

        await self.app(scope, receive, send)
        return Response(
            status_code,
            [(key.decode(), value.decode()) for key, value in response_headers],
            content=b"".join(chunks),
            url=request.url,
            request=request,
        )

    def handle_request(self, request: Request) -> Response:  # pragma: no cover - async only transport
        raise NotImplementedError("ASGITransport is asynchronous; use AsyncClient.")


class AsyncClient:
    """An asynchronous HTTP client bound to a transport."""

    def __init__(
        self,
        *,
        base_url: str = "",
        headers: Any = None,
        transport: BaseTransport | None = None,
        follow_redirects: bool = False,
        cookies: Any = None,
    ) -> None:
        self._client = Client(
            base_url=base_url,
            headers=headers,
            transport=transport,
            follow_redirects=follow_redirects,
            cookies=cookies,
        )
        self.headers = self._client.headers
        self.cookies = self._client.cookies

    async def request(self, method: str, url: str | URL, **kwargs: Any) -> Response:
        request = self._client.build_request(method, url, **kwargs)
        transport = self._client._transport
        response = await transport.handle_async_request(request)
        response.request = request
        response.url = request.url
        self.cookies.extract_cookies(response.headers)
        return response

    async def get(self, url: str | URL, **kwargs: Any) -> Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str | URL, **kwargs: Any) -> Response:
        return await self.request("POST", url, **kwargs)

    async def put(self, url: str | URL, **kwargs: Any) -> Response:
        return await self.request("PUT", url, **kwargs)

    async def patch(self, url: str | URL, **kwargs: Any) -> Response:
        return await self.request("PATCH", url, **kwargs)

    async def delete(self, url: str | URL, **kwargs: Any) -> Response:
        return await self.request("DELETE", url, **kwargs)

    async def head(self, url: str | URL, **kwargs: Any) -> Response:
        return await self.request("HEAD", url, **kwargs)

    async def options(self, url: str | URL, **kwargs: Any) -> Response:
        return await self.request("OPTIONS", url, **kwargs)

    async def aclose(self) -> None:
        self._client.close()

    async def __aenter__(self) -> AsyncClient:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()


__all__ = [
    "USE_CLIENT_DEFAULT",
    "ASGITransport",
    "AsyncClient",
    "BaseTransport",
    "ByteStream",
    "Client",
    "Cookies",
    "Headers",
    "HTTPStatusError",
    "Request",
    "Response",
    "SyncByteStream",
    "URL",
    "encode_request",
]
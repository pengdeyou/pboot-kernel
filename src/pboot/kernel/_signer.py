"""Cookie signing primitives.

This module replaces the ``itsdangerous`` dependency with an implementation
that is byte-for-byte compatible with it on the wire, so cookies signed by an
older pboot release keep validating after an upgrade.

The layout follows the upstream library on purpose: ``Signer`` derives a key
from ``(salt, secret_key)`` and appends a base64 signature, ``TimestampSigner``
prefixes the signature with a base64 timestamp, and the ``Serializer`` family
wraps that into ``dumps``/``loads``.
"""

from __future__ import annotations

import base64
import collections.abc as cabc
import hashlib
import hmac
import json
import struct
import string
import time
import typing as t
import zlib
from datetime import datetime, timezone

__all__ = [
    "BadData",
    "BadPayload",
    "BadSignature",
    "BadTimeSignature",
    "Signer",
    "SignatureExpired",
    "TimestampSigner",
    "URLSafeSerializer",
    "URLSafeTimedSerializer",
    "none_algorithm",
]

_base64_alphabet = f"{string.ascii_letters}{string.digits}-_=".encode("ascii")

_int64_struct = struct.Struct(">Q")


def want_bytes(value: str | bytes, encoding: str = "utf-8", errors: str = "strict") -> bytes:
    if isinstance(value, str):
        return value.encode(encoding, errors)
    return value


def base64_encode(value: str | bytes) -> bytes:
    return base64.urlsafe_b64encode(want_bytes(value)).rstrip(b"=")


def base64_decode(value: str | bytes) -> bytes:
    value = want_bytes(value, encoding="ascii", errors="ignore")
    value += b"=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(value)
    except (TypeError, ValueError) as exc:
        raise BadData("Invalid base64-encoded data") from exc


def int_to_bytes(num: int) -> bytes:
    return _int64_struct.pack(num).lstrip(b"\x00")


def bytes_to_int(value: bytes) -> int:
    return _int64_struct.unpack(value.rjust(8, b"\x00"))[0]


# ------------------------------------------------------------------ exceptions


class BadData(Exception):
    """Base class for every error raised by this module."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message

    def __str__(self) -> str:
        return self.message


class BadSignature(BadData):
    """Raised when a signature does not match the value."""

    def __init__(self, message: str, payload: t.Any | None = None) -> None:
        super().__init__(message)
        self.payload = payload


class BadTimeSignature(BadSignature):
    """Raised when the timestamp of a timed signature is unusable."""

    def __init__(
        self,
        message: str,
        payload: t.Any | None = None,
        date_signed: datetime | None = None,
    ) -> None:
        super().__init__(message, payload)
        self.date_signed = date_signed


class SignatureExpired(BadTimeSignature):
    """Raised when a signature is older (or newer) than ``max_age``."""


class BadPayload(BadData):
    """Raised when a signed payload cannot be decoded."""

    def __init__(self, message: str, original_error: Exception | None = None) -> None:
        super().__init__(message)
        self.original_error = original_error


# ------------------------------------------------------------------- algorithms


class _NoneAlgorithm:
    def get_signature(self, key: bytes, value: bytes) -> bytes:
        return b""

    def verify_signature(self, key: bytes, value: bytes, sig: bytes) -> bool:
        return True


none_algorithm = _NoneAlgorithm()


class _HMACAlgorithm:
    def __init__(self, digest_method: t.Any = None) -> None:
        self.digest_method = digest_method or hashlib.sha1

    def get_signature(self, key: bytes, value: bytes) -> bytes:
        return hmac.new(key, msg=value, digestmod=self.digest_method).digest()

    def verify_signature(self, key: bytes, value: bytes, sig: bytes) -> bool:
        return hmac.compare_digest(sig, self.get_signature(key, value))


def _make_keys_list(secret_key: str | bytes | cabc.Iterable[str] | cabc.Iterable[bytes]) -> list[bytes]:
    if isinstance(secret_key, (str, bytes)):
        return [want_bytes(secret_key)]
    return [want_bytes(key) for key in secret_key]


# ---------------------------------------------------------------------- signers


class Signer:
    """Signs bytes and verifies the signature, with key rotation support."""

    default_digest_method: t.Any = staticmethod(hashlib.sha1)
    default_key_derivation = "django-concat"

    def __init__(
        self,
        secret_key: str | bytes | cabc.Iterable[str] | cabc.Iterable[bytes],
        salt: str | bytes | None = b"itsdangerous.Signer",
        sep: str | bytes = b".",
        key_derivation: str | None = None,
        digest_method: t.Any | None = None,
        algorithm: t.Any | None = None,
    ) -> None:
        self.secret_keys = _make_keys_list(secret_key)
        self.sep = want_bytes(sep)
        if self.sep in _base64_alphabet:
            raise ValueError(
                "The given separator cannot be used because it may be contained"
                " in the signature itself. ASCII letters, digits, and '-_=' must"
                " not be used."
            )
        self.salt = b"itsdangerous.Signer" if salt is None else want_bytes(salt)
        self.key_derivation = key_derivation or self.default_key_derivation
        self.digest_method = digest_method or self.default_digest_method
        self.algorithm = algorithm or _HMACAlgorithm(self.digest_method)

    @property
    def secret_key(self) -> bytes:
        return self.secret_keys[-1]

    def derive_key(self, secret_key: str | bytes | None = None) -> bytes:
        if secret_key is None:
            secret_key = self.secret_keys[-1]
        else:
            secret_key = want_bytes(secret_key)

        if self.key_derivation == "concat":
            return self.digest_method(self.salt + secret_key).digest()
        if self.key_derivation == "django-concat":
            return self.digest_method(self.salt + b"signer" + secret_key).digest()
        if self.key_derivation == "hmac":
            mac = hmac.new(secret_key, digestmod=self.digest_method)
            mac.update(self.salt)
            return mac.digest()
        if self.key_derivation == "none":
            return secret_key
        raise TypeError("Unknown key derivation method")

    def get_signature(self, value: str | bytes) -> bytes:
        value = want_bytes(value)
        return base64_encode(self.algorithm.get_signature(self.derive_key(), value))

    def sign(self, value: str | bytes) -> bytes:
        value = want_bytes(value)
        return value + self.sep + self.get_signature(value)

    def verify_signature(self, value: str | bytes, sig: str | bytes) -> bool:
        try:
            sig = base64_decode(sig)
        except Exception:
            return False
        value = want_bytes(value)
        for secret_key in reversed(self.secret_keys):
            if self.algorithm.verify_signature(self.derive_key(secret_key), value, sig):
                return True
        return False

    def unsign(self, signed_value: str | bytes) -> bytes:
        signed_value = want_bytes(signed_value)
        if self.sep not in signed_value:
            raise BadSignature(f"No {self.sep!r} found in value")
        value, sig = signed_value.rsplit(self.sep, 1)
        if self.verify_signature(value, sig):
            return value
        raise BadSignature(f"Signature {sig!r} does not match", payload=value)

    def validate(self, signed_value: str | bytes) -> bool:
        try:
            self.unsign(signed_value)
            return True
        except BadSignature:
            return False


class TimestampSigner(Signer):
    """A signer that embeds the signing time and can enforce ``max_age``."""

    def get_timestamp(self) -> int:
        return int(time.time())

    def timestamp_to_datetime(self, ts: int) -> datetime:
        return datetime.fromtimestamp(ts, tz=timezone.utc)

    def sign(self, value: str | bytes) -> bytes:
        value = want_bytes(value)
        timestamp = base64_encode(int_to_bytes(self.get_timestamp()))
        value = value + self.sep + timestamp
        return value + self.sep + self.get_signature(value)

    def unsign(
        self,
        signed_value: str | bytes,
        max_age: int | None = None,
        return_timestamp: bool = False,
    ) -> t.Any:
        try:
            result = super().unsign(signed_value)
            sig_error: BadSignature | None = None
        except BadSignature as exc:
            sig_error = exc
            result = exc.payload or b""

        if self.sep not in result:
            if sig_error is not None:
                raise sig_error
            raise BadTimeSignature("timestamp missing", payload=result)

        value, ts_bytes = result.rsplit(self.sep, 1)
        ts_int: int | None = None
        ts_dt: datetime | None = None

        try:
            ts_int = bytes_to_int(base64_decode(ts_bytes))
        except Exception:
            pass

        if sig_error is not None:
            if ts_int is not None:
                try:
                    ts_dt = self.timestamp_to_datetime(ts_int)
                except (ValueError, OSError, OverflowError) as exc:  # pragma: no cover
                    raise BadTimeSignature("Malformed timestamp", payload=value) from exc
            raise BadTimeSignature(str(sig_error), payload=value, date_signed=ts_dt)

        if ts_int is None:
            raise BadTimeSignature("Malformed timestamp", payload=value)

        if max_age is not None:
            age = self.get_timestamp() - ts_int
            if age > max_age:
                raise SignatureExpired(
                    f"Signature age {age} > {max_age} seconds",
                    payload=value,
                    date_signed=self.timestamp_to_datetime(ts_int),
                )
            if age < 0:
                raise SignatureExpired(
                    f"Signature age {age} < 0 seconds",
                    payload=value,
                    date_signed=self.timestamp_to_datetime(ts_int),
                )

        if return_timestamp:
            return value, self.timestamp_to_datetime(ts_int)
        return value

    def validate(self, signed_value: str | bytes, max_age: int | None = None) -> bool:
        try:
            self.unsign(signed_value, max_age=max_age)
            return True
        except BadSignature:
            return False


# -------------------------------------------------------------------- serializers


class _CompactJSON:
    """The default payload codec: JSON without optional whitespace."""

    @staticmethod
    def loads(payload: str | bytes) -> t.Any:
        return json.loads(payload)

    @staticmethod
    def dumps(obj: t.Any, **kwargs: t.Any) -> str:
        kwargs.setdefault("separators", (",", ":"))
        return json.dumps(obj, **kwargs)


def _is_text_serializer(serializer: t.Any) -> bool:
    return isinstance(serializer.dumps({}), str)


class Serializer:
    """Serializes an object, signs it, and verifies it again on ``loads``."""

    default_serializer: t.Any = _CompactJSON
    default_signer: type[Signer] = Signer
    default_fallback_signers: list[t.Any] = []

    def __init__(
        self,
        secret_key: str | bytes | cabc.Iterable[str] | cabc.Iterable[bytes],
        salt: str | bytes | None = b"itsdangerous",
        serializer: t.Any | None = None,
        serializer_kwargs: dict[str, t.Any] | None = None,
        signer: type[Signer] | None = None,
        signer_kwargs: dict[str, t.Any] | None = None,
        fallback_signers: list[t.Any] | None = None,
    ) -> None:
        self.secret_keys = _make_keys_list(secret_key)
        self.salt = want_bytes(salt) if salt is not None else None
        self.serializer = serializer if serializer is not None else self.default_serializer
        self.is_text_serializer = _is_text_serializer(self.serializer)
        self.signer = signer or self.default_signer
        self.signer_kwargs = signer_kwargs or {}
        self.fallback_signers = (
            list(self.default_fallback_signers) if fallback_signers is None else fallback_signers
        )
        self.serializer_kwargs = serializer_kwargs or {}

    @property
    def secret_key(self) -> bytes:
        return self.secret_keys[-1]

    def load_payload(self, payload: bytes, serializer: t.Any | None = None) -> t.Any:
        use_serializer = self.serializer if serializer is None else serializer
        is_text = self.is_text_serializer if serializer is None else _is_text_serializer(serializer)
        try:
            if is_text:
                return use_serializer.loads(payload.decode("utf-8"))
            return use_serializer.loads(payload)
        except Exception as exc:
            raise BadPayload(
                "Could not load the payload because an exception occurred on unserializing the data.",
                original_error=exc,
            ) from exc

    def dump_payload(self, obj: t.Any) -> bytes:
        return want_bytes(self.serializer.dumps(obj, **self.serializer_kwargs))

    def make_signer(self, salt: str | bytes | None = None) -> Signer:
        return self.signer(self.secret_keys, salt=self.salt if salt is None else salt, **self.signer_kwargs)

    def iter_unsigners(self, salt: str | bytes | None = None) -> cabc.Iterator[Signer]:
        yield self.make_signer(salt)
        for fallback in self.fallback_signers:
            if isinstance(fallback, dict):
                kwargs = fallback
                fallback = self.signer
            elif isinstance(fallback, tuple):
                fallback, kwargs = fallback
            else:
                kwargs = self.signer_kwargs
            for secret_key in self.secret_keys:
                yield fallback(secret_key, salt=self.salt if salt is None else salt, **kwargs)

    def dumps(self, obj: t.Any, salt: str | bytes | None = None) -> t.Any:
        payload = want_bytes(self.dump_payload(obj))
        rv = self.make_signer(salt).sign(payload)
        if self.is_text_serializer:
            return rv.decode("utf-8")
        return rv

    def loads(self, s: str | bytes, salt: str | bytes | None = None, **kwargs: t.Any) -> t.Any:
        s = want_bytes(s)
        last_exception: BadSignature | None = None
        for signer in self.iter_unsigners(salt):
            try:
                return self.load_payload(signer.unsign(s))
            except BadSignature as exc:
                last_exception = exc
        raise t.cast(BadSignature, last_exception)


class _URLSafeSerializerMixin:
    """Compresses (when worthwhile) and base64-encodes the payload."""

    default_serializer: t.Any = _CompactJSON

    def load_payload(self, payload: bytes, *args: t.Any, **kwargs: t.Any) -> t.Any:
        decompress = False
        if payload.startswith(b"."):
            payload = payload[1:]
            decompress = True
        try:
            data = base64_decode(payload)
        except Exception as exc:
            raise BadPayload(
                "Could not base64 decode the payload because of an exception",
                original_error=exc,
            ) from exc
        if decompress:
            try:
                data = zlib.decompress(data)
            except Exception as exc:
                raise BadPayload(
                    "Could not zlib decompress the payload before decoding the payload",
                    original_error=exc,
                ) from exc
        return super().load_payload(data, *args, **kwargs)  # type: ignore[misc]

    def dump_payload(self, obj: t.Any) -> bytes:
        data = super().dump_payload(obj)  # type: ignore[misc]
        is_compressed = False
        compressed = zlib.compress(data)
        if len(compressed) < (len(data) - 1):
            data = compressed
            is_compressed = True
        base64d = base64_encode(data)
        if is_compressed:
            base64d = b"." + base64d
        return base64d


class URLSafeSerializer(_URLSafeSerializerMixin, Serializer):
    """A serializer that produces URL-safe strings."""


class TimedSerializer(Serializer):
    """A serializer that signs with a timestamp and enforces ``max_age``."""

    default_signer: type[Signer] = TimestampSigner

    def loads(
        self,
        s: str | bytes,
        max_age: int | None = None,
        return_timestamp: bool = False,
        salt: str | bytes | None = None,
    ) -> t.Any:
        s = want_bytes(s)
        last_exception: BadSignature | None = None
        for signer in self.iter_unsigners(salt):
            try:
                base64d, timestamp = signer.unsign(s, max_age=max_age, return_timestamp=True)
                payload = self.load_payload(base64d)
                if return_timestamp:
                    return payload, timestamp
                return payload
            except SignatureExpired:
                raise
            except BadSignature as exc:
                last_exception = exc
        raise t.cast(BadSignature, last_exception)


class URLSafeTimedSerializer(_URLSafeSerializerMixin, TimedSerializer):
    """The serializer used for signed session cookies."""

    default_signer = TimestampSigner
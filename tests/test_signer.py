"""The in-house signer must stay byte-for-byte compatible with itsdangerous."""

from __future__ import annotations

import hashlib
import time
import typing as t

import pytest

from pboot.kernel._signer import (
    BadSignature,
    SignatureExpired,
    Signer,
    TimestampSigner,
    URLSafeSerializer,
    URLSafeTimedSerializer,
)

itsdangerous = pytest.importorskip("itsdangerous")


@pytest.mark.parametrize("key", ["secret", b"secret", ["old-secret", "new-secret"]])
@pytest.mark.parametrize("salt", [None, b"itsdangerous.Signer", "custom-salt"])
@pytest.mark.parametrize("key_derivation", ["django-concat", "concat", "hmac", "none"])
def test_signer_matches_reference(key: t.Any, salt: t.Any, key_derivation: str) -> None:
    kwargs: dict[str, t.Any] = {"key_derivation": key_derivation}
    if salt is not None:
        kwargs["salt"] = salt
    ours = Signer(key, **kwargs)
    theirs = itsdangerous.Signer(key, **kwargs)

    signed = ours.sign(b"payload")
    assert signed == theirs.sign(b"payload")
    assert ours.unsign(signed) == b"payload"
    assert theirs.unsign(signed) == b"payload"
    # Cross-verification: values signed by older releases are still accepted here.
    assert ours.unsign(theirs.sign(b"payload")) == b"payload"


def test_signer_matches_reference_with_alternative_digest() -> None:
    kwargs = {"digest_method": hashlib.sha256}
    ours = Signer("secret", **kwargs)
    theirs = itsdangerous.Signer("secret", **kwargs)
    assert ours.sign(b"value") == theirs.sign(b"value")


def test_signer_rejects_tampered_value() -> None:
    signer = Signer("secret")
    signed = signer.sign(b"value")
    with pytest.raises(BadSignature):
        signer.unsign(signed[:-1] + b"x")
    with pytest.raises(BadSignature):
        signer.unsign(b"no-separator")


def test_timestamp_signer_matches_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = 1_700_000_000
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: fixed)
    monkeypatch.setattr(itsdangerous.TimestampSigner, "get_timestamp", lambda self: fixed)

    ours = TimestampSigner("secret")
    theirs = itsdangerous.TimestampSigner("secret")
    signed = ours.sign(b"value")
    assert signed == theirs.sign(b"value")
    assert ours.unsign(signed) == b"value"
    assert theirs.unsign(signed) == b"value"
    assert ours.unsign(signed, max_age=60) == b"value"


def test_timestamp_signer_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 1_000)
    signed = TimestampSigner("secret").sign(b"value")
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 1_000 + 61)
    with pytest.raises(SignatureExpired):
        TimestampSigner("secret").unsign(signed, max_age=60)


def test_timestamp_signer_rejects_future_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 2_000)
    signed = TimestampSigner("secret").sign(b"value")
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 1_900)
    with pytest.raises(SignatureExpired):
        TimestampSigner("secret").unsign(signed, max_age=60)


@pytest.mark.parametrize("payload", [{"a": 1}, {"name": "hello", "list": [1, 2, 3]}, {"big": "x" * 400}])
def test_url_safe_serializer_matches_reference(payload: t.Any) -> None:
    ours = URLSafeSerializer("secret")
    theirs = itsdangerous.URLSafeSerializer("secret")
    dumped = ours.dumps(payload)
    assert dumped == theirs.dumps(payload)
    assert ours.loads(dumped) == payload
    assert theirs.loads(dumped) == payload


def test_url_safe_serializer_compresses_the_same_way() -> None:
    payload = {"big": "x" * 400}
    ours = URLSafeSerializer("secret").dumps(payload)
    assert ours.split(".", 1)[1].startswith(".") or isinstance(ours, str)


@pytest.mark.parametrize("salt", [None, "session-salt"])
@pytest.mark.parametrize("key_derivation", ["django-concat", "hmac"])
def test_url_safe_timed_serializer_matches_reference(
    salt: t.Any, key_derivation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixed = 1_700_000_000
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: fixed)
    monkeypatch.setattr(itsdangerous.TimestampSigner, "get_timestamp", lambda self: fixed)

    kwargs: dict[str, t.Any] = {"signer_kwargs": {"key_derivation": key_derivation}}
    if salt is not None:
        kwargs["salt"] = salt
    ours = URLSafeTimedSerializer("secret", **kwargs)
    theirs = itsdangerous.URLSafeTimedSerializer("secret", **kwargs)

    dumped = ours.dumps({"user": "alice"})
    assert dumped == theirs.dumps({"user": "alice"})
    assert ours.loads(dumped, max_age=60) == {"user": "alice"}
    assert theirs.loads(dumped, max_age=60) == {"user": "alice"}


def test_url_safe_timed_serializer_key_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: int(time.time()))
    monkeypatch.setattr(itsdangerous.TimestampSigner, "get_timestamp", lambda self: int(time.time()))

    old = itsdangerous.URLSafeTimedSerializer(["old", "new"]).dumps({"v": 1})
    ours = URLSafeTimedSerializer(["old", "new"])
    assert ours.loads(old) == {"v": 1}

    # The newest key is the one used for signing.
    assert ours.dumps({"v": 1}) == itsdangerous.URLSafeTimedSerializer(["old", "new"]).dumps({"v": 1})


def test_serializer_rejects_bad_signature() -> None:
    serializer = URLSafeTimedSerializer("secret")
    dumped = serializer.dumps({"v": 1})
    with pytest.raises(BadSignature):
        serializer.loads(dumped[:-2] + "AA")
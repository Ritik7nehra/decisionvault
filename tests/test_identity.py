"""Sign-in claims, settings and data classes. No database or network needed."""

from __future__ import annotations

import base64
import json
import time

import pytest
from pydantic import ValidationError

from app.classes import allowed, highest
from app.config import Settings, secure_url
from app.signin import OidcProvider, SignInError, pkce_challenge, read_id_token

ISSUER = "https://id.example.com"


def make_token(**changes) -> str:
    claims = {
        "iss": ISSUER, "aud": "vault", "exp": time.time() + 300, "nonce": "n-1",
        "sub": "user-7", "email": "Jane@Example.com", "email_verified": True,
    } | changes
    claims = {name: value for name, value in claims.items() if value is not None}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"header.{body}.signature"


def read(token: str) -> dict:
    return read_id_token(token, issuer=ISSUER, client_id="vault", nonce="n-1")


def test_a_good_token_gives_the_account_and_address() -> None:
    assert read(make_token()) == {"subject": "user-7", "email": "jane@example.com"}


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "https://other.example.com"},
        {"aud": "another-app"},
        {"aud": ["vault", "another-app"]},  # several audiences and not addressed to us
        {"exp": time.time() - 600},
        {"nonce": "replayed"},
        {"nonce": None},
        {"sub": ""},
    ],
)
def test_a_wrong_claim_refuses_the_token(changes: dict) -> None:
    with pytest.raises(SignInError) as refused:
        read(make_token(**changes))

    assert refused.value.code == "provider"


def test_an_unverified_address_is_refused() -> None:
    with pytest.raises(SignInError) as refused:
        read(make_token(email_verified=False))

    assert refused.value.code == "not_verified"


def test_rubbish_is_refused_not_crashed_on() -> None:
    for token in ("", "a.b", "a.!!!.c", "a.bnVsbA.c"):
        with pytest.raises(SignInError):
            read(token)


@pytest.mark.parametrize(
    "found",
    [
        {"issuer": "https://evil.example.com"},
        {"token_endpoint": "http://id.example.com/token"},
        {"authorization_endpoint": "javascript:alert(1)"},
    ],
)
def test_provider_settings_that_do_not_fit_are_refused(found: dict) -> None:
    metadata = {
        "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
    } | found
    provider = OidcProvider(issuer=ISSUER, client_id="vault",
                            redirect_uri="https://vault.example.com/api/auth/callback",
                            fetch=lambda url, form=None: metadata)

    with pytest.raises(SignInError):
        provider.metadata()


def test_the_challenge_is_an_unpadded_sha256() -> None:
    challenge = pkce_challenge("a" * 64)

    assert len(challenge) == 43
    assert "=" not in challenge
    assert challenge != pkce_challenge("b" * 64)


def test_only_https_or_this_machine() -> None:
    assert secure_url("https://vault.example.com/x")
    assert secure_url("http://localhost:8765/api/auth/callback")
    assert secure_url("http://127.0.0.1:8765")
    assert not secure_url("http://vault.example.com")
    assert not secure_url("http://localhost.evil.example.com")
    assert not secure_url("ftp://localhost")


def test_sign_in_settings_must_be_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_REDIRECT_URI"):
        monkeypatch.delenv(name, raising=False)

    assert Settings(_env_file=None).oidc_issuer == ""  # off unless asked for
    with pytest.raises(ValidationError):
        Settings(_env_file=None, oidc_issuer=ISSUER)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, oidc_issuer="http://id.example.com", oidc_client_id="vault",
                 oidc_redirect_uri="https://vault.example.com/api/auth/callback")


def test_classes_are_ordered() -> None:
    assert allowed("public", "internal")
    assert not allowed("confidential", "internal")
    assert not allowed("restricted", "confidential")
    assert highest(["public", "restricted", "internal"]) == "restricted"
    assert highest([]) == "internal"

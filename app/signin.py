"""Optional sign-in with an OpenID Connect provider, using OAuth 2.1 with PKCE.

The provider only says who someone is. DecisionVault decides what they may do (the member it
was told about by email) and issues its own short-lived random session key, stored as a hash,
so a session can be ended at once. No JWT is used as a session.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import time
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg import Connection
from pydantic import BaseModel, Field

from app.audit import record_event
from app.config import secure_url
from app.db import Database, RateLimitError, find_member, member_actor
from app.models import WorkspaceCredentials

logger = logging.getLogger("decisionvault")

COOKIE = "dv_signin"
REQUEST_SECONDS = 600  # to finish signing in at the provider
HANDOFF_SECONDS = 60  # for the page to collect its session
PENDING_LIMIT = 20  # unfinished attempts per workspace


class SignInError(RuntimeError):
    """A reason code that is safe to show; details stay out of pages and addresses."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def fetch_json(url: str, form: dict[str, str] | None = None) -> dict[str, Any]:
    """GET, or POST a form. Redirects are not followed, so a secret is never passed on."""
    request = urllib.request.Request(
        url,
        data=urlencode(form).encode("ascii") if form else None,
        headers={"Accept": "application/json", "User-Agent": "DecisionVault"},
    )
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=10) as response:
        return json.loads(response.read(65_536))


def read_id_token(token: str, *, issuer: str, client_id: str, nonce: str) -> dict[str, str]:
    """Check the claims of an ID token received straight from the provider's token endpoint.

    The signature is not checked. OpenID Connect Core 3.1.3.7 allows this when the token
    arrives directly over TLS, which is the only way one reaches this function. Never use it
    for a token a browser or another caller hands in.
    """
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        audience = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        valid = (
            claims["iss"] == issuer
            and client_id in audience
            and (len(audience) == 1 or claims.get("azp") == client_id)
            and float(claims["exp"]) > time.time() - 60
            and secrets.compare_digest(str(claims["nonce"]), nonce)
        )
        subject = str(claims["sub"])
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise SignInError("provider") from exc
    if not valid or not 0 < len(subject) <= 255:
        raise SignInError("provider")
    email = claims.get("email")
    if not isinstance(email, str) or claims.get("email_verified") not in (True, "true"):
        raise SignInError("not_verified")
    return {"subject": subject, "email": email.strip().lower()}


class OidcProvider:
    def __init__(
        self,
        *,
        issuer: str,
        client_id: str,
        redirect_uri: str,
        client_secret: str = "",
        fetch: Callable[..., dict[str, Any]] = fetch_json,
    ) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self.client_secret = client_secret
        self.fetch = fetch
        self._metadata: dict[str, str] | None = None

    def metadata(self) -> dict[str, str]:
        if self._metadata is None:
            url = self.issuer.rstrip("/") + "/.well-known/openid-configuration"
            try:
                found = self.fetch(url)
                wanted = {
                    name: str(found[name])
                    for name in ("issuer", "authorization_endpoint", "token_endpoint")
                }
            except Exception as exc:
                logger.warning("Sign-in provider settings: %s", exc.__class__.__name__)
                raise SignInError("provider") from exc
            if wanted["issuer"] != self.issuer or not all(map(secure_url, wanted.values())):
                logger.warning("Sign-in provider settings do not match the configured issuer")
                raise SignInError("provider")
            self._metadata = wanted
        return self._metadata

    def authorization_url(self, *, state: str, nonce: str, verifier: str) -> str:
        endpoint = self.metadata()["authorization_endpoint"]
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "scope": "openid email",
                "state": state,
                "nonce": nonce,
                "code_challenge": pkce_challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
        return f"{endpoint}{'&' if '?' in endpoint else '?'}{query}"

    def exchange(self, code: str, *, verifier: str, nonce: str) -> dict[str, str]:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "client_id": self.client_id,
            "code_verifier": verifier,
        }
        if self.client_secret:
            form["client_secret"] = self.client_secret
        try:
            token = str(self.fetch(self.metadata()["token_endpoint"], form)["id_token"])
        except SignInError:
            raise
        except Exception as exc:
            # The class name only: the provider's message can repeat what was sent to it.
            logger.warning("Sign-in token exchange failed (%s)", exc.__class__.__name__)
            raise SignInError("provider") from exc
        return read_id_token(token, issuer=self.issuer, client_id=self.client_id, nonce=nonce)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class SignIns:
    """The steps of one sign-in, kept in the database so any server instance can finish it."""

    def __init__(self, database: Database, provider: OidcProvider, session_hours: int = 8) -> None:
        self.database = database
        self.provider = provider
        self.session_hours = session_hours

    def begin(self, workspace_id: UUID) -> tuple[str, str]:
        """(where to send the browser, the state to remember in its cookie)."""
        state, nonce, verifier = (secrets.token_urlsafe(n) for n in (32, 32, 64))
        url = self.provider.authorization_url(state=state, nonce=nonce, verifier=verifier)

        def operation(conn: Connection[Any]) -> None:
            if conn.execute(
                "SELECT 1 FROM workspaces WHERE id = %s", (workspace_id,)
            ).fetchone() is None:
                raise HTTPException(status_code=404, detail="There is no such workspace.")
            pending = conn.execute(
                """
                SELECT count(*) AS n FROM sign_in_requests
                WHERE workspace_id = %s AND expires_at > now() AND used_at IS NULL
                """,
                (workspace_id,),
            ).fetchone()["n"]
            if pending >= PENDING_LIMIT:
                raise RateLimitError("Too many unfinished sign-ins. Try again in ten minutes.")
            conn.execute(
                """
                INSERT INTO sign_in_requests
                    (state_hash, workspace_id, code_verifier, nonce, expires_at)
                VALUES (%s, %s, %s, %s, now() + %s::INT * INTERVAL '1 second')
                """,
                (_hash(state), workspace_id, verifier, nonce, REQUEST_SECONDS),
            )

        self.database.run_transaction(operation)
        return url, state

    def finish(self, state: str, code: str) -> tuple[UUID, str]:
        """The provider sent the browser back. Returns (workspace, one-time code for the page)."""

        def claim(conn: Connection[Any]) -> dict[str, Any] | None:
            # Marked used before anything else, so a repeated callback gets nothing.
            return conn.execute(
                """
                UPDATE sign_in_requests SET used_at = now()
                WHERE state_hash = %s AND used_at IS NULL AND expires_at > now()
                RETURNING workspace_id, code_verifier, nonce
                """,
                (_hash(state),),
            ).fetchone()

        attempt = self.database.run_transaction(claim)
        if attempt is None:
            raise SignInError("expired")
        workspace_id = attempt["workspace_id"]
        identity = self.provider.exchange(
            code, verifier=attempt["code_verifier"], nonce=attempt["nonce"]
        )
        handoff = secrets.token_urlsafe(32)

        def admit(conn: Connection[Any]) -> str | None:
            member = conn.execute(
                """
                SELECT id, identity_subject FROM workspace_members
                WHERE workspace_id = %s AND email = %s AND revoked_at IS NULL
                """,
                (workspace_id, identity["email"]),
            ).fetchone()
            refused = None
            if member is None:
                refused = "not_invited"
            elif member["identity_subject"] not in (None, identity["subject"]):
                # The address now belongs to a different account at the provider.
                refused = "other_account"
            if refused:
                record_event(conn, workspace_id, "sign-in", "sign_in_failed",
                             details={"reason": refused})
                return refused
            conn.execute(
                "UPDATE workspace_members SET identity_subject = %s WHERE id = %s",
                (identity["subject"], member["id"]),
            )
            conn.execute(
                """
                UPDATE sign_in_requests
                SET handoff_hash = %s, member_id = %s,
                    expires_at = now() + %s::INT * INTERVAL '1 second'
                WHERE state_hash = %s
                """,
                (_hash(handoff), member["id"], HANDOFF_SECONDS, _hash(state)),
            )
            return None

        if refused := self.database.run_transaction(admit):
            raise SignInError(refused)
        return workspace_id, handoff

    def session(self, workspace_id: UUID, handoff: str) -> dict[str, Any]:
        key = secrets.token_urlsafe(32)

        def operation(conn: Connection[Any]) -> dict[str, Any]:
            attempt = conn.execute(
                """
                UPDATE sign_in_requests SET handoff_hash = NULL
                WHERE workspace_id = %s AND handoff_hash = %s AND expires_at > now()
                RETURNING member_id
                """,
                (workspace_id, _hash(handoff)),
            ).fetchone()
            if attempt is None:
                raise SignInError("expired")
            member = conn.execute(
                """
                SELECT id, name, role FROM workspace_members
                WHERE id = %s AND revoked_at IS NULL
                """,
                (attempt["member_id"],),
            ).fetchone()
            if member is None:
                raise SignInError("not_invited")
            expires_at = conn.execute(
                """
                INSERT INTO member_sessions (key_hash, workspace_id, member_id, expires_at)
                VALUES (%s, %s, %s, now() + %s::INT * INTERVAL '1 hour')
                RETURNING expires_at
                """,
                (_hash(key), workspace_id, member["id"], self.session_hours),
            ).fetchone()["expires_at"]
            record_event(conn, workspace_id, member_actor(member["role"], member["name"], True),
                         "signed_in", details={"member_id": str(member["id"])})
            return {"key": key, "role": member["role"], "name": member["name"],
                    "expires_at": expires_at}

        return self.database.run_transaction(operation)

    def sign_out(self, workspace_id: UUID, key: str) -> None:
        def operation(conn: Connection[Any]) -> None:
            member = find_member(conn, workspace_id, _hash(key))
            if member is None or not member["signed_in"]:
                return  # nothing to end, and nothing to learn from asking
            conn.execute(
                "UPDATE member_sessions SET expires_at = now() WHERE key_hash = %s",
                (_hash(key),),
            )
            record_event(conn, workspace_id, member_actor(member["role"], member["name"], True),
                         "signed_out", details={"member_id": str(member["id"])})

        self.database.run_transaction(operation)


# ---------- web endpoints ----------

router = APIRouter()


class SessionRequest(BaseModel):
    workspace_id: UUID
    code: str = Field(min_length=20, max_length=256)


class Session(BaseModel):
    key: str
    role: str
    name: str
    expires_at: Any


def _sign_ins(request: Request) -> SignIns:
    sign_ins: SignIns | None = request.app.state.sign_ins
    if sign_ins is None:
        raise HTTPException(status_code=404, detail="Sign-in is not set up on this server.")
    return sign_ins


def _back_to_page(fragment: str) -> RedirectResponse:
    # After "#", so it is never sent to a server or written to an access log.
    response = RedirectResponse(f"/#{fragment}", status_code=303)
    response.delete_cookie(COOKIE, path="/api/auth")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/api/auth/start")
def start(workspace: UUID, request: Request) -> RedirectResponse:
    sign_ins = _sign_ins(request)
    try:
        url, state = sign_ins.begin(workspace)
    except SignInError as exc:
        return _back_to_page(f"signin_error={exc.code}")
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(
        COOKIE, state, max_age=REQUEST_SECONDS, path="/api/auth", httponly=True, samesite="lax",
        secure=sign_ins.provider.redirect_uri.startswith("https:"),
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/api/auth/callback")
def callback(request: Request, state: str = "", code: str = "") -> RedirectResponse:
    sign_ins = _sign_ins(request)
    # The cookie ties the answer to the browser that asked, so nobody can be signed in
    # as someone else by following a link.
    remembered = request.cookies.get(COOKIE, "")
    if not state or not secrets.compare_digest(remembered.encode(), state.encode()):
        return _back_to_page("signin_error=expired")
    if not code:
        return _back_to_page("signin_error=cancelled")
    try:
        workspace_id, handoff = sign_ins.finish(state, code)
    except SignInError as exc:
        return _back_to_page(f"signin_error={exc.code}")
    return _back_to_page(f"signin={handoff}&workspace={workspace_id}")


@router.post("/api/auth/session", response_model=Session)
def session(payload: SessionRequest, request: Request) -> Session:
    try:
        return Session(**_sign_ins(request).session(payload.workspace_id, payload.code))
    except SignInError as exc:
        raise HTTPException(status_code=403, detail="Sign in again.") from exc


@router.post("/api/auth/sign-out", status_code=204)
def sign_out(payload: WorkspaceCredentials, request: Request) -> None:
    _sign_ins(request).sign_out(payload.workspace_id, payload.workspace_token)

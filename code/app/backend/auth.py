import re
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
from typing import Literal
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
import google.auth.exceptions
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
import httpx
from pydantic import BaseModel
from psycopg.types.json import Jsonb

from db import pool


ORIGIN = os.getenv("APP_ORIGIN", "http://localhost:8000").rstrip("/")
SECURE = urlsplit(ORIGIN).scheme == "https"
REDIRECT_URI = f"{ORIGIN}/callback"
MCP_RESOURCE = f"{ORIGIN}/mcp"
SESSION_COOKIE = "shop_session"
FLOW_COOKIE = "shop_oauth"
MCP_FLOW_COOKIE = "shop_mcp_oauth"
SESSION_SECONDS = 7 * 24 * 3600
MCP_SECONDS = 24 * 3600
router = APIRouter()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def pkce_challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def google_client():
    path = Path(os.getenv("GOOGLE_CLIENT_FILE", "/run/secrets/google_oauth"))
    try:
        config = json.loads(path.read_text(encoding="utf-8"))["web"]
        if REDIRECT_URI not in config["redirect_uris"]:
            raise ValueError("redirect URI")
        return config["client_id"], config["client_secret"]
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Google sign-in is unavailable for this site address.") from None


def require_origin(request):
    if request.headers.get("origin") != ORIGIN:
        raise HTTPException(403, "Open the storefront at its configured address to continue.")


def lookup_user(connection, request, kind="session"):
    if request is None:
        return None
    if kind == "mcp":
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer":
            return None
    else:
        token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return connection.execute("""
        SELECT u.id, u.display_name, u.email, u.role, u.assistant_mode
        FROM shop_credentials c JOIN users u ON u.id = c.user_id
        WHERE c.token_hash = %s AND c.kind = %s AND c.expires_at > now()
          AND (c.mcp_resource IS NULL OR c.mcp_resource = %s)
    """, (digest(token), kind, MCP_RESOURCE)).fetchone()


def issue_credential(connection, user_id, kind, seconds, mcp_resource=None):
    token = secrets.token_urlsafe(32)
    connection.execute("""
        INSERT INTO shop_credentials (token_hash, user_id, kind, expires_at, mcp_resource)
        VALUES (%s, %s, %s, now() + %s * interval '1 second', %s)
    """, (digest(token), user_id, kind, seconds, mcp_resource))
    return token


def sign_in_user(connection, claims):
    subject = claims["sub"]
    email = claims["email"].strip().lower()
    host = email.rsplit("@", 1)[-1]
    display_name = str(claims.get("name") or email.split("@")[0]).strip()[:120] or "Shopper"
    # Serialize account creation/linking across callbacks, including two
    # different Google accounts claiming an email already present in the shop.
    connection.execute("SELECT pg_advisory_xact_lock(398257815)")
    identity = connection.execute(
        "SELECT user_id FROM google_identities WHERE google_sub = %s", (subject,),
    ).fetchone()
    if identity:
        return identity["user_id"]

    existing = connection.execute(
        "SELECT id, role, is_demo FROM users WHERE lower(email) = %s", (email,),
    ).fetchone()
    if existing:
        authoritative = host == "gmail.com" or bool(claims.get("hd"))
        linked = connection.execute(
            "SELECT 1 FROM google_identities WHERE user_id = %s", (existing["id"],),
        ).fetchone()
        if existing["role"] != "owner" or existing["is_demo"] or linked or not authoritative:
            raise HTTPException(409, "This account cannot be linked automatically.")
        user_id = existing["id"]
    else:
        user_id = connection.execute(
            "INSERT INTO users (email, display_name) VALUES (%s, %s) RETURNING id",
            (email, display_name),
        ).fetchone()["id"]
        connection.execute("INSERT INTO credit_wallets (user_id) VALUES (%s)", (user_id,))
        connection.execute("""
            INSERT INTO credit_transactions (user_id, amount_credits, reference, description)
            VALUES (%s, 10000, 'opening-balance', 'Welcome credits')
        """, (user_id,))
    connection.execute(
        "INSERT INTO google_identities (google_sub, user_id) VALUES (%s, %s)",
        (subject, user_id),
    )
    return user_id


@router.get("/auth/google")
def google_start(request: Request, return_to: str = "/account"):
    review_path = "/review/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    try_on_path = r"/try-on\?sku=[1-9][0-9]{0,9}(?:&sku=[1-9][0-9]{0,9}){0,3}"
    if (return_to not in {"/account", "/bag", "/checkout", "/agent-shopping", "/try-on"}
            and not re.fullmatch(review_path, return_to) and not re.fullmatch(try_on_path, return_to)):
        return_to = "/account"
    if request.url.netloc != urlsplit(ORIGIN).netloc:
        return RedirectResponse(f"{ORIGIN}/auth/google?{urlencode({'return_to': return_to})}", status_code=303)
    return start_google_flow(return_to=return_to)


def start_google_flow(*, return_to="/account", mcp_authorization=None):
    client_id, _ = google_client()
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    cookie = FLOW_COOKIE
    if mcp_authorization is not None:
        state = f"mcp.{state}"
        cookie = MCP_FLOW_COOKIE
    with pool.connection() as connection:
        connection.execute("DELETE FROM oauth_flows WHERE expires_at <= now()")
        connection.execute("""
            INSERT INTO oauth_flows (state_hash, nonce, verifier, expires_at, return_to, mcp_authorization)
            VALUES (%s, %s, %s, now() + interval '10 minutes', %s, %s)
        """, (digest(state), nonce, verifier, return_to,
              Jsonb(mcp_authorization) if mcp_authorization is not None else None))
    params = dict(
        client_id=client_id, redirect_uri=REDIRECT_URI, response_type="code",
        scope="openid email profile", state=state, nonce=nonce,
        code_challenge=pkce_challenge(verifier), code_challenge_method="S256",
    )
    if mcp_authorization is not None:
        params["prompt"] = "select_account"
    response = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}", status_code=303)
    response.set_cookie(cookie, state, max_age=600, httponly=True, secure=SECURE, samesite="lax", path="/callback")
    response.headers["Cache-Control"] = "no-store"
    return response


def mcp_client_redirect(authorization, **params):
    uri = urlsplit(authorization["redirect_uri"])
    if authorization["state"] is not None:
        params["state"] = authorization["state"]
    query = f"{uri.query}&" if uri.query else ""
    return RedirectResponse(uri._replace(query=f"{query}{urlencode(params)}").geturl(), status_code=303)


def issue_mcp_code(connection, authorization, user_id):
    code = secrets.token_urlsafe(32)
    connection.execute("DELETE FROM mcp_oauth_codes WHERE expires_at <= now()")
    connection.execute("""
        INSERT INTO mcp_oauth_codes (code_hash, user_id, client_id, redirect_uri, challenge, resource, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s, now() + interval '2 minutes')
    """, (digest(code), user_id, authorization["client_id"], authorization["redirect_uri"],
          authorization["code_challenge"], authorization["resource"]))
    return code


@router.get("/callback", include_in_schema=False)
def google_callback(request: Request, state: str = "", code: str = ""):
    is_mcp = state.startswith("mcp.")
    cookie = MCP_FLOW_COOKIE if is_mcp else FLOW_COOKIE
    if is_mcp:
        response = HTMLResponse("Sign-in expired. Start again from your MCP client.", status_code=400)
    else:
        response = RedirectResponse(f"{ORIGIN}/account?signin=failed", status_code=303)
    response.delete_cookie(cookie, path="/callback", secure=SECURE, httponly=True, samesite="lax")
    browser_state = request.cookies.get(cookie, "")
    if not state or not browser_state or not state.isascii() or not hmac.compare_digest(state, browser_state):
        return response
    with pool.connection() as connection:
        flow = connection.execute("""
            DELETE FROM oauth_flows WHERE state_hash = %s AND expires_at > now()
            RETURNING nonce, verifier, return_to, mcp_authorization
        """, (digest(state),)).fetchone()
    if not flow:
        return response
    authorization = flow["mcp_authorization"]
    if authorization is not None:
        response = mcp_client_redirect(authorization, error="access_denied")
        response.delete_cookie(cookie, path="/callback", secure=SECURE, httponly=True, samesite="lax")
    else:
        return_to = flow["return_to"]
        separator = "&" if "?" in return_to else "?"
        response.headers["location"] = f"{ORIGIN}{return_to}{separator}signin=failed"
    if not code:
        return response

    try:
        client_id, client_secret = google_client()
        token_response = httpx.post("https://oauth2.googleapis.com/token", data=dict(
            client_id=client_id, client_secret=client_secret, code=code,
            code_verifier=flow["verifier"], grant_type="authorization_code", redirect_uri=REDIRECT_URI,
        ), timeout=10)
        token_response.raise_for_status()
        claims = id_token.verify_oauth2_token(token_response.json()["id_token"], GoogleRequest(), client_id)
        if (claims.get("nonce") != flow["nonce"] or claims.get("email_verified") is not True
                or not claims.get("email") or not claims.get("sub")):
            return response
        with pool.connection() as connection:
            user_id = sign_in_user(connection, claims)
            if authorization is not None:
                mcp_code = issue_mcp_code(connection, authorization, user_id)
            old_token = request.cookies.get(SESSION_COOKIE)
            if old_token:
                connection.execute(
                    "DELETE FROM shop_credentials WHERE token_hash = %s AND kind = 'session'",
                    (digest(old_token),),
                )
            token = issue_credential(connection, user_id, "session", SESSION_SECONDS)
    except (httpx.HTTPError, google.auth.exceptions.GoogleAuthError, ValueError, KeyError, HTTPException):
        return response

    if authorization is not None:
        response.headers["location"] = mcp_client_redirect(authorization, code=mcp_code).headers["location"]
    else:
        response.headers["location"] = f"{ORIGIN}{flow['return_to']}"
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=SECURE, samesite="lax")
    return response


@router.get("/api/me")
def get_account(request: Request):
    with pool.connection() as connection:
        account = lookup_user(connection, request)
    return JSONResponse({"user": account}, headers={"Cache-Control": "no-store"})


class AssistantPreference(BaseModel):
    mode: Literal["full", "compact", "voice"]


@router.patch("/api/me/assistant-mode")
def save_assistant_mode(request: Request, preference: AssistantPreference):
    require_origin(request)
    with pool.connection() as connection:
        account = lookup_user(connection, request)
        if not account:
            raise HTTPException(401, "Sign in to save your assistant preference.")
        connection.execute("UPDATE users SET assistant_mode = %s WHERE id = %s", (preference.mode, account["id"]))
    return preference


@router.post("/api/logout")
def logout(request: Request):
    require_origin(request)
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with pool.connection() as connection:
            connection.execute("DELETE FROM shop_credentials WHERE token_hash = %s AND kind = 'session'", (digest(token),))
    response = JSONResponse({"user": None}, headers={"Cache-Control": "no-store"})
    response.delete_cookie(SESSION_COOKIE, secure=SECURE, httponly=True, samesite="lax")
    return response


@router.post("/api/mcp-token")
@router.delete("/api/mcp-token")
def manage_mcp_token(request: Request):
    require_origin(request)
    with pool.connection() as connection:
        account = lookup_user(connection, request)
        if not account:
            raise HTTPException(401, "Sign in with Google to connect your MCP client.")
        # Serialize manual token replacement and revocation with OAuth token issuance.
        connection.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (account["id"],))
        connection.execute("""
            DELETE FROM shop_credentials WHERE user_id = %s AND kind = 'mcp'
              AND (mcp_resource IS NULL OR %s)
        """, (account["id"], request.method == "DELETE"))
        payload = {"revoked": True}
        if request.method == "POST":
            token = issue_credential(connection, account["id"], "mcp", MCP_SECONDS)
            payload = {"token": token, "expires_in": MCP_SECONDS}
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})

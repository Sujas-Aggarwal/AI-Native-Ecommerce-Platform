"""OAuth discovery, client registration and authorization for the shopping MCP."""
from html import escape
import re
import secrets
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import QueryParams
from starlette.responses import HTMLResponse, JSONResponse

from auth import (
    MCP_RESOURCE, MCP_SECONDS, ORIGIN, digest, issue_credential, lookup_user,
    mcp_client_redirect, pkce_challenge, require_origin, start_google_flow,
)
from db import pool


router = APIRouter(include_in_schema=False)
SCOPE = "shopping"
RESOURCE_METADATA = "/.well-known/oauth-protected-resource/mcp"
AUTHORIZATION_PATH = "/auth/mcp/authorize"
TOKEN_PATH = "/auth/mcp/token"
REGISTRATION_PATH = "/auth/mcp/register"
PKCE_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
PKCE_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{32}")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def oauth_error(error, description, status=400):
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=status,
    )


@router.get(RESOURCE_METADATA)
@router.get("/.well-known/oauth-protected-resource")
def protected_resource_metadata():
    return JSONResponse({
        "resource": MCP_RESOURCE,
        "authorization_servers": [ORIGIN],
        "bearer_methods_supported": ["header"],
        "scopes_supported": [SCOPE],
    }, headers={"Access-Control-Allow-Origin": "*"})


@router.get("/.well-known/oauth-authorization-server")
def authorization_server_metadata():
    return JSONResponse({
        "issuer": ORIGIN,
        "authorization_endpoint": f"{ORIGIN}{AUTHORIZATION_PATH}",
        "token_endpoint": f"{ORIGIN}{TOKEN_PATH}",
        "registration_endpoint": f"{ORIGIN}{REGISTRATION_PATH}",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "token_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": [SCOPE],
    }, headers={"Access-Control-Allow-Origin": "*"})


def authorization_required(invalid_token):
    challenge = f'Bearer resource_metadata="{ORIGIN}{RESOURCE_METADATA}", scope="{SCOPE}"'
    if invalid_token:
        challenge += ', error="invalid_token"'
    return JSONResponse(
        {"error": "invalid_token" if invalid_token else "unauthorized",
         "error_description": "Sign in to use this shopping tool."},
        status_code=401,
        headers={"WWW-Authenticate": challenge},
    )


def has_mcp_credential(request):
    with pool.connection() as connection:
        return lookup_user(connection, request, "mcp") is not None


class ClientRegistration(BaseModel):
    redirect_uris: list[str] = Field(min_length=1, max_length=10)
    token_endpoint_auth_method: str = "none"
    grant_types: list[str] = Field(default_factory=lambda: ["authorization_code"])
    response_types: list[str] = Field(default_factory=lambda: ["code"])
    scope: str = SCOPE


def valid_redirect_uri(value):
    if len(value) > 2048 or not value.isascii() or re.search(r"[\x00-\x20\x7f\\#]", value):
        return False
    try:
        uri = urlsplit(value)
        port = uri.port
        if not uri.hostname or uri.username is not None or port == 0:
            return False
        if not re.fullmatch(r"[A-Za-z0-9.:-]+", uri.hostname):
            return False
        if uri.scheme != "https" and not (uri.scheme == "http" and uri.hostname in LOOPBACK_HOSTS):
            return False
        # A preexisting response parameter could shadow the authorization result.
        return not any(key in {"code", "state", "error", "error_description"} for key, _ in parse_qsl(uri.query))
    except ValueError:
        return False


async def read_oauth_body(request, media_type):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != media_type:
        raise ValueError("Unexpected content type")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 32768:
            raise ValueError("Request is too large")
        body.extend(chunk)
    return body


async def form_params(request):
    body = await read_oauth_body(request, "application/x-www-form-urlencoded")
    params = QueryParams(body.decode("utf-8"))
    if len(params) != len(params.multi_items()):
        raise ValueError("Repeated parameter")
    return params


def save_client(client):
    client_id = secrets.token_urlsafe(24)
    with pool.connection() as connection:
        connection.execute(
            "INSERT INTO mcp_oauth_clients (id, redirect_uris) VALUES (%s, %s)",
            (client_id, client.redirect_uris),
        )
    return client_id


@router.post(REGISTRATION_PATH)
async def register(request: Request):
    try:
        body = await read_oauth_body(request, "application/json")
        client = ClientRegistration.model_validate_json(body)
    except ValueError:
        return oauth_error("invalid_client_metadata", "Expected OAuth client metadata.")
    if not all(valid_redirect_uri(uri) for uri in client.redirect_uris):
        return oauth_error("invalid_redirect_uri", "Use an HTTPS or local loopback redirect URI.")
    if (client.token_endpoint_auth_method != "none" or "authorization_code" not in client.grant_types
            or client.response_types != ["code"] or client.scope not in ("", SCOPE)):
        return oauth_error("invalid_client_metadata", "Use a public client with the authorization code grant.")
    client_id = await run_in_threadpool(save_client, client)
    return JSONResponse({
        "client_id": client_id,
        "redirect_uris": client.redirect_uris,
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code"],
        "response_types": ["code"],
        "scope": SCOPE,
    }, status_code=201)


def authorization_request(params):
    client_id = params.get("client_id", "")
    redirect_uri = params.get("redirect_uri", "")
    state = params.get("state")
    if (len(params) != len(params.multi_items()) or not CLIENT_ID.fullmatch(client_id)
            or not valid_redirect_uri(redirect_uri) or (state is not None and len(state) > 2048)):
        return oauth_error("invalid_request", "Invalid client, redirect URI or state.")
    with pool.connection() as connection:
        client = connection.execute(
            "SELECT redirect_uris FROM mcp_oauth_clients WHERE id = %s", (client_id,),
        ).fetchone()
    if not client or redirect_uri not in client["redirect_uris"]:
        return oauth_error("invalid_request", "The redirect URI is not registered for this client.")

    authorization = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "resource": params.get("resource", MCP_RESOURCE),
        "code_challenge": params.get("code_challenge", ""),
    }
    if params.get("response_type") != "code":
        return mcp_client_redirect(authorization, error="unsupported_response_type")
    if params.get("scope", SCOPE) not in ("", SCOPE):
        return mcp_client_redirect(authorization, error="invalid_scope")
    if authorization["resource"] != MCP_RESOURCE:
        return mcp_client_redirect(authorization, error="invalid_target")
    if (params.get("code_challenge_method") != "S256"
            or not PKCE_CHALLENGE.fullmatch(authorization["code_challenge"])):
        return mcp_client_redirect(authorization, error="invalid_request")
    return authorization


@router.get(AUTHORIZATION_PATH)
def authorize(request: Request):
    authorization = authorization_request(request.query_params)
    if not isinstance(authorization, dict):
        return authorization
    fields = {**authorization, "response_type": "code", "code_challenge_method": "S256", "scope": SCOPE}
    hidden_fields = "".join(
        f'<input type="hidden" name="{key}" value="{escape(value)}">'
        for key, value in fields.items() if value is not None
    )
    client_host = escape(urlsplit(authorization["redirect_uri"]).netloc)
    return HTMLResponse(f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect to Lenskart</title>
<style>
body {{ font: 1rem/1.5 system-ui, sans-serif; max-width: 34rem; margin: 10vh auto; padding: 0 1.25rem; }}
button {{ font: inherit; padding: .5rem .85rem; margin: .25rem .5rem .25rem 0; }}
</style>
<main>
<h1>Connect to Lenskart</h1>
<p>Your MCP client will return to <strong>{client_host}</strong>.</p>
<p>Allow this client to access your Lenskart shopping account, including your bag, credit balance and checkout tools.</p>
<p>Choose the Google account you already use for Lenskart to access its saved portrait, bag and credits. Your choice also signs you into Lenskart in this browser.</p>
<form method="post" action="{AUTHORIZATION_PATH}">
{hidden_fields}
<button name="decision" value="allow">Allow and continue with Google</button>
<button name="decision" value="deny">Cancel</button>
</form>
</main>
</html>""", headers={
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'",
        "Referrer-Policy": "same-origin",
    })


@router.post(AUTHORIZATION_PATH)
async def confirm_authorization(request: Request):
    require_origin(request)
    try:
        params = await form_params(request)
    except ValueError:
        return oauth_error("invalid_request", "Invalid authorization form.")
    authorization = await run_in_threadpool(authorization_request, params)
    if not isinstance(authorization, dict):
        return authorization
    if params.get("decision") != "allow":
        return mcp_client_redirect(authorization, error="access_denied")
    return await run_in_threadpool(start_google_flow, mcp_authorization=authorization)


def redeem_code(code, client_id, redirect_uri, verifier, resource):
    with pool.connection() as connection:
        grant = connection.execute("""
            DELETE FROM mcp_oauth_codes
            WHERE code_hash = %s AND client_id = %s AND redirect_uri = %s AND challenge = %s
              AND resource = %s AND expires_at > now()
            RETURNING user_id
        """, (digest(code), client_id, redirect_uri, pkce_challenge(verifier), resource)).fetchone()
        if grant:
            user_id = grant["user_id"]
            connection.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))
            return issue_credential(connection, user_id, "mcp", MCP_SECONDS, resource)
    return None


@router.post(TOKEN_PATH)
async def exchange_token(request: Request):
    try:
        params = await form_params(request)
    except ValueError:
        return oauth_error("invalid_request", "Expected a form-encoded token request.")
    if params.get("grant_type") != "authorization_code":
        return oauth_error("unsupported_grant_type", "Use the authorization code grant.")
    if request.headers.get("authorization") or "client_secret" in params:
        return oauth_error("invalid_client", "Use public client authentication.")
    resource = params.get("resource", MCP_RESOURCE)
    if resource != MCP_RESOURCE:
        return oauth_error("invalid_target", "Use the advertised MCP resource.")
    code = params.get("code", "")
    client_id = params.get("client_id", "")
    redirect_uri = params.get("redirect_uri", "")
    verifier = params.get("code_verifier", "")
    if (not code or not CLIENT_ID.fullmatch(client_id) or not valid_redirect_uri(redirect_uri)
            or not PKCE_VERIFIER.fullmatch(verifier)):
        return oauth_error("invalid_request", "A code, client ID, redirect URI and PKCE verifier are required.")

    token = await run_in_threadpool(redeem_code, code, client_id, redirect_uri, verifier, resource)
    if not token:
        return oauth_error("invalid_grant", "The authorization code is invalid or expired.")
    return JSONResponse(
        {"access_token": token, "token_type": "Bearer", "expires_in": MCP_SECONDS, "scope": SCOPE},
        headers={"Pragma": "no-cache"},
    )

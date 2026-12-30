"""Opaque browser sessions and scoped automation access; no JWT secrets."""

import hashlib
import os
import secrets
from typing import Annotated

import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from database import DatabaseConfigurationError, get_db_connection
from installation import secure_cookie

router = APIRouter(prefix="/auth", tags=["Authentication"])
hasher = PasswordHasher()
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))
COOKIE = "email_session"
SESSION_SECONDS = 28800


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def unavailable() -> HTTPException:
    return HTTPException(503, "Authentication is temporarily unavailable.")


def unauthorized() -> HTTPException:
    return HTTPException(401, "Authentication required.")


def check_origin(request: Request) -> None:
    origin = os.getenv("APP_ORIGIN", "")
    if not origin:
        raise unavailable()
    if request.headers.get("origin") != origin:
        raise HTTPException(403, "Request origin is not allowed.")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login_name: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=1024)


class UserResponse(BaseModel):
    id: int
    company_id: int
    name: str
    role: str


class LoginResponse(BaseModel):
    user: UserResponse
    csrf_token: str


def get_session(request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 256:
        raise unauthorized()
    try:
        with get_db_connection() as connection:
            row = connection.execute(
                """SELECT u.id, u.company_id, u.name, u.role, s.csrf_hash
                FROM auth_sessions s JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s AND s.revoked_at IS NULL
                AND s.expires_at > CURRENT_TIMESTAMP""", (digest(token),)
            ).fetchone()
    except (psycopg.Error, DatabaseConfigurationError):
        raise unavailable() from None
    if row is None:
        raise unauthorized()
    if os.getenv('LOCAL_COMPANY_ID') and str(row['company_id'])!=os.getenv('LOCAL_COMPANY_ID'):
        raise unauthorized()
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        check_origin(request)
        if not secrets.compare_digest(digest(request.headers.get("x-csrf-token", "")), row["csrf_hash"]):
            raise HTTPException(403, "CSRF validation failed.")
    return row


def resolve_authenticated_company(request: Request) -> int:
    authorization = request.headers.get("authorization")
    if authorization is None:
        return get_session(request)["company_id"]
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 256:
        raise unauthorized()
    route = request.scope.get("route")
    path = getattr(route, "path", "")
    required = {
        ("POST", "/emails/ingest"): "emails:ingest",
        ("POST", "/emails/{email_id}/interpretation"): "interpretations:write",
        ("POST", "/workflow/emails/{email_id}/classify"): "interpretations:write",
    }.get((request.method, path))
    if required is None:
        raise HTTPException(403, "Automation access is not allowed for this operation.")
    try:
        with get_db_connection() as connection:
            row = connection.execute(
                """SELECT company_id, scopes FROM automation_credentials
                WHERE token_hash = %s AND revoked_at IS NULL
                AND expires_at > CURRENT_TIMESTAMP""", (digest(token),)
            ).fetchone()
    except (psycopg.Error, DatabaseConfigurationError):
        raise unavailable() from None
    if row is None:
        raise unauthorized()
    if required not in row["scopes"]:
        raise HTTPException(403, "Automation scope is insufficient.")
    return row["company_id"]


def throttle_login(request: Request, login_name: str) -> None:
    # Never trust an arbitrary X-Forwarded-For header. Configure trusted proxies
    # on the deployment server. Limits are intentionally shared across workers.
    ip = request.client.host if request.client else "unknown"
    try:
        with get_db_connection() as connection:
            for bucket, limit in (("ip:" + digest(ip), 50), ("login:" + digest(login_name), 10)):
                count = connection.execute(
                    """INSERT INTO auth_login_limits VALUES (%s, CURRENT_TIMESTAMP, 1)
                    ON CONFLICT (bucket) DO UPDATE SET
                    attempts = CASE WHEN auth_login_limits.window_start < CURRENT_TIMESTAMP - INTERVAL '15 minutes'
                        THEN 1 ELSE auth_login_limits.attempts + 1 END,
                    window_start = CASE WHEN auth_login_limits.window_start < CURRENT_TIMESTAMP - INTERVAL '15 minutes'
                        THEN CURRENT_TIMESTAMP ELSE auth_login_limits.window_start END
                    RETURNING attempts""", (bucket,)
                ).fetchone()["attempts"]
                if count > limit:
                    # Commit the counter even when rejecting the request.
                    connection.commit()
                    raise HTTPException(429, "Too many login attempts. Try again later.", headers={"Retry-After": "900"})
    except (psycopg.Error, DatabaseConfigurationError):
        raise unavailable() from None


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, response: Response):
    check_origin(request)
    name = payload.login_name.strip().lower()
    throttle_login(request, name)
    try:
        with get_db_connection() as connection:
            row = connection.execute(
                """SELECT u.id, u.company_id, u.name, u.role, c.password_hash
                FROM user_credentials c JOIN users u ON u.id = c.user_id
                WHERE c.login_name = %s FOR SHARE OF c""", (name,)
            ).fetchone()
            try:
                valid = hasher.verify(row["password_hash"] if row else DUMMY_HASH, payload.password.get_secret_value())
            except (VerificationError, InvalidHashError):
                valid = False
            if row is None or not valid or (os.getenv('LOCAL_COMPANY_ID') and str(row['company_id'])!=os.getenv('LOCAL_COMPANY_ID')):
                raise HTTPException(401, "Invalid login credentials.")
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            connection.execute(
                """INSERT INTO auth_sessions(token_hash, user_id, csrf_hash, expires_at)
                VALUES (%s, %s, %s, CURRENT_TIMESTAMP + INTERVAL '8 hours')""",
                (digest(token), row["id"], digest(csrf)),
            )
            old_token = request.cookies.get(COOKIE)
            if old_token:
                connection.execute("UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP WHERE token_hash = %s", (digest(old_token),))
    except (psycopg.Error, DatabaseConfigurationError):
        raise unavailable() from None
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=secure_cookie(), samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return LoginResponse(user=UserResponse(**row), csrf_token=csrf)


@router.get("/me", response_model=UserResponse)
def me(response: Response, user: Annotated[dict, Depends(get_session)]):
    response.headers["Cache-Control"] = "no-store"
    return UserResponse(**user)


@router.post("/logout", status_code=204)
def logout(request: Request, user: Annotated[dict, Depends(get_session)]):
    try:
        with get_db_connection() as connection:
            connection.execute("UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP WHERE token_hash = %s AND user_id = %s",
                               (digest(request.cookies[COOKIE]), user["id"]))
    except (psycopg.Error, DatabaseConfigurationError):
        raise unavailable() from None
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE, httponly=True, secure=secure_cookie(), samesite="strict")
    return response

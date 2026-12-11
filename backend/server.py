from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import os
import io
import base64
import uuid
import hmac
import httpx
import asyncio
import calendar
import logging
import json
import re
import secrets
import hashlib
import tempfile
from contextlib import asynccontextmanager
from urllib.parse import quote, urlsplit
from datetime import datetime, timezone, date, timedelta
from typing import List, Optional

from fastapi import FastAPI, APIRouter, Depends, HTTPException, Request, Response, Query, UploadFile, File, Header
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import StreamingResponse, RedirectResponse
from pydantic import BaseModel, Field, EmailStr
from bson import ObjectId

from auth import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    get_jwt_secret,
    get_current_user_from_db,
)
from seed_data import HAPO_ENTITIES, STANDARD_COA
from ai_service import generate_text
from storage import init_storage, put_object, get_object, APP_NAME
from email_util import (
    OTP_EXPIRY_MINUTES,
    send_email, render_email, render_invitation_email, render_otp_email,
    render_password_reset_otp_email,
    render_statement_email,
)
from database import db
from scheduler import BackgroundScheduler, JOB_SCHEDULES, latest_due_slot

# ---------------------------------------------------------------------------
# DB setup
# ---------------------------------------------------------------------------
api = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("hapo")

ROLE_RANK = {"viewer": 1, "bookkeeper": 2, "accountant": 3, "admin": 4, "owner": 5}
WEBHOOK_CRON_SECRET = os.environ.get("WEBHOOK_CRON_SECRET", "")
HAPO_SCHEDULER_ENABLED = os.environ.get("HAPO_SCHEDULER_ENABLED", "").strip().lower() == "true"
PAYSTACK_SECRET_KEY = os.environ.get("PAYSTACK_SECRET_KEY", "")
BACKEND_PUBLIC_URL = (os.environ.get("BACKEND_PUBLIC_URL", "") or "").rstrip("/")
INVITATION_EXPIRY_DAYS = 7
LOGIN_FAILURE_LIMIT = 5
LOGIN_OTP_RESEND_COOLDOWN_SECONDS = 60
_storage_ready = False


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class LoginInput(BaseModel):
    email: EmailStr
    password: str


class UnlockAccountInput(BaseModel):
    user_id: str


class TwoFAVerifyInput(BaseModel):
    email: EmailStr
    code: str


class LoginOTPResendInput(BaseModel):
    email: EmailStr


class PasswordResetRequestInput(BaseModel):
    email: EmailStr


class PasswordResetInput(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6)
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)


class TwoFAToggleInput(BaseModel):
    enabled: bool


class InvitationTokenInput(BaseModel):
    token: str = Field(min_length=32, max_length=256)


class AcceptInvitationInput(InvitationTokenInput):
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)


class AccountInput(BaseModel):
    code: str
    name: str
    account_type: str  # asset/liability/equity/revenue/expense
    account_subtype: Optional[str] = None
    is_group_account: bool = False
    tax_rate_id: Optional[str] = None
    is_active: bool = True


class JournalLineInput(BaseModel):
    account_id: str
    debit: float = 0.0
    credit: float = 0.0
    description: Optional[str] = ""
    contact_id: Optional[str] = None
    tracking_category_id: Optional[str] = None


class JournalEntryInput(BaseModel):
    date: str
    reference: Optional[str] = ""
    narration: Optional[str] = ""
    status: str = "posted"  # draft/posted
    lines: List[JournalLineInput]


# ---------------------------------------------------------------------------
# Auth dependency + helpers
# ---------------------------------------------------------------------------
async def current_user(request: Request) -> dict:
    return await get_current_user_from_db(request, db)


async def user_role_for_entity(user_id: str, entity_id: str) -> Optional[str]:
    role = await db.user_entity_roles.find_one({"user_id": user_id, "entity_id": entity_id})
    return role["role"] if role else None


async def require_entity_access(user: dict, entity_id: str, min_role: str = "viewer") -> str:
    if user.get("is_super_admin") is True:
        return "owner"
    role = await user_role_for_entity(user["id"], entity_id)
    if not role:
        raise HTTPException(status_code=403, detail="No access to this entity")
    if ROLE_RANK.get(role, 0) < ROLE_RANK.get(min_role, 0):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return role


def _is_https_origin(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError:
        return False
    hostname = (parsed.hostname or "").lower()
    return bool(
        parsed.scheme.lower() == "https"
        and hostname
        and hostname not in ("localhost", "127.0.0.1", "::1", "example.com")
        and not hostname.endswith(
            (".example.com", ".example.org", ".example.net", ".invalid", ".test")
        )
        and parsed.username is None
        and parsed.password is None
        and parsed.path in ("", "/")
        and not parsed.query
        and not parsed.fragment
    )


def validate_cloud_run_config() -> None:
    if not os.environ.get("K_SERVICE"):
        return

    required = (
        "ADMIN_EMAIL",
        "RESEND_API_KEY",
        "EMAIL_FROM_EMAIL",
        "FRONTEND_URL",
        "BACKEND_PUBLIC_URL",
    )
    missing = [name for name in required if not os.environ.get(name, "").strip()]
    if missing:
        raise RuntimeError(
            "Missing required Cloud Run configuration: " + ", ".join(missing)
        )

    placeholder_secrets = [
        name
        for name in ("RESEND_API_KEY", "SUPABASE_SERVICE_ROLE_KEY")
        if os.environ.get(name, "").strip().lower().startswith(
            ("replace-with-", "change-me", "changeme", "your-")
        )
    ]
    if placeholder_secrets:
        raise RuntimeError(
            "Replace placeholder Cloud Run secrets: "
            + ", ".join(placeholder_secrets)
        )

    placeholder_domains = (
        "example.com",
        "example.org",
        "example.net",
        "invalid",
        "test",
        "localhost",
    )
    placeholder_emails = []
    for name in ("ADMIN_EMAIL", "EMAIL_FROM_EMAIL"):
        local_part, separator, domain = os.environ[name].strip().lower().rpartition("@")
        if (
            not separator
            or not local_part
            or not domain
            or domain in placeholder_domains
            or domain.endswith(
                tuple(f".{placeholder_domain}" for placeholder_domain in placeholder_domains)
            )
        ):
            placeholder_emails.append(name)
    if placeholder_emails:
        raise RuntimeError(
            "Replace example email addresses in Cloud Run configuration: "
            + ", ".join(placeholder_emails)
        )

    frontend_url = os.environ["FRONTEND_URL"].strip()
    if not _is_https_origin(frontend_url):
        raise RuntimeError("FRONTEND_URL must be an HTTPS origin without a path.")

    backend_public_url = os.environ["BACKEND_PUBLIC_URL"].strip()
    if not _is_https_origin(backend_public_url):
        raise RuntimeError("BACKEND_PUBLIC_URL must be an HTTPS origin without a path.")

    invalid_origins = [
        origin.strip()
        for origin in os.environ.get("CORS_ORIGINS", "").split(",")
        if origin.strip() and not _is_https_origin(origin.strip())
    ]
    if invalid_origins:
        raise RuntimeError(
            "CORS_ORIGINS must contain only HTTPS origins without paths."
        )

    webhook_secret = os.environ.get("WEBHOOK_CRON_SECRET", "").strip().lower()
    if webhook_secret.startswith(
        ("replace-with-", "change-me", "changeme", "your-")
    ):
        raise RuntimeError(
            "Replace the WEBHOOK_CRON_SECRET placeholder or leave it unset."
        )


def _configured_cors_origins() -> set[str]:
    origins = set()
    if not os.environ.get("K_SERVICE"):
        origins.update({"http://localhost:3000", "http://127.0.0.1:3000"})

    frontend_url = (os.environ.get("FRONTEND_URL", "") or "").rstrip("/")
    if frontend_url:
        origins.add(frontend_url)
    origins.update(
        origin.strip().rstrip("/")
        for origin in os.environ.get("CORS_ORIGINS", "").split(",")
        if origin.strip()
    )
    return origins


def _public_api_url(path: str) -> str:
    if not BACKEND_PUBLIC_URL:
        raise HTTPException(
            status_code=503,
            detail="BACKEND_PUBLIC_URL is not configured for public document links.",
        )
    return f"{BACKEND_PUBLIC_URL}{path}"


@api.get("/health/live", include_in_schema=False)
async def health_live():
    return {"status": "alive"}


@api.get("/health/ready", include_in_schema=False)
async def health_ready():
    database_ready = False
    try:
        await db.check_connection()
        database_ready = True
    except Exception as exc:
        logger.error(
            "Readiness database check failed (%s)",
            type(exc).__name__,
        )

    checks = {"database": database_ready, "storage": _storage_ready}
    if not all(checks.values()):
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready", "checks": checks},
        )
    return {"status": "ready", "checks": checks}


def set_auth_cookies(response: Response, access: str, refresh: str):
    response.set_cookie("access_token", access, httponly=True, secure=True, samesite="none", max_age=43200, path="/")
    response.set_cookie("refresh_token", refresh, httponly=True, secure=True, samesite="none", max_age=604800, path="/")


def money(v) -> float:
    return round(float(v or 0), 2)


def _line_amounts(quantity, unit_price, rate_percent):
    net = money(quantity * unit_price)
    return net, money(net * rate_percent / 100)


def _document_total(lines, tax_rates):
    subtotal = 0.0
    tax_total = 0.0
    for line in lines:
        rate = tax_rates.get(line.get("tax_rate_id"), 0)
        net, tax = _line_amounts(
            line.get("quantity", 1) or 0,
            line.get("unit_price", 0) or 0,
            rate or 0,
        )
        subtotal += net
        tax_total += tax
    return money(money(subtotal) + money(tax_total))


# ---------------------------------------------------------------------------
# Auth endpoints
# ---------------------------------------------------------------------------
@api.post("/auth/register")
async def register():
    raise HTTPException(
        status_code=403,
        detail="Public registration is disabled. Ask a Super Admin for an invitation.",
    )


def _invitation_link(token: str, request_origin: Optional[str] = None) -> str:
    if PUBLIC_BASE:
        parts = urlsplit(PUBLIC_BASE)
        if parts.scheme != "https" or not parts.netloc or parts.query or parts.fragment:
            raise HTTPException(
                status_code=503,
                detail="Invitations require FRONTEND_URL to be configured as the public HTTPS app URL.",
            )
        base = PUBLIC_BASE
    else:
        parts = urlsplit(request_origin or "")
        try:
            local_port = parts.port
        except ValueError:
            local_port = None
        is_local_origin = (
            parts.scheme == "http"
            and parts.hostname in {"localhost", "127.0.0.1", "::1"}
            and local_port is not None
            and parts.username is None
            and parts.password is None
            and parts.path in ("", "/")
            and not parts.query
            and not parts.fragment
        )
        if not is_local_origin:
            raise HTTPException(
                status_code=503,
                detail="Set FRONTEND_URL to the public HTTPS app URL, or send the invite from the local app.",
            )
        base = f"{parts.scheme}://{parts.netloc}"
    return f"{base.rstrip('/')}/#invite={quote(token, safe='')}"


async def _pending_invitation(token: str):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    invitation = await db.users.find_one({
        "invitation_token_hash": token_hash,
        "invitation_status": "pending",
    })
    if not invitation:
        raise HTTPException(status_code=400, detail="This invitation is invalid or has already been used.")

    try:
        expires_at = datetime.fromisoformat(invitation["invitation_expires_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="This invitation is invalid or has expired.") from exc
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) >= expires_at:
        await db.users.update_one(
            {"_id": invitation["_id"], "invitation_status": "pending"},
            {
                "$set": {"invitation_status": "expired"},
                "$unset": {"invitation_token_hash": "", "invitation_expires_at": ""},
            },
        )
        raise HTTPException(status_code=410, detail="This invitation has expired. Ask a Super Admin to send another.")
    return invitation


@api.post("/auth/invites/validate")
async def validate_invitation(body: InvitationTokenInput):
    invitation = await _pending_invitation(body.token)
    return {"email": invitation["email"], "full_name": invitation.get("full_name", "")}


def _validate_password_policy(password: str):
    if not (
        re.search(r"[A-Z]", password)
        and re.search(r"[0-9]", password)
        and re.search(r"[^A-Za-z0-9\s]", password)
    ):
        raise HTTPException(
            status_code=400,
            detail="Password must include at least one uppercase letter, one number, and one special character.",
        )


@api.post("/auth/invites/accept")
async def accept_invitation(body: AcceptInvitationInput):
    if body.password != body.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")
    _validate_password_policy(body.password)

    invitation = await _pending_invitation(body.token)
    token_hash = hashlib.sha256(body.token.encode()).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    result = await db.users.update_one(
        {
            "_id": invitation["_id"],
            "invitation_token_hash": token_hash,
            "invitation_status": "pending",
        },
        {
            "$set": {
                "password_hash": hash_password(body.password),
                "invitation_status": "accepted",
                "invitation_accepted_at": now,
                "twofa_enabled": True,
            },
            "$unset": {
                "invitation_token_hash": "",
                "invitation_expires_at": "",
            },
        },
    )
    if not result.matched_count:
        raise HTTPException(status_code=400, detail="This invitation is invalid or has already been used.")

    await _issue_login_otp(invitation["email"])
    return {"twofa_required": True, "email": invitation["email"]}


async def _issue_login_otp(email: str, resend_count: int = 0):
    code = f"{secrets.randbelow(1000000):06d}"
    code_hash = hashlib.sha256(code.encode()).hexdigest()
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(minutes=OTP_EXPIRY_MINUTES)).isoformat()
    await db.otp_codes.delete_many({"email": email})
    await db.otp_codes.insert_one({"email": email, "code_hash": code_hash, "expires_at": expires,
                                   "attempts": 0, "purpose": "login", "resend_count": resend_count,
                                   "created_at": now.isoformat()})
    html = render_otp_email(code, minutes=OTP_EXPIRY_MINUTES)
    await send_email(to=email, subject="Your Hapo Group login code", html=html, cc=False)


async def _issue_password_reset_otp(email: str) -> bool:
    previous = await db.otp_codes.find_one({"email": email})
    if previous and previous.get("purpose") == "password_reset":
        try:
            created_at = datetime.fromisoformat(previous["created_at"])
            if datetime.now(timezone.utc) - created_at < timedelta(seconds=60):
                return False
        except (KeyError, TypeError, ValueError):
            pass

    code = f"{secrets.randbelow(1000000):06d}"
    now = datetime.now(timezone.utc)
    await db.otp_codes.delete_many({"email": email})
    await db.otp_codes.insert_one({
        "email": email,
        "code_hash": hashlib.sha256(code.encode()).hexdigest(),
        "expires_at": (now + timedelta(minutes=OTP_EXPIRY_MINUTES)).isoformat(),
        "attempts": 0,
        "purpose": "password_reset",
        "created_at": now.isoformat(),
    })
    await send_email(
        to=email,
        subject="Reset your Hapo Books password",
        html=render_password_reset_otp_email(code, minutes=OTP_EXPIRY_MINUTES),
        cc=False,
    )
    return True


@api.post("/auth/login")
async def login(body: LoginInput, response: Response):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if not user or not user.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    failed_attempts = int(user.get("failed_login_attempts", 0))
    legacy_lock = bool(user.get("locked_until")) and failed_attempts >= LOGIN_FAILURE_LIMIT
    if user.get("account_locked") is True or legacy_lock:
        if legacy_lock and user.get("account_locked") is not True:
            await db.users.update_one(
                {"_id": user["_id"]},
                {
                    "$set": {
                        "account_locked": True,
                        "account_locked_at": user.get("locked_until"),
                    },
                    "$unset": {"locked_until": ""},
                },
            )
        raise HTTPException(
            status_code=423,
            detail=(
                f"Account locked after {LOGIN_FAILURE_LIMIT} failed attempts. "
                "Ask a Super Admin to unlock it before signing in again."
            ),
        )

    if not verify_password(body.password, user["password_hash"]):
        await db.users.update_one(
            {"_id": user["_id"]},
            {"$inc": {"failed_login_attempts": 1}},
        )
        updated_user = await db.users.find_one({"_id": user["_id"]})
        if not updated_user:
            raise HTTPException(status_code=401, detail="Invalid email or password")

        failures = int(updated_user.get("failed_login_attempts", 0))
        if updated_user.get("account_locked") is True or failures >= LOGIN_FAILURE_LIMIT:
            if updated_user.get("account_locked") is not True:
                await db.users.update_one(
                    {"_id": user["_id"]},
                    {
                        "$set": {
                            "account_locked": True,
                            "account_locked_at": datetime.now(timezone.utc).isoformat(),
                        },
                    },
                )
            raise HTTPException(
                status_code=423,
                detail=(
                    f"Account locked after {LOGIN_FAILURE_LIMIT} failed attempts. "
                    "Ask a Super Admin to unlock it before signing in again."
                ),
            )
        remaining = LOGIN_FAILURE_LIMIT - failures
        if remaining <= 3:
            raise HTTPException(
                status_code=401,
                detail=(
                    f"Invalid email or password. Warning: {remaining} attempts remaining "
                    "before your account is locked. A Super Admin must unlock it "
                    "before you can sign in again."
                ),
            )
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
        )

    await db.users.update_one(
        {"_id": user["_id"]},
        {"$set": {"failed_login_attempts": 0}, "$unset": {"locked_until": ""}},
    )
    await _issue_login_otp(email)
    return {"twofa_required": True, "email": email}


@api.post("/auth/2fa/resend")
async def resend_login_otp(body: LoginOTPResendInput):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    rec = await db.otp_codes.find_one({"email": email})
    if not user or not user.get("password_hash") or not rec or rec.get("purpose", "login") != "login":
        raise HTTPException(status_code=400, detail="No active sign-in request. Please sign in again.")

    resend_count = max(0, int(rec.get("resend_count", 0)))
    if resend_count:
        try:
            created_at = datetime.fromisoformat(rec["created_at"])
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            elapsed = (datetime.now(timezone.utc) - created_at).total_seconds()
            remaining = LOGIN_OTP_RESEND_COOLDOWN_SECONDS - elapsed
            if remaining > 0:
                wait_seconds = max(1, int(remaining + 0.999))
                raise HTTPException(
                    status_code=429,
                    detail=f"Please wait {wait_seconds} seconds before requesting another code.",
                )
        except (KeyError, TypeError, ValueError):
            pass

    await _issue_login_otp(email, resend_count=resend_count + 1)
    return {
        "ok": True,
        "message": f"A new sign-in code was sent. It expires in {OTP_EXPIRY_MINUTES} minutes.",
    }


@api.post("/auth/2fa/verify")
async def verify_2fa(body: TwoFAVerifyInput, response: Response):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if not user or not user.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid email or verification code.")
    rec = await db.otp_codes.find_one({"email": email})
    if not rec:
        raise HTTPException(status_code=400, detail="No code was requested. Please sign in again.")
    if rec.get("purpose", "login") != "login":
        raise HTTPException(status_code=400, detail="No sign-in code was requested. Please sign in again.")
    if datetime.now(timezone.utc) > datetime.fromisoformat(rec["expires_at"]):
        await db.otp_codes.update_one({"email": email}, {"$unset": {"code_hash": ""}})
        raise HTTPException(status_code=400, detail="That code has expired. Request a new code or sign in again.")
    if rec.get("attempts", 0) >= 5:
        await db.otp_codes.update_one({"email": email}, {"$unset": {"code_hash": ""}})
        raise HTTPException(status_code=429, detail="Too many incorrect attempts. Request a new code or sign in again.")
    if hashlib.sha256(body.code.strip().encode()).hexdigest() != rec["code_hash"]:
        await db.otp_codes.update_one({"email": email}, {"$inc": {"attempts": 1}})
        raise HTTPException(status_code=401, detail="Incorrect code. Please try again.")
    await db.otp_codes.delete_many({"email": email})
    uid = str(user["_id"])
    access, refresh = create_access_token(
        uid, email, token_version=user.get("token_version", 0)
    ), create_refresh_token(uid)
    set_auth_cookies(response, access, refresh)
    return {
        "id": uid, "email": email, "full_name": user.get("full_name"),
        "is_super_admin": user.get("is_super_admin") is True,
        "twofa_enabled": True, "access_token": access,
    }


@api.post("/auth/password/forgot")
async def request_password_reset(body: PasswordResetRequestInput):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if user and user.get("password_hash"):
        await _issue_password_reset_otp(email)
    return {
        "message": "If an account exists for that email, a verification code has been sent."
    }


@api.post("/auth/password/reset")
async def reset_password(body: PasswordResetInput, response: Response):
    email = body.email.lower().strip()
    if body.password != body.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")
    _validate_password_policy(body.password)
    if not re.fullmatch(r"[0-9]{6}", body.code):
        raise HTTPException(status_code=400, detail="Enter the 6-digit code from your email.")

    user = await db.users.find_one({"email": email})
    rec = await db.otp_codes.find_one({"email": email})
    if not user or not user.get("password_hash") or not rec or rec.get("purpose") != "password_reset":
        raise HTTPException(status_code=400, detail="The reset code is invalid or expired. Request a new code.")
    if datetime.now(timezone.utc) > datetime.fromisoformat(rec["expires_at"]):
        await db.otp_codes.delete_many({"email": email})
        raise HTTPException(status_code=400, detail="The reset code has expired. Request a new code.")
    if rec.get("attempts", 0) >= 5:
        await db.otp_codes.delete_many({"email": email})
        raise HTTPException(status_code=429, detail="Too many incorrect attempts. Request a new code.")
    submitted_hash = hashlib.sha256(body.code.encode()).hexdigest()
    if not hmac.compare_digest(submitted_hash, rec["code_hash"]):
        await db.otp_codes.update_one({"email": email}, {"$inc": {"attempts": 1}})
        raise HTTPException(status_code=401, detail="The reset code is incorrect.")

    consumed = await db.otp_codes.delete_one({
        "email": email,
        "purpose": "password_reset",
        "code_hash": rec["code_hash"],
    })
    if not consumed.deleted_count:
        raise HTTPException(status_code=400, detail="The reset code is invalid or has already been used.")

    uid = str(user["_id"])
    now = datetime.now(timezone.utc).isoformat()
    await db.users.update_one(
        {"_id": user["_id"]},
        {
            "$set": {"password_hash": hash_password(body.password), "password_changed_at": now},
            "$inc": {"token_version": 1},
        },
    )
    await db.otp_codes.delete_many({"email": email})
    await db.audit_log.insert_one({
        "id": str(uuid.uuid4()),
        "entity_id": None,
        "user_id": uid,
        "user_name": user.get("full_name") or email,
        "action": "password_reset",
        "table_name": "users",
        "record_id": uid,
        "label": email,
        "detail": "Password reset using email verification code.",
        "timestamp": now,
    })
    response.delete_cookie("access_token", path="/", secure=True, httponly=True, samesite="none")
    response.delete_cookie("refresh_token", path="/", secure=True, httponly=True, samesite="none")
    return {"ok": True, "message": "Password updated. Sign in with your new password."}


@api.post("/auth/2fa/toggle")
async def toggle_2fa(body: TwoFAToggleInput, user: dict = Depends(current_user)):
    if not body.enabled:
        raise HTTPException(status_code=400, detail="Email OTP verification is mandatory and cannot be disabled.")
    await db.users.update_one({"_id": ObjectId(user["id"])}, {"$set": {"twofa_enabled": True}})
    return {"twofa_enabled": True, "mandatory": True}


@api.post("/auth/logout")
async def logout(response: Response, user: dict = Depends(current_user)):
    await db.users.update_one(
        {"_id": ObjectId(user["id"])},
        {"$inc": {"token_version": 1}},
    )
    response.delete_cookie(
        "access_token",
        path="/",
        secure=True,
        httponly=True,
        samesite="none",
    )
    response.delete_cookie(
        "refresh_token",
        path="/",
        secure=True,
        httponly=True,
        samesite="none",
    )
    return {"ok": True}


@api.get("/auth/me")
async def me(user: dict = Depends(current_user)):
    user["twofa_enabled"] = True
    return user


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------
@api.get("/entities")
async def list_entities(user: dict = Depends(current_user)):
    if user.get("is_super_admin") is True:
        entities = await db.entities.find({}, {"_id": 0}).to_list(100)
        role_map = {e["id"]: "owner" for e in entities}
    else:
        roles = await db.user_entity_roles.find({"user_id": user["id"]}).to_list(100)
        role_map = {r["entity_id"]: r["role"] for r in roles}
        entities = await db.entities.find({"id": {"$in": list(role_map.keys())}}, {"_id": 0}).to_list(100)
    for e in entities:
        e["role"] = role_map.get(e["id"])
        e["has_logo"] = bool(e.get("logo_path"))
        e["logo_version"] = e.get("logo_updated_at", "")
        e["brand_color"] = e.get("brand_color") or "#002FA7"
    order = {name: i for i, name in enumerate([x["name"] for x in HAPO_ENTITIES])}
    entities.sort(key=lambda e: order.get(e["name"], 99))
    return entities


# ---------------------------------------------------------------------------
# Company logos
# ---------------------------------------------------------------------------
_MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
         "webp": "image/webp", "svg": "image/svg+xml"}


async def _user_from_token_or_cookie(request: Request, auth: Optional[str]):
    """Resolve the current user from cookie/Bearer, or from an ?auth= query token (for <img> tags)."""
    try:
        return await get_current_user_from_db(request, db)
    except HTTPException:
        if not auth:
            raise
        import jwt as _jwt
        from auth import get_jwt_secret
        try:
            payload = _jwt.decode(auth, get_jwt_secret(), algorithms=["HS256"])
            u = await db.users.find_one({"_id": ObjectId(payload["sub"])})
            if not u:
                raise HTTPException(status_code=401, detail="User not found")
            return {"id": str(u["_id"]), "email": u["email"], "full_name": u.get("full_name")}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=401, detail="Invalid token")


@api.post("/entities/{entity_id}/logo")
async def upload_entity_logo(entity_id: str, file: UploadFile = File(...), user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    entity = await db.entities.find_one({"id": entity_id})
    if not entity:
        raise HTTPException(status_code=404, detail="Entity not found")
    ext = (file.filename.rsplit(".", 1)[-1] if "." in (file.filename or "") else "png").lower()
    if ext not in _MIME:
        raise HTTPException(status_code=400, detail="Logo must be PNG, JPG, GIF, WEBP or SVG")
    data = await file.read()
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Logo must be under 2 MB")
    content_type = file.content_type or _MIME[ext]
    path = f"{APP_NAME}/logos/{entity_id}/{uuid.uuid4()}.{ext}"
    result = put_object(path, data, content_type)
    await db.entities.update_one({"id": entity_id}, {"$set": {
        "logo_path": result["path"], "logo_content_type": content_type,
        "logo_updated_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True, "has_logo": True}


@api.delete("/entities/{entity_id}/logo")
async def delete_entity_logo(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    await db.entities.update_one({"id": entity_id}, {"$unset": {"logo_path": "", "logo_content_type": "", "logo_updated_at": ""}})
    return {"ok": True, "has_logo": False}


@api.get("/entities/{entity_id}/logo")
async def get_entity_logo(entity_id: str, request: Request, auth: Optional[str] = Query(None), v: Optional[str] = Query(None)):
    user = await _user_from_token_or_cookie(request, auth)
    role = await user_role_for_entity(user["id"], entity_id)
    if not role:
        # group-entity users get read access to subsidiaries
        entity = await db.entities.find_one({"id": entity_id})
        group_role = None
        holding = await db.entities.find_one({"entity_type": "holding"})
        if holding:
            group_role = await user_role_for_entity(user["id"], holding["id"])
        if not group_role:
            raise HTTPException(status_code=403, detail="No access")
    entity = await db.entities.find_one({"id": entity_id})
    if not entity or not entity.get("logo_path"):
        raise HTTPException(status_code=404, detail="No logo")
    data, ct = get_object(entity["logo_path"])
    return Response(content=data, media_type=entity.get("logo_content_type", ct))


class BrandColorInput(BaseModel):
    brand_color: str


@api.put("/entities/{entity_id}/brand-color")
async def set_brand_color(entity_id: str, body: BrandColorInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    c = body.brand_color.strip()
    import re as _re
    if not _re.match(r"^#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$", c):
        raise HTTPException(status_code=400, detail="Brand colour must be a hex value like #002FA7")
    await db.entities.update_one({"id": entity_id}, {"$set": {"brand_color": c}})
    return {"ok": True, "brand_color": c}


class CompanyDetailsInput(BaseModel):
    legal_name: Optional[str] = None
    address: Optional[str] = ""
    tax_number: Optional[str] = ""
    company_reg_no: Optional[str] = ""
    registered_office: Optional[str] = ""
    bank_name: Optional[str] = ""
    bank_account_name: Optional[str] = ""
    bank_account_number: Optional[str] = ""
    bank_branch_code: Optional[str] = ""
    bank_account_type: Optional[str] = ""
    invoice_terms: Optional[str] = ""
    quote_terms: Optional[str] = ""


@api.put("/entities/{entity_id}/company-details")
async def set_company_details(entity_id: str, body: CompanyDetailsInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    update = {k: (v or "") for k, v in body.model_dump().items() if v is not None}
    if not update.get("legal_name"):
        update.pop("legal_name", None)
    await db.entities.update_one({"id": entity_id}, {"$set": update})
    return await db.entities.find_one({"id": entity_id}, {"_id": 0})


@api.get("/branding")
async def branding():
    holding = await db.entities.find_one({"entity_type": "holding"})
    return {
        "name": holding["name"] if holding else "Hapo Group",
        "has_logo": bool(holding and holding.get("logo_path")),
        "logo_version": (holding or {}).get("logo_updated_at", ""),
    }


@api.get("/branding/logo")
async def branding_logo():
    """Public: serve the Hapo Group holding logo for the login/landing page."""
    holding = await db.entities.find_one({"entity_type": "holding"})
    if not holding or not holding.get("logo_path"):
        raise HTTPException(status_code=404, detail="No logo")
    data, ct = get_object(holding["logo_path"])
    return Response(content=data, media_type=holding.get("logo_content_type", ct))


# ---------------------------------------------------------------------------
# Chart of Accounts
# ---------------------------------------------------------------------------
@api.get("/entities/{entity_id}/accounts")
async def list_accounts(entity_id: str, include_inactive: bool = True, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if not include_inactive:
        q["is_active"] = True
    accounts = await db.chart_of_accounts.find(q, {"_id": 0}).to_list(1000)
    accounts.sort(key=lambda a: a["code"])
    return accounts


@api.post("/entities/{entity_id}/accounts")
async def create_account(entity_id: str, body: AccountInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    if await db.chart_of_accounts.find_one({"entity_id": entity_id, "code": body.code}):
        raise HTTPException(status_code=400, detail=f"Account code {body.code} already exists")
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, **body.model_dump()}
    await db.chart_of_accounts.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.put("/entities/{entity_id}/accounts/{account_id}")
async def update_account(entity_id: str, account_id: str, body: AccountInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    existing = await db.chart_of_accounts.find_one({"id": account_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Account not found")
    dup = await db.chart_of_accounts.find_one({"entity_id": entity_id, "code": body.code, "id": {"$ne": account_id}})
    if dup:
        raise HTTPException(status_code=400, detail=f"Account code {body.code} already exists")
    await db.chart_of_accounts.update_one({"id": account_id}, {"$set": body.model_dump()})
    updated = await db.chart_of_accounts.find_one({"id": account_id}, {"_id": 0})
    return updated


@api.delete("/entities/{entity_id}/accounts/{account_id}")
async def delete_account(entity_id: str, account_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    used = await db.journal_entries.find_one({"entity_id": entity_id, "lines.account_id": account_id})
    if used:
        # Soft delete when referenced by ledger
        await db.chart_of_accounts.update_one({"id": account_id}, {"$set": {"is_active": False}})
        return {"ok": True, "soft_deleted": True}
    res = await db.chart_of_accounts.delete_one({"id": account_id, "entity_id": entity_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"ok": True, "soft_deleted": False}


# ---------------------------------------------------------------------------
# Journal Entries
# ---------------------------------------------------------------------------
def validate_balanced(lines: List[JournalLineInput]):
    if len(lines) < 2:
        raise HTTPException(status_code=400, detail="A journal entry needs at least 2 lines")
    total_debit = sum(money(l.debit) for l in lines)
    total_credit = sum(money(l.credit) for l in lines)
    for l in lines:
        if money(l.debit) > 0 and money(l.credit) > 0:
            raise HTTPException(status_code=400, detail="A line cannot have both debit and credit")
        if money(l.debit) == 0 and money(l.credit) == 0:
            raise HTTPException(status_code=400, detail="Each line must have a debit or credit amount")
    if round(total_debit - total_credit, 2) != 0:
        raise HTTPException(
            status_code=400,
            detail=f"Debits (R{total_debit:,.2f}) must equal Credits (R{total_credit:,.2f})",
        )
    return total_debit, total_credit


async def _next_reference(entity_id: str) -> str:
    count = await db.journal_entries.count_documents({"entity_id": entity_id})
    return f"JE-{count + 1:05d}"


@api.get("/entities/{entity_id}/journal-entries")
async def list_journal_entries(
    entity_id: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    status: Optional[str] = None,
    user: dict = Depends(current_user),
):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if date_from or date_to:
        q["date"] = {}
        if date_from:
            q["date"]["$gte"] = date_from
        if date_to:
            q["date"]["$lte"] = date_to
    if status and status != "all":
        q["status"] = status
    entries = await db.journal_entries.find(q, {"_id": 0}).to_list(2000)
    entries.sort(key=lambda e: (e["date"], e.get("reference", "")), reverse=True)
    return entries


@api.get("/entities/{entity_id}/journal-entries/{entry_id}")
async def get_journal_entry(entity_id: str, entry_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entry = await db.journal_entries.find_one({"id": entry_id, "entity_id": entity_id}, {"_id": 0})
    if not entry:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    return entry


@api.post("/entities/{entity_id}/journal-entries")
async def create_journal_entry(entity_id: str, body: JournalEntryInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    total_debit, total_credit = validate_balanced(body.lines)
    # validate accounts belong to entity
    account_ids = {l.account_id for l in body.lines}
    valid = await db.chart_of_accounts.find({"entity_id": entity_id, "id": {"$in": list(account_ids)}}).to_list(1000)
    if len(valid) != len(account_ids):
        raise HTTPException(status_code=400, detail="One or more accounts are invalid for this entity")
    acc_map = {a["id"]: a for a in valid}
    lines = []
    for l in body.lines:
        a = acc_map[l.account_id]
        lines.append({
            "id": str(uuid.uuid4()),
            "account_id": l.account_id,
            "account_code": a["code"],
            "account_name": a["name"],
            "debit": money(l.debit),
            "credit": money(l.credit),
            "description": l.description or "",
            "contact_id": l.contact_id,
            "tracking_category_id": l.tracking_category_id,
        })
    doc = {
        "id": str(uuid.uuid4()),
        "entity_id": entity_id,
        "date": body.date,
        "reference": body.reference or await _next_reference(entity_id),
        "narration": body.narration or "",
        "source_type": "manual",
        "source_id": None,
        "created_by": user["id"],
        "created_by_name": user.get("full_name"),
        "status": body.status if body.status in ("draft", "posted") else "posted",
        "total_debit": money(total_debit),
        "total_credit": money(total_credit),
        "lines": lines,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**doc})
    doc.pop("_id", None)
    await _audit(entity_id, user, "create", "journal_entries", doc["id"], doc["reference"], doc.get("narration", ""))
    return doc


@api.put("/entities/{entity_id}/journal-entries/{entry_id}")
async def update_journal_entry(entity_id: str, entry_id: str, body: JournalEntryInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.journal_entries.find_one({"id": entry_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    if existing.get("status") == "void":
        raise HTTPException(status_code=400, detail="Cannot edit a voided entry")
    total_debit, total_credit = validate_balanced(body.lines)
    account_ids = {l.account_id for l in body.lines}
    valid = await db.chart_of_accounts.find({"entity_id": entity_id, "id": {"$in": list(account_ids)}}).to_list(1000)
    acc_map = {a["id"]: a for a in valid}
    if len(valid) != len(account_ids):
        raise HTTPException(status_code=400, detail="One or more accounts are invalid for this entity")
    lines = []
    for l in body.lines:
        a = acc_map[l.account_id]
        lines.append({
            "id": str(uuid.uuid4()), "account_id": l.account_id, "account_code": a["code"],
            "account_name": a["name"], "debit": money(l.debit), "credit": money(l.credit),
            "description": l.description or "", "contact_id": l.contact_id,
            "tracking_category_id": l.tracking_category_id,
        })
    await db.journal_entries.update_one({"id": entry_id}, {"$set": {
        "date": body.date, "reference": body.reference or existing.get("reference"),
        "narration": body.narration or "", "status": body.status,
        "total_debit": money(total_debit), "total_credit": money(total_credit), "lines": lines,
    }})
    await _audit(entity_id, user, "update", "journal_entries", entry_id, body.reference or existing.get("reference", ""), "Edited entry")
    return await db.journal_entries.find_one({"id": entry_id}, {"_id": 0})


@api.post("/entities/{entity_id}/journal-entries/{entry_id}/void")
async def void_journal_entry(entity_id: str, entry_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    existing = await db.journal_entries.find_one({"id": entry_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    await db.journal_entries.update_one({"id": entry_id}, {"$set": {"status": "void"}})
    await _audit(entity_id, user, "void", "journal_entries", entry_id, existing.get("reference", ""), "Voided entry")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Dashboard summary
# ---------------------------------------------------------------------------
@api.get("/entities/{entity_id}/summary")
async def entity_summary(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id}, {"_id": 0}).to_list(1000)
    acc_type = {a["id"]: a["account_type"] for a in accounts}
    entries = await db.journal_entries.find({"entity_id": entity_id, "status": "posted"}, {"_id": 0}).to_list(5000)
    totals = {"asset": 0.0, "liability": 0.0, "equity": 0.0, "revenue": 0.0, "expense": 0.0}
    for e in entries:
        for l in e["lines"]:
            t = acc_type.get(l["account_id"])
            if not t:
                continue
            # normal balances
            if t in ("asset", "expense"):
                totals[t] += l["debit"] - l["credit"]
            else:
                totals[t] += l["credit"] - l["debit"]
    net_income = totals["revenue"] - totals["expense"]
    return {
        "accounts_count": len(accounts),
        "journal_count": len(entries),
        "total_assets": money(totals["asset"]),
        "total_liabilities": money(totals["liability"]),
        "total_equity": money(totals["equity"]),
        "total_revenue": money(totals["revenue"]),
        "total_expense": money(totals["expense"]),
        "net_income": money(net_income),
    }


# ---------------------------------------------------------------------------
# Exports (PDF + Excel)
# ---------------------------------------------------------------------------
def _entity_name(entity):
    return entity["name"] if entity else "Entity"


async def _fetch_entity(entity_id):
    return await db.entities.find_one({"id": entity_id}, {"_id": 0})


@api.get("/entities/{entity_id}/export/accounts")
async def export_accounts(entity_id: str, format: str = Query("pdf"), user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id}, {"_id": 0}).to_list(1000)
    accounts.sort(key=lambda a: a["code"])
    if format == "excel":
        return _excel_response(
            f"chart_of_accounts_{entity['name']}",
            ["Code", "Name", "Type", "Subtype", "Active"],
            [[a["code"], a["name"], a["account_type"], a.get("account_subtype", ""), "Yes" if a["is_active"] else "No"] for a in accounts],
        )
    return _pdf_response(
        "Chart of Accounts", _entity_name(entity),
        ["Code", "Name", "Type", "Subtype", "Active"],
        [[a["code"], a["name"], a["account_type"].title(), a.get("account_subtype", "") or "", "Yes" if a["is_active"] else "No"] for a in accounts],
        filename=f"chart_of_accounts_{entity['name']}", entity=entity,
    )


@api.get("/entities/{entity_id}/export/journal-entries")
async def export_journal(entity_id: str, format: str = Query("pdf"), date_from: Optional[str] = None,
                         date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    q = {"entity_id": entity_id}
    if date_from or date_to:
        q["date"] = {}
        if date_from:
            q["date"]["$gte"] = date_from
        if date_to:
            q["date"]["$lte"] = date_to
    entries = await db.journal_entries.find(q, {"_id": 0}).to_list(5000)
    entries.sort(key=lambda e: (e["date"], e.get("reference", "")))
    rows = []
    for e in entries:
        rows.append([e["date"], e.get("reference", ""), e.get("narration", ""), e["status"].title(),
                     f"{e['total_debit']:,.2f}", f"{e['total_credit']:,.2f}"])
    if format == "excel":
        return _excel_response(
            f"journal_entries_{entity['name']}",
            ["Date", "Reference", "Narration", "Status", "Debit", "Credit"], rows,
        )
    return _pdf_response(
        "Journal Entries", _entity_name(entity),
        ["Date", "Reference", "Narration", "Status", "Debit (R)", "Credit (R)"], rows,
        filename=f"journal_entries_{entity['name']}", entity=entity,
    )


def _brand_color(entity):
    c = (entity or {}).get("brand_color") or "#002FA7"
    if not (isinstance(c, str) and c.startswith("#") and len(c) in (4, 7)):
        c = "#002FA7"
    return c


def _entity_logo_flowable(entity, max_w_mm=40, max_h_mm=18):
    if not entity or not entity.get("logo_path"):
        return None
    try:
        from reportlab.platypus import Image as RLImage
        from reportlab.lib.units import mm
        from reportlab.lib.utils import ImageReader
        data, ct = get_object(entity["logo_path"])
        if "svg" in (ct or ""):
            return None
        ir = ImageReader(io.BytesIO(data))
        iw, ih = ir.getSize()
        ratio = min((max_w_mm * mm) / iw, (max_h_mm * mm) / ih)
        return RLImage(io.BytesIO(data), width=iw * ratio, height=ih * ratio)
    except Exception:
        return None


def _excel_response(filename, headers, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="002FA7")
    for r in rows:
        ws.append(r)
    for i, _ in enumerate(headers, 1):
        ws.column_dimensions[chr(64 + i)].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'},
    )


def _pdf_response(title, subtitle, headers, rows, filename="export", entity=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    brand = colors.HexColor(_brand_color(entity))
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=18 * mm, bottomMargin=15 * mm,
                            leftMargin=15 * mm, rightMargin=15 * mm)
    styles = getSampleStyleSheet()
    h = ParagraphStyle("h", parent=styles["Title"], fontSize=18, textColor=brand, alignment=0)
    sub = ParagraphStyle("sub", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#52525B"))
    heading = Paragraph(f"{(entity or {}).get('name', 'Hapo Group')} — {title}", h)
    subline = Paragraph(f"{subtitle} &nbsp;•&nbsp; Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}", sub)
    logo = _entity_logo_flowable(entity)
    if logo:
        head = Table([[logo, [heading, subline]]], colWidths=[44 * mm, None])
        head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (0, 0), 0)]))
        elements = [head, Spacer(1, 8 * mm)]
    else:
        elements = [heading, subline, Spacer(1, 8 * mm)]
    data = [headers] + (rows if rows else [["No data"] + [""] * (len(headers) - 1)])
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), brand),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F4F5")]),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E4E4E7")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(table)
    doc.build(elements)
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
    )


# ===========================================================================
# STAGE 2 — Contacts, Tax Rates, Invoices, Reports, COA Import, Team
# ===========================================================================

class ContactInput(BaseModel):
    name: str  # company name (primary)
    type: str = "customer"  # customer/supplier/both
    contact_person: Optional[str] = ""
    email: Optional[str] = ""
    phone: Optional[str] = ""
    billing_address: Optional[str] = ""
    postal_address: Optional[str] = ""
    tax_number: Optional[str] = ""
    default_currency: str = "ZAR"


class ContactImportInput(BaseModel):
    contacts: List[ContactInput]


class InvoiceLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str
    tax_rate_id: Optional[str] = None
    inventory_item_id: Optional[str] = None
    product_id: Optional[str] = None


class InvoiceInput(BaseModel):
    contact_id: str
    invoice_number: Optional[str] = ""
    issue_date: str
    due_date: str
    currency: str = "ZAR"
    exchange_rate: float = 1.0
    reference: Optional[str] = ""
    status: str = "draft"  # draft/sent
    customer_po_number: Optional[str] = ""
    notes: Optional[str] = ""
    lines: List[InvoiceLineInput]


class PaymentInput(BaseModel):
    date: str
    amount: float
    bank_account_id: str  # chart_of_accounts id (bank GL)
    method: Optional[str] = "eft"
    reference: Optional[str] = ""


class InviteInput(BaseModel):
    email: EmailStr
    full_name: Optional[str] = None
    roles: List[dict] = Field(default_factory=list)  # [{entity_id, role}]


class RoleInput(BaseModel):
    user_id: str
    entity_id: str
    role: str


class SuperAdminInput(BaseModel):
    user_id: str
    is_super_admin: bool


async def _account_by_code(entity_id: str, code: str):
    return await db.chart_of_accounts.find_one({"entity_id": entity_id, "code": code})


async def _next_number(entity_id: str, collection, prefix: str) -> str:
    count = await collection.count_documents({"entity_id": entity_id})
    return f"{prefix}-{count + 1:05d}"


# ------------------------- Tax Rates -------------------------
@api.get("/entities/{entity_id}/tax-rates")
async def list_tax_rates(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    rates = await db.tax_rates.find({"entity_id": entity_id, "is_active": True}, {"_id": 0}).to_list(100)
    rates.sort(key=lambda r: r["rate_percent"])
    return rates


@api.get("/entities/{entity_id}/fx-rate")
async def fx_rate(entity_id: str, currency: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    cur = (currency or "").upper()
    if cur == "ZAR":
        return {"currency": "ZAR", "rate": 1.0, "date": date.today().isoformat()}
    if cur not in ("USD", "EUR", "GBP"):
        raise HTTPException(status_code=400, detail="Supported currencies: USD, EUR, GBP")
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get("https://api.frankfurter.app/latest", params={"from": cur, "to": "ZAR"})
            data = r.json()
        rate = float(data["rates"]["ZAR"])
        return {"currency": cur, "rate": round(rate, 6), "date": data.get("date")}
    except Exception:
        raise HTTPException(status_code=502, detail="Could not fetch a live rate. Enter it manually.")


# ------------------------- Contacts -------------------------
@api.get("/entities/{entity_id}/contacts")
async def list_contacts(entity_id: str, type: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if type and type != "all":
        q["type"] = {"$in": [type, "both"]}
    contacts = await db.contacts.find(q, {"_id": 0}).to_list(2000)
    contacts.sort(key=lambda c: c["name"].lower())
    return contacts


@api.post("/entities/{entity_id}/contacts")
async def create_contact(entity_id: str, body: ContactInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, **body.model_dump(),
           "created_at": datetime.now(timezone.utc).isoformat()}
    await db.contacts.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.put("/entities/{entity_id}/contacts/{contact_id}")
async def update_contact(entity_id: str, contact_id: str, body: ContactInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    r = await db.contacts.update_one({"id": contact_id, "entity_id": entity_id}, {"$set": body.model_dump()})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Contact not found")
    return await db.contacts.find_one({"id": contact_id}, {"_id": 0})


@api.delete("/entities/{entity_id}/contacts/{contact_id}")
async def delete_contact(entity_id: str, contact_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    if await db.invoices.find_one({"entity_id": entity_id, "contact_id": contact_id}):
        raise HTTPException(status_code=400, detail="Cannot delete a contact linked to invoices. Void or reassign them first.")
    if await db.bills.find_one({"entity_id": entity_id, "contact_id": contact_id}):
        raise HTTPException(status_code=400, detail="Cannot delete a contact linked to bills. Void or reassign them first.")
    r = await db.contacts.delete_one({"id": contact_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Contact not found")
    await _audit(entity_id, user, "delete", "contacts", contact_id, "Contact", "Deleted contact")
    return {"ok": True}


@api.post("/entities/{entity_id}/contacts/import")
async def import_contacts(entity_id: str, body: ContactImportInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = {c["name"].strip().lower(): c for c in await db.contacts.find({"entity_id": entity_id}).to_list(5000)}
    created, updated = 0, 0
    for c in body.contacts:
        if not (c.name or "").strip():
            continue
        key = c.name.strip().lower()
        data = c.model_dump()
        if key in existing:
            await db.contacts.update_one({"id": existing[key]["id"], "entity_id": entity_id}, {"$set": data})
            updated += 1
        else:
            await db.contacts.insert_one({"id": str(uuid.uuid4()), "entity_id": entity_id, **data,
                                          "created_at": datetime.now(timezone.utc).isoformat()})
            created += 1
    await _audit(entity_id, user, "import", "contacts", entity_id, "Contacts", f"Imported {created} new, {updated} updated")
    return {"created": created, "updated": updated}


# ------------------------- Invoices -------------------------
async def _compute_invoice(entity_id: str, lines: List[InvoiceLineInput]):
    rates = {r["id"]: r for r in await db.tax_rates.find({"entity_id": entity_id}).to_list(100)}
    accounts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    computed = []
    subtotal = 0.0
    tax_total = 0.0
    for l in lines:
        if l.account_id not in accounts:
            raise HTTPException(status_code=400, detail="Invalid revenue account on a line")
        rate = rates.get(l.tax_rate_id)
        rate_pct = rate["rate_percent"] if rate else 0.0
        net, tax = _line_amounts(l.quantity, l.unit_price, rate_pct)
        subtotal += net
        tax_total += tax
        computed.append({
            "id": str(uuid.uuid4()), "description": l.description, "quantity": l.quantity,
            "unit_price": money(l.unit_price), "account_id": l.account_id,
            "account_code": accounts[l.account_id]["code"], "account_name": accounts[l.account_id]["name"],
            "tax_rate_id": l.tax_rate_id, "tax_rate_percent": rate_pct, "tax_amount": tax,
            "line_total": money(net + tax), "net": net,
            "inventory_item_id": getattr(l, "inventory_item_id", None),
            "product_id": getattr(l, "product_id", None),
        })
    return computed, money(subtotal), money(tax_total), money(subtotal + tax_total)


async def _post_invoice_journal(entity_id: str, invoice: dict, user: dict):
    ar = await _account_by_code(entity_id, "1100")  # Accounts Receivable
    vat = await _account_by_code(entity_id, "2100")  # VAT Output
    if not ar:
        raise HTTPException(status_code=400, detail="Accounts Receivable (1100) account missing")
    rate = invoice.get("exchange_rate", 1.0) or 1.0
    lines = [{
        "id": str(uuid.uuid4()), "account_id": ar["id"], "account_code": ar["code"], "account_name": ar["name"],
        "debit": money(invoice["total"] * rate), "credit": 0.0, "description": f"Invoice {invoice['invoice_number']}",
        "contact_id": invoice["contact_id"], "tracking_category_id": None,
    }]
    for l in invoice["lines"]:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": l["account_id"], "account_code": l["account_code"],
            "account_name": l["account_name"], "debit": 0.0, "credit": money(l["net"] * rate),
            "description": l["description"], "contact_id": invoice["contact_id"], "tracking_category_id": None,
        })
    if invoice["tax_total"] > 0 and vat:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": vat["id"], "account_code": vat["code"],
            "account_name": vat["name"], "debit": 0.0, "credit": money(invoice["tax_total"] * rate),
            "description": f"VAT on {invoice['invoice_number']}", "contact_id": invoice["contact_id"],
            "tracking_category_id": None,
        })
    # Inventory COGS: for lines linked to a stock item, post Dr 5000 COGS / Cr 1200 Inventory at cost
    cogs_acc = await _account_by_code(entity_id, "5000")
    inv_acc = await _account_by_code(entity_id, "1200")
    cogs_total = 0.0
    stock_moves = []
    for l in invoice["lines"]:
        iid = l.get("inventory_item_id")
        if not iid:
            continue
        item = await db.inventory_items.find_one({"id": iid, "entity_id": entity_id})
        if not item:
            continue
        cost = money((item.get("unit_cost", 0) or 0) * l["quantity"])
        stock_moves.append((item, l["quantity"], money(item.get("unit_cost", 0) or 0)))
        if cost > 0:
            cogs_total = money(cogs_total + cost)
    if cogs_total > 0 and cogs_acc and inv_acc:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": cogs_acc["id"], "account_code": cogs_acc["code"],
            "account_name": cogs_acc["name"], "debit": cogs_total, "credit": 0.0,
            "description": f"COGS on {invoice['invoice_number']}", "contact_id": invoice["contact_id"], "tracking_category_id": None,
        })
        lines.append({
            "id": str(uuid.uuid4()), "account_id": inv_acc["id"], "account_code": inv_acc["code"],
            "account_name": inv_acc["name"], "debit": 0.0, "credit": cogs_total,
            "description": f"Inventory reduction {invoice['invoice_number']}", "contact_id": invoice["contact_id"], "tracking_category_id": None,
        })
    je_total = money(invoice["total"] * rate + cogs_total)
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": invoice["issue_date"],
        "reference": invoice["invoice_number"], "narration": f"Sales invoice {invoice['invoice_number']}",
        "source_type": "invoice", "source_id": invoice["id"], "created_by": user["id"],
        "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": je_total, "total_credit": je_total, "lines": lines,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    for item, qty, unit_cost in stock_moves:
        new_bal = money((item.get("quantity_on_hand", 0) or 0) - qty)
        await db.inventory_items.update_one({"id": item["id"]}, {"$inc": {"quantity_on_hand": -qty}})
        await _record_movement(entity_id, item["id"], invoice["issue_date"], "sale", -qty, unit_cost, new_bal, invoice["invoice_number"])
    return je["id"]


@api.get("/entities/{entity_id}/invoices")
async def list_invoices(entity_id: str, status: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if status and status != "all":
        q["status"] = status
    invoices = await db.invoices.find(q, {"_id": 0}).to_list(3000)
    # attach contact names + overdue flag
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    today = datetime.now(timezone.utc).date().isoformat()
    for inv in invoices:
        inv["contact_name"] = contacts.get(inv["contact_id"], {}).get("name", "—")
        if inv["status"] in ("sent", "partial") and inv["due_date"] < today:
            inv["status_display"] = "overdue"
        else:
            inv["status_display"] = inv["status"]
    invoices.sort(key=lambda i: (i["issue_date"], i["invoice_number"]), reverse=True)
    return invoices


@api.get("/entities/{entity_id}/invoices/{invoice_id}")
async def get_invoice(entity_id: str, invoice_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    inv["contact"] = await db.contacts.find_one({"id": inv["contact_id"]}, {"_id": 0})
    return inv


@api.post("/entities/{entity_id}/invoices")
async def create_invoice(entity_id: str, body: InvoiceInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one invoice line")
    contact = await db.contacts.find_one({"id": body.contact_id, "entity_id": entity_id})
    if not contact:
        raise HTTPException(status_code=400, detail="Invalid customer")
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, body.lines)
    number = body.invoice_number or await _next_number(entity_id, db.invoices, "INV")
    inv = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": body.contact_id,
        "invoice_number": number, "issue_date": body.issue_date, "due_date": body.due_date,
        "currency": body.currency, "exchange_rate": (body.exchange_rate if body.currency != "ZAR" and body.exchange_rate > 0 else 1.0), "reference": body.reference or "",
        "customer_po_number": body.customer_po_number or "", "notes": body.notes or "",
        "status": body.status if body.status in ("draft", "sent") else "draft",
        "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if inv["status"] == "sent":
        inv["journal_entry_id"] = await _post_invoice_journal(entity_id, inv, user)
    await db.invoices.insert_one({**inv})
    inv.pop("_id", None)
    await _audit(entity_id, user, "create", "invoices", inv["id"], inv["invoice_number"], f"{inv['status']} · total {inv['total']}")
    return inv


@api.put("/entities/{entity_id}/invoices/{invoice_id}")
async def update_invoice(entity_id: str, invoice_id: str, body: InvoiceInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if existing["status"] != "draft":
        raise HTTPException(status_code=400, detail="Only draft invoices can be edited")
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, body.lines)
    update = {
        "contact_id": body.contact_id, "issue_date": body.issue_date, "due_date": body.due_date,
        "currency": body.currency, "exchange_rate": (body.exchange_rate if body.currency != "ZAR" and body.exchange_rate > 0 else 1.0),
        "reference": body.reference or "", "lines": computed, "subtotal": subtotal,
        "tax_total": tax_total, "total": total, "status": body.status,
        "customer_po_number": body.customer_po_number or "", "notes": body.notes or "",
    }
    if body.status == "sent":
        merged = {**existing, **update}
        update["journal_entry_id"] = await _post_invoice_journal(entity_id, merged, user)
    await db.invoices.update_one({"id": invoice_id}, {"$set": update})
    return await db.invoices.find_one({"id": invoice_id}, {"_id": 0})


@api.post("/entities/{entity_id}/invoices/{invoice_id}/send")
async def send_invoice(entity_id: str, invoice_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv["status"] != "draft":
        raise HTTPException(status_code=400, detail="Invoice already sent")
    je_id = await _post_invoice_journal(entity_id, inv, user)
    await db.invoices.update_one({"id": invoice_id}, {"$set": {"status": "sent", "journal_entry_id": je_id}})
    await _audit(entity_id, user, "send", "invoices", invoice_id, inv["invoice_number"], "Marked sent & posted")
    return {"ok": True}


@api.post("/entities/{entity_id}/invoices/{invoice_id}/payment")
async def record_payment(entity_id: str, invoice_id: str, body: PaymentInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv["status"] in ("draft", "void"):
        raise HTTPException(status_code=400, detail="Send the invoice before recording a payment")
    bank = await db.chart_of_accounts.find_one({"id": body.bank_account_id, "entity_id": entity_id})
    ar = await _account_by_code(entity_id, "1100")
    if not bank or not ar:
        raise HTTPException(status_code=400, detail="Invalid bank account")
    outstanding = money(inv["total"] - inv.get("amount_paid", 0))
    amount = money(body.amount)
    if amount <= 0 or amount > outstanding + 0.001:
        raise HTTPException(status_code=400, detail=f"Payment must be between 0 and {outstanding:,.2f}")
    return await _apply_invoice_payment(entity_id, inv, amount, body.date, bank, ar, body.method, body.reference, user)


async def _apply_invoice_payment(entity_id, inv, amount, pay_date, bank, ar, method, reference, user):
    body = PaymentInput(date=pay_date, amount=amount, bank_account_id=bank["id"], method=method, reference=reference)
    invoice_id = inv["id"]
    rate = inv.get("exchange_rate", 1.0) or 1.0
    base = money(amount * rate)
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": body.date,
        "reference": await _next_number(entity_id, db.journal_entries, "PMT"),
        "narration": f"Payment for {inv['invoice_number']}", "source_type": "payment",
        "source_id": inv["id"], "created_by": user["id"], "created_by_name": user.get("full_name"),
        "status": "posted", "total_debit": base, "total_credit": base,
        "lines": [
            {"id": str(uuid.uuid4()), "account_id": bank["id"], "account_code": bank["code"],
             "account_name": bank["name"], "debit": base, "credit": 0.0,
             "description": f"Payment {inv['invoice_number']}", "contact_id": inv["contact_id"], "tracking_category_id": None},
            {"id": str(uuid.uuid4()), "account_id": ar["id"], "account_code": ar["code"],
             "account_name": ar["name"], "debit": 0.0, "credit": base,
             "description": f"Payment {inv['invoice_number']}", "contact_id": inv["contact_id"], "tracking_category_id": None},
        ],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    await db.payments.insert_one({
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": inv["contact_id"],
        "date": body.date, "amount": amount, "currency": inv["currency"], "applied_to": inv["id"],
        "bank_account_id": body.bank_account_id, "method": body.method, "reference": body.reference,
        "journal_entry_id": je["id"], "created_at": datetime.now(timezone.utc).isoformat(),
    })
    new_paid = money(inv.get("amount_paid", 0) + amount)
    new_status = "paid" if new_paid >= inv["total"] - 0.001 else "partial"
    await db.invoices.update_one({"id": invoice_id}, {"$set": {"amount_paid": new_paid, "status": new_status}})
    await _audit(entity_id, user, "payment", "invoices", invoice_id, inv["invoice_number"], f"Received {amount} → {new_status}")
    return {"ok": True, "amount_paid": new_paid, "status": new_status}


@api.post("/entities/{entity_id}/invoices/{invoice_id}/void")
async def void_invoice(entity_id: str, invoice_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if money(inv.get("amount_paid", 0)) > 0:
        raise HTTPException(status_code=400, detail="Cannot void an invoice with recorded payments. Reverse the payments first.")
    await db.invoices.update_one({"id": invoice_id}, {"$set": {"status": "void"}})
    if inv.get("journal_entry_id"):
        await db.journal_entries.update_one({"id": inv["journal_entry_id"]}, {"$set": {"status": "void"}})
    # Void Restocks: return sold stock to inventory so quantities stay accurate
    restocked = []
    if inv.get("journal_entry_id"):
        for l in inv.get("lines", []):
            iid = l.get("inventory_item_id")
            qty = l.get("quantity") or 0
            if not iid or qty <= 0:
                continue
            item = await db.inventory_items.find_one({"id": iid, "entity_id": entity_id})
            if not item:
                continue
            new_bal = money((item.get("quantity_on_hand", 0) or 0) + qty)
            await db.inventory_items.update_one({"id": iid}, {"$inc": {"quantity_on_hand": qty}})
            await _record_movement(entity_id, iid, inv.get("issue_date", ""), "void_restock", qty,
                                   money(item.get("unit_cost", 0) or 0), new_bal, f"Void {inv['invoice_number']}")
            restocked.append(item.get("name"))
    await _audit(entity_id, user, "void", "invoices", invoice_id, inv["invoice_number"],
                 "Voided invoice" + (f" · restocked {len(restocked)} item(s)" if restocked else ""))
    return {"ok": True, "restocked": restocked}


@api.get("/entities/{entity_id}/invoices/{invoice_id}/pdf")
async def invoice_pdf(entity_id: str, invoice_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    entity = await _fetch_entity(entity_id)
    contact = await db.contacts.find_one({"id": inv["contact_id"]}, {"_id": 0})
    return _invoice_pdf(entity, contact, inv)


def _ml(txt):
    """Multiline text -> HTML <br/> for Paragraph."""
    if not txt:
        return ""
    return "<br/>".join(str(txt).strip().splitlines())


def _invoice_pdf(entity, contact, inv, kind="invoice", as_bytes=False):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    entity = entity or {}
    is_bill = kind == "bill"
    is_quote = kind == "quote"
    if is_bill:
        number = inv["bill_number"]; doc_title = "TAX INVOICE"; number_label = "Bill Number"; date_label = "Bill Date"; due_label = "Due Date"
    elif is_quote:
        number = inv["quote_number"]; doc_title = "QUOTE"; number_label = "Quote Number"; date_label = "Date"; due_label = "Expiry"
    elif kind == "purchase_order":
        number = inv.get("order_number", ""); doc_title = "PURCHASE ORDER"; number_label = "PO Number"; date_label = "Order Date"; due_label = "Delivery Date"
    elif kind == "sales_order":
        number = inv.get("order_number", ""); doc_title = "SALES ORDER"; number_label = "SO Number"; date_label = "Order Date"; due_label = "Delivery Date"
    else:
        number = inv["invoice_number"]; doc_title = "TAX INVOICE"; number_label = "Invoice Number"; date_label = "Invoice Date"; due_label = "Due Date"

    cur = inv.get("currency") or entity.get("base_currency") or "ZAR"

    def fmt(n):
        return f"{money(n):,.2f}"

    ink = colors.HexColor("#1A1A1A")
    grey = colors.HexColor("#6B7280")
    rule = colors.HexColor("#1A1A1A")
    light = colors.HexColor("#D4D4D8")

    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("t", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=30, textColor=ink, alignment=0, leading=32)
    sup_st = ParagraphStyle("sup", parent=styles["Normal"], fontSize=9, textColor=ink, leading=12, alignment=2)
    cust_st = ParagraphStyle("cust", parent=styles["Normal"], fontSize=9, textColor=ink, leading=13, alignment=0)
    lbl_st = ParagraphStyle("lbl", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9, textColor=ink, leading=13, alignment=0)
    val_st = ParagraphStyle("val", parent=styles["Normal"], fontSize=9, textColor=ink, leading=13, alignment=2)
    th_st = ParagraphStyle("th", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, textColor=ink, leading=11)
    td_st = ParagraphStyle("td", parent=styles["Normal"], fontSize=9, textColor=ink, leading=12)
    terms_h = ParagraphStyle("th2", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9, textColor=ink, leading=13)
    terms_st = ParagraphStyle("terms", parent=styles["Normal"], fontSize=8, textColor=ink, leading=11)

    W = 174 * mm

    def footer(canvas, doc_):
        canvas.saveState()
        foot_bits = []
        if entity.get("company_reg_no"):
            foot_bits.append(f"Company Registration No: {entity['company_reg_no']}.")
        ro = entity.get("registered_office") or entity.get("address") or ""
        if ro:
            foot_bits.append("Registered Office: " + " ".join(str(ro).split()) + ".")
        text = "  ".join(foot_bits)
        if text:
            canvas.setFont("Helvetica", 7.5)
            canvas.setFillColor(grey)
            canvas.setStrokeColor(light)
            canvas.line(18 * mm, 14 * mm, 18 * mm + W, 14 * mm)
            canvas.drawString(18 * mm, 9 * mm, text[:160])
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=16 * mm, bottomMargin=18 * mm, leftMargin=18 * mm, rightMargin=18 * mm)

    # ---- Header: title (left) + logo & supplier (right) ----
    sup_lines = [f"<b>{entity.get('legal_name') or entity.get('name', '')}</b>"]
    if entity.get("address"):
        sup_lines.append(_ml(entity["address"]))
    sup_para = Paragraph("<br/>".join([x for x in sup_lines if x]), sup_st)
    logo = _entity_logo_flowable(entity, max_w_mm=42, max_h_mm=20)
    right_stack = [t for t in ([logo] if logo else []) + [Spacer(1, 3 * mm) if logo else None, sup_para] if t is not None]
    title_stack = [Paragraph(doc_title, title_st)]
    header = Table([[title_stack, right_stack]], colWidths=[95 * mm, W - 95 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    # ---- Customer block (left) + meta (right) ----
    cust_bits = [f"<b>{(contact or {}).get('name', '')}</b>"]
    if (contact or {}).get("billing_address"):
        cust_bits.append(_ml(contact["billing_address"]))
    if (contact or {}).get("tax_number"):
        cust_bits.append(f"VAT Number: {contact['tax_number']}")
    cust_para = Paragraph("<br/>".join(cust_bits), cust_st)

    meta_data = [
        [Paragraph(date_label, lbl_st), Paragraph(inv.get("issue_date", ""), val_st)],
        [Paragraph(due_label, lbl_st), Paragraph(inv.get("due_date", ""), val_st)],
        [Paragraph(number_label, lbl_st), Paragraph(number, val_st)],
    ]
    if inv.get("reference"):
        meta_data.append([Paragraph("Reference", lbl_st), Paragraph(str(inv["reference"]), val_st)])
    _po_val = inv.get("order_number") if is_bill else inv.get("customer_po_number")
    if _po_val:
        meta_data.append([Paragraph("Order Number" if is_bill else "Customer PO", lbl_st), Paragraph(str(_po_val), val_st)])
    if entity.get("tax_number"):
        meta_data.append([Paragraph("VAT Number", lbl_st), Paragraph(str(entity["tax_number"]), val_st)])
    meta_data.append([Paragraph("Currency", lbl_st), Paragraph(cur, val_st)])
    meta_tbl = Table(meta_data, colWidths=[38 * mm, (W - 95 * mm) - 38 * mm])
    meta_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    party = Table([[cust_para, meta_tbl]], colWidths=[95 * mm, W - 95 * mm])
    party.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    # ---- Line items ----
    data = [[Paragraph("Description", th_st), Paragraph("Quantity", th_st), Paragraph("Unit Price", th_st),
             Paragraph("VAT", th_st), Paragraph(f"Amount {cur}", th_st)]]
    for l in inv["lines"]:
        data.append([Paragraph(l["description"], td_st), f"{l['quantity']:,.2f}", fmt(l["unit_price"]),
                     f"{l['tax_rate_percent']:g}%", fmt(l["net"])])
    column_widths = [84 * mm, 20 * mm, 26 * mm, 14 * mm, 30 * mm]
    tbl = Table(data, colWidths=column_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("ALIGN", (0, 0), (0, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F3F4")]),
        ("LINEABOVE", (0, 0), (-1, 0), 1, rule), ("LINEBELOW", (0, 0), (-1, 0), 1, rule),
        ("LINEBELOW", (0, -1), (-1, -1), 1, rule),
        ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        ("TOPPADDING", (0, 1), (-1, -1), 8), ("BOTTOMPADDING", (0, 1), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))

    # Keep subtotal and total values on the same description and amount columns as the items.
    tot_rows = [
        ["Subtotal", "", "", "", fmt(inv["subtotal"])],
        ["", "", "", "TOTAL VAT", fmt(inv["tax_total"])],
        [f"TOTAL {cur}", "", "", "", fmt(inv["total"])],
    ]
    if not is_quote and money(inv.get("amount_paid", 0)) > 0:
        tot_rows.append(["Paid", "", "", "", fmt(inv.get("amount_paid", 0))])
        tot_rows.append(["Balance Due", "", "", "", fmt(inv["total"] - inv.get("amount_paid", 0))])
    totals = Table(tot_rows, colWidths=column_widths)
    totals.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (0, 0), (0, -1), "LEFT"), ("ALIGN", (4, 0), (4, -1), "RIGHT"),
        ("SPAN", (0, 1), (3, 1)), ("ALIGN", (0, 1), (3, 1), "RIGHT"),
        ("LINEABOVE", (0, 2), (-1, 2), 1, rule), ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
        ("FONTSIZE", (0, 2), (-1, 2), 11),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))

    # ---- Terms / banking (left) ----
    terms_flow = []
    if not is_quote:
        terms_flow.append(Paragraph(f"<b>Due Date:</b> {inv.get('due_date', '')}", terms_st))
        terms_flow.append(Spacer(1, 2 * mm))
    bank_lines = []
    if entity.get("bank_account_name"):
        bank_lines.append(f"<b>Account Holder:</b> {entity['bank_account_name']}")
    if entity.get("bank_name"):
        bank_lines.append(f"<b>Bank:</b> {entity['bank_name']}")
    if entity.get("bank_account_number"):
        bank_lines.append(f"<b>Account Number:</b> {entity['bank_account_number']}")
    if entity.get("bank_branch_code"):
        bank_lines.append(f"<b>Branch Code:</b> {entity['bank_branch_code']}")
    if entity.get("bank_account_type"):
        bank_lines.append(f"<b>Account Type:</b> {entity['bank_account_type']}")
    if bank_lines:
        terms_flow.append(Paragraph("<br/>".join(bank_lines), terms_st))
    free_terms = entity.get("quote_terms") if is_quote else entity.get("invoice_terms")
    if free_terms:
        terms_flow.append(Spacer(1, 2 * mm))
        terms_flow.append(Paragraph("<b>Terms</b>", terms_h))
        terms_flow.append(Paragraph(_ml(free_terms), terms_st))
    if inv.get("notes"):
        terms_flow.append(Spacer(1, 2 * mm))
        terms_flow.append(Paragraph("<b>Notes</b>", terms_h))
        terms_flow.append(Paragraph(_ml(inv["notes"]), terms_st))

    elements = [header, Spacer(1, 6 * mm)]
    elements += [party, Spacer(1, 7 * mm), tbl, Spacer(1, 3 * mm), totals]
    if terms_flow:
        elements += [Spacer(1, 7 * mm), *terms_flow]
    doc.build(elements, onFirstPage=footer, onLaterPages=footer)
    buf.seek(0)
    data = buf.getvalue()
    if as_bytes:
        return data, number
    return StreamingResponse(io.BytesIO(data), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{number}.pdf"'})


# ------------------------- Trial Balance -------------------------
async def _trial_balance_rows(entity_id: str, as_of: Optional[str]):
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id}, {"_id": 0}).to_list(1000)
    accounts.sort(key=lambda a: a["code"])
    q = {"entity_id": entity_id, "status": "posted"}
    if as_of:
        q["date"] = {"$lte": as_of}
    entries = await db.journal_entries.find(q, {"_id": 0}).to_list(20000)
    bal = {}
    for e in entries:
        for l in e["lines"]:
            bal.setdefault(l["account_id"], 0.0)
            bal[l["account_id"]] += l["debit"] - l["credit"]
    rows = []
    total_debit = 0.0
    total_credit = 0.0
    for a in accounts:
        net = money(bal.get(a["id"], 0.0))
        if net == 0:
            continue
        debit = net if net > 0 else 0.0
        credit = -net if net < 0 else 0.0
        total_debit += debit
        total_credit += credit
        rows.append({"code": a["code"], "name": a["name"], "account_type": a["account_type"],
                     "debit": money(debit), "credit": money(credit)})
    return rows, money(total_debit), money(total_credit)


@api.get("/entities/{entity_id}/reports/trial-balance")
async def trial_balance(entity_id: str, as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    rows, td, tc = await _trial_balance_rows(entity_id, as_of)
    return {"as_of": as_of, "rows": rows, "total_debit": td, "total_credit": tc, "balanced": td == tc}


@api.get("/entities/{entity_id}/reports/trial-balance/export")
async def trial_balance_export(entity_id: str, format: str = Query("pdf"), as_of: Optional[str] = None,
                               user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    rows, td, tc = await _trial_balance_rows(entity_id, as_of)
    headers = ["Code", "Account", "Debit (R)", "Credit (R)"]
    body_rows = [[r["code"], r["name"], f"{r['debit']:,.2f}" if r["debit"] else "",
                  f"{r['credit']:,.2f}" if r["credit"] else ""] for r in rows]
    body_rows.append(["", "TOTAL", f"{td:,.2f}", f"{tc:,.2f}"])
    sub = f"{entity['name']} · As of {as_of or 'today'}"
    if format == "excel":
        return _excel_response(f"trial_balance_{entity['name']}", headers, body_rows)
    return _pdf_response("Trial Balance", sub, headers, body_rows, filename=f"trial_balance_{entity['name']}", entity=entity)


# ------------------------- COA CSV Import -------------------------
class CoaImportRow(BaseModel):
    code: str
    name: str
    account_type: str
    account_subtype: Optional[str] = ""


class CoaImportInput(BaseModel):
    rows: List[CoaImportRow]


@api.post("/entities/{entity_id}/accounts/import")
async def import_accounts(entity_id: str, body: CoaImportInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    created = 0
    updated = 0
    errors = []
    valid_types = {"asset", "liability", "equity", "revenue", "expense"}
    for i, row in enumerate(body.rows):
        at = (row.account_type or "").strip().lower()
        if not row.code.strip() or not row.name.strip():
            errors.append(f"Row {i + 1}: code and name required")
            continue
        if at not in valid_types:
            errors.append(f"Row {i + 1} ({row.code}): invalid type '{row.account_type}'")
            continue
        existing = await db.chart_of_accounts.find_one({"entity_id": entity_id, "code": row.code.strip()})
        if existing:
            await db.chart_of_accounts.update_one({"id": existing["id"]}, {"$set": {
                "name": row.name.strip(), "account_type": at,
                "account_subtype": (row.account_subtype or "").strip(), "is_active": True}})
            updated += 1
        else:
            await db.chart_of_accounts.insert_one({
                "id": str(uuid.uuid4()), "entity_id": entity_id, "code": row.code.strip(),
                "name": row.name.strip(), "account_type": at,
                "account_subtype": (row.account_subtype or "").strip(),
                "is_group_account": False, "tax_rate_id": None, "is_active": True})
            created += 1
    return {"created": created, "updated": updated, "errors": errors}


# ------------------------- Team & Access -------------------------
@api.get("/team/users")
async def team_users(user: dict = Depends(current_user)):
    if user.get("is_super_admin") is not True:
        raise HTTPException(status_code=403, detail="Only Super Admins can view the team")
    users = await db.users.find(
        {}, {"password_hash": 0, "invitation_token_hash": 0}
    ).to_list(1000)
    all_roles = await db.user_entity_roles.find({}).to_list(5000)
    roles_by_user = {}
    for r in all_roles:
        roles_by_user.setdefault(r["user_id"], {})[r["entity_id"]] = r["role"]
    out = []
    now = datetime.now(timezone.utc)
    for u in users:
        invitation_status = u.get("invitation_status", "active")
        if invitation_status == "pending":
            try:
                expires_at = datetime.fromisoformat(u["invitation_expires_at"])
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                expired = now >= expires_at
            except (KeyError, TypeError, ValueError):
                expired = True
            if expired:
                await db.users.update_one(
                    {"_id": u["_id"], "invitation_status": "pending"},
                    {
                        "$set": {"invitation_status": "expired"},
                        "$unset": {"invitation_token_hash": "", "invitation_expires_at": ""},
                    },
                )
                invitation_status = "expired"

        uid = str(u["_id"])
        failed_attempts = int(u.get("failed_login_attempts", 0))
        is_locked = (
            u.get("account_locked") is True
            or (bool(u.get("locked_until")) and failed_attempts >= LOGIN_FAILURE_LIMIT)
        )
        out.append({
            "id": uid,
            "email": u["email"],
            "full_name": u.get("full_name"),
            "roles": roles_by_user.get(uid, {}),
            "is_super_admin": u.get("is_super_admin") is True,
            "invitation_status": invitation_status,
            "is_locked": is_locked,
            "failed_login_attempts": failed_attempts,
        })
    out.sort(key=lambda x: (x["full_name"] or x["email"]).lower())
    return out


def _assert_super_admin(user: dict):
    if user.get("is_super_admin") is not True:
        raise HTTPException(status_code=403, detail="Only Super Admins can manage user access")


@api.post("/team/invite")
async def team_invite(body: InviteInput, request: Request, user: dict = Depends(current_user)):
    _assert_super_admin(user)
    if not body.roles:
        raise HTTPException(status_code=400, detail="Assign at least one entity role")
    entity_ids = [role["entity_id"] for role in body.roles]
    if len(entity_ids) != len(set(entity_ids)):
        raise HTTPException(status_code=400, detail="Assign only one role per entity")
    for role in body.roles:
        if role["role"] not in ROLE_RANK:
            raise HTTPException(status_code=400, detail=f"Invalid role: {role['role']}")
        if not await db.entities.find_one({"id": role["entity_id"]}):
            raise HTTPException(status_code=404, detail="Entity not found")
    email = body.email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing and existing.get("invitation_status") not in {"pending", "expired"}:
        raise HTTPException(status_code=409, detail="This email already has an account")

    full_name = (body.full_name or "").strip() or email.split("@", 1)[0]
    token = secrets.token_urlsafe(32)
    invitation_url = _invitation_link(token, request.headers.get("origin"))
    invitation_html = render_invitation_email(
        full_name=full_name,
        email=email,
        invitation_url=invitation_url,
        expiry_days=INVITATION_EXPIRY_DAYS,
    )
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=INVITATION_EXPIRY_DAYS)).isoformat()
    invite_fields = {
        "email": email,
        "full_name": full_name,
        "invitation_status": "pending",
        "invitation_token_hash": hashlib.sha256(token.encode()).hexdigest(),
        "invitation_expires_at": expires_at,
        "invited_at": now.isoformat(),
        "invited_by": user["id"],
    }
    if existing:
        uid = str(existing["_id"])
        await db.users.update_one({"_id": existing["_id"]}, {"$set": invite_fields})
    else:
        invite_fields["created_at"] = now.isoformat()
        result = await db.users.insert_one(invite_fields)
        uid = str(result.inserted_id)

    for r in body.roles:
        await db.user_entity_roles.update_one(
            {"user_id": uid, "entity_id": r["entity_id"]},
            {"$set": {"user_id": uid, "entity_id": r["entity_id"], "role": r["role"]}}, upsert=True)

    await send_email(
        to=email,
        subject="You have been invited to Hapo Books",
        html=invitation_html,
        cc=False,
        allow_local_http_links=invitation_url.startswith("http://"),
    )
    for role in body.roles:
        await _audit(
            role["entity_id"], user, "invite_sent", "users", uid, email,
            f"Invitation sent with {role['role']} access",
        )
    return {
        "id": uid,
        "email": email,
        "full_name": full_name,
        "invitation_status": "pending",
        "expires_at": expires_at,
    }


@api.put("/team/roles")
async def set_role(body: RoleInput, user: dict = Depends(current_user)):
    _assert_super_admin(user)
    if body.role not in ROLE_RANK:
        raise HTTPException(status_code=400, detail="Invalid role")
    if not await db.entities.find_one({"id": body.entity_id}):
        raise HTTPException(status_code=404, detail="Entity not found")
    await db.user_entity_roles.update_one(
        {"user_id": body.user_id, "entity_id": body.entity_id},
        {"$set": {"user_id": body.user_id, "entity_id": body.entity_id, "role": body.role}}, upsert=True)
    return {"ok": True}


@api.delete("/team/roles")
async def remove_role(user_id: str, entity_id: str, user: dict = Depends(current_user)):
    _assert_super_admin(user)
    if user_id == user["id"]:
        raise HTTPException(status_code=400, detail="You cannot remove your own access")
    await db.user_entity_roles.delete_one({"user_id": user_id, "entity_id": entity_id})
    return {"ok": True}


@api.post("/team/users/unlock")
async def unlock_team_user(body: UnlockAccountInput, user: dict = Depends(current_user)):
    _assert_super_admin(user)
    if not ObjectId.is_valid(body.user_id):
        raise HTTPException(status_code=400, detail="Invalid user ID")

    target_id = ObjectId(body.user_id)
    target = await db.users.find_one({"_id": target_id})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    await db.users.update_one(
        {"_id": target_id},
        {
            "$set": {"failed_login_attempts": 0},
            "$unset": {
                "account_locked": "",
                "account_locked_at": "",
                "locked_until": "",
            },
        },
    )
    target_email = target.get("email", "").strip().lower()
    await _audit(
        None,
        user,
        "unlock_account",
        "users",
        body.user_id,
        target_email,
        "Account lockout cleared by Super Admin",
    )
    return {"ok": True}


@api.delete("/team/users/{user_id}")
async def delete_team_user(user_id: str, user: dict = Depends(current_user)):
    _assert_super_admin(user)
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=400, detail="Invalid user ID")
    if user_id == user["id"]:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")

    target_id = ObjectId(user_id)
    target = await db.users.find_one({"_id": target_id})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    target_email = target.get("email", "").strip().lower()
    primary_admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    if primary_admin_email and target_email == primary_admin_email:
        raise HTTPException(status_code=400, detail="The primary Super Admin cannot be deleted")
    if target.get("is_super_admin") is True:
        count = await db.users.count_documents({"is_super_admin": True})
        if count <= 1:
            raise HTTPException(status_code=400, detail="At least one Super Admin must remain")

    await db.user_entity_roles.delete_many({"user_id": user_id})
    await db.otp_codes.delete_many({"email": target_email})
    result = await db.users.delete_one({"_id": target_id})
    if not result.deleted_count:
        raise HTTPException(status_code=404, detail="User not found")
    await _audit(
        None, user, "delete_member", "users", user_id, target_email,
        "Member account and entity access deleted; historical records retained",
    )
    return {"ok": True}


@api.put("/team/super-admin")
async def set_super_admin(body: SuperAdminInput, user: dict = Depends(current_user)):
    if user.get("is_super_admin") is not True:
        raise HTTPException(status_code=403, detail="Only Super Admins can manage Super Admin access")
    if not ObjectId.is_valid(body.user_id):
        raise HTTPException(status_code=400, detail="Invalid user ID")
    if not body.is_super_admin and body.user_id == user["id"]:
        raise HTTPException(status_code=400, detail="You cannot remove your own Super Admin access")

    target_id = ObjectId(body.user_id)
    target = await db.users.find_one({"_id": target_id})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    primary_admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    target_email = target.get("email", "").strip().lower()
    if not body.is_super_admin:
        if target_email == primary_admin_email:
            raise HTTPException(status_code=400, detail="The primary Super Admin cannot be demoted")
        if target.get("is_super_admin") is True:
            count = await db.users.count_documents({"is_super_admin": True})
            if count <= 1:
                raise HTTPException(status_code=400, detail="At least one Super Admin must remain")

    await db.users.update_one(
        {"_id": target_id},
        {"$set": {"is_super_admin": body.is_super_admin}},
    )
    await _audit(
        None, user,
        "grant_super_admin" if body.is_super_admin else "revoke_super_admin",
        "users", body.user_id, target_email,
        "Global Super Admin access updated",
    )
    return {"ok": True, "is_super_admin": body.is_super_admin}


# ===========================================================================
# STAGE 2b/4/6 — Bills (AP), Financial Reports, Group Consolidation
# ===========================================================================

class BillLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str  # expense account
    tax_rate_id: Optional[str] = None


class BillInput(BaseModel):
    contact_id: str
    bill_number: Optional[str] = ""
    issue_date: str
    due_date: str
    currency: str = "ZAR"
    exchange_rate: float = 1.0
    reference: Optional[str] = ""
    status: str = "draft"  # draft/awaiting
    order_number: Optional[str] = ""
    notes: Optional[str] = ""
    receipt_key: Optional[str] = None
    receipt_content_type: Optional[str] = None
    lines: List[BillLineInput]


async def _compute_bill(entity_id: str, lines):
    rates = {r["id"]: r for r in await db.tax_rates.find({"entity_id": entity_id}).to_list(100)}
    accounts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    computed, subtotal, tax_total = [], 0.0, 0.0
    for l in lines:
        if l.account_id not in accounts:
            raise HTTPException(status_code=400, detail="Invalid expense account on a line")
        rate = rates.get(l.tax_rate_id)
        rate_pct = rate["rate_percent"] if rate else 0.0
        net, tax = _line_amounts(l.quantity, l.unit_price, rate_pct)
        subtotal += net
        tax_total += tax
        computed.append({
            "id": str(uuid.uuid4()), "description": l.description, "quantity": l.quantity,
            "unit_price": money(l.unit_price), "account_id": l.account_id,
            "account_code": accounts[l.account_id]["code"], "account_name": accounts[l.account_id]["name"],
            "tax_rate_id": l.tax_rate_id, "tax_rate_percent": rate_pct, "tax_amount": tax,
            "line_total": money(net + tax), "net": net,
            "inventory_item_id": getattr(l, "inventory_item_id", None),
        })
    return computed, money(subtotal), money(tax_total), money(subtotal + tax_total)


async def _post_bill_journal(entity_id: str, bill: dict, user: dict):
    ap = await _account_by_code(entity_id, "2000")   # Accounts Payable
    vat_in = await _account_by_code(entity_id, "1400")  # VAT Input
    if not ap:
        raise HTTPException(status_code=400, detail="Accounts Payable (2000) account missing")
    rate = bill.get("exchange_rate", 1.0) or 1.0
    lines = []
    for l in bill["lines"]:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": l["account_id"], "account_code": l["account_code"],
            "account_name": l["account_name"], "debit": money(l["net"] * rate), "credit": 0.0,
            "description": l["description"], "contact_id": bill["contact_id"], "tracking_category_id": None,
        })
    if bill["tax_total"] > 0 and vat_in:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": vat_in["id"], "account_code": vat_in["code"],
            "account_name": vat_in["name"], "debit": money(bill["tax_total"] * rate), "credit": 0.0,
            "description": f"VAT on {bill['bill_number']}", "contact_id": bill["contact_id"], "tracking_category_id": None,
        })
    lines.append({
        "id": str(uuid.uuid4()), "account_id": ap["id"], "account_code": ap["code"], "account_name": ap["name"],
        "debit": 0.0, "credit": money(bill["total"] * rate), "description": f"Bill {bill['bill_number']}",
        "contact_id": bill["contact_id"], "tracking_category_id": None,
    })
    je_total = money(bill["total"] * rate)
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": bill["issue_date"],
        "reference": bill["bill_number"], "narration": f"Supplier bill {bill['bill_number']}",
        "source_type": "bill", "source_id": bill["id"], "created_by": user["id"],
        "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": je_total, "total_credit": je_total, "lines": lines,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    return je["id"]


@api.get("/entities/{entity_id}/bills")
async def list_bills(entity_id: str, status: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if status and status != "all":
        q["status"] = status
    bills = await db.bills.find(q, {"_id": 0}).to_list(3000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    today = datetime.now(timezone.utc).date().isoformat()
    for b in bills:
        b["contact_name"] = contacts.get(b["contact_id"], {}).get("name", "—")
        b["status_display"] = "overdue" if (b["status"] in ("awaiting", "partial") and b["due_date"] < today) else b["status"]
    bills.sort(key=lambda b: (b["issue_date"], b["bill_number"]), reverse=True)
    return bills


@api.get("/entities/{entity_id}/bills/{bill_id}")
async def get_bill(entity_id: str, bill_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    b = await db.bills.find_one({"id": bill_id, "entity_id": entity_id}, {"_id": 0})
    if not b:
        raise HTTPException(status_code=404, detail="Bill not found")
    b["contact"] = await db.contacts.find_one({"id": b["contact_id"]}, {"_id": 0})
    return b


def _parse_json_block(text):
    if not text:
        return None
    m = re.search(r"\{.*\}", text.strip(), re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _safe_iso_date(v):
    if not v:
        return ""
    s = str(v).strip()[:10]
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return s
    except Exception:
        return ""


_AI_EXTRACT_PROMPT = """Extract the details of this supplier invoice / bill PDF and return ONLY a JSON object (no markdown fences, no prose) with EXACTLY this shape:
{
  "supplier_name": string,
  "supplier_tax_number": string,
  "invoice_number": string,
  "issue_date": "YYYY-MM-DD",
  "due_date": "YYYY-MM-DD",
  "currency": "ZAR" | "USD" | "EUR" | "GBP",
  "line_items": [ {"description": string, "quantity": number, "unit_price": number, "tax_percent": number} ],
  "subtotal": number,
  "tax_total": number,
  "total": number
}
Rules: Use 0 for unknown numbers and "" for unknown strings. quantity defaults to 1. unit_price is the price per unit EXCLUDING tax. tax_percent is the VAT rate on that line (e.g. 15 for 15%, 0 if none). If no due date is present, use the issue date. Dates must be ISO YYYY-MM-DD. Amounts are plain numbers, no currency symbols or thousands separators."""


@api.post("/entities/{entity_id}/bills/ai-extract")
async def ai_extract_bill(entity_id: str, file: UploadFile = File(...), user: dict = Depends(current_user)):
    """Read a supplier-bill PDF with AI and return structured fields
    for the user to review before saving as a DRAFT bill."""
    await require_entity_access(user, entity_id, "bookkeeper")
    is_pdf = (file.content_type or "") == "application/pdf" or (file.filename or "").lower().endswith(".pdf")
    if not is_pdf:
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="PDF too large (max 15MB).")
    try:
        raw = await generate_text(
            _AI_EXTRACT_PROMPT,
            "You extract structured accounting data from invoice PDFs and reply with strict JSON only.",
            file_data=data,
            file_name=file.filename or "bill.pdf",
            mime_type="application/pdf",
        )
    except Exception as e:
        logger.error("AI bill extract failed: %s", e)
        raise HTTPException(status_code=502, detail="Could not read the PDF with AI. Please try again or enter the bill manually.")
    parsed = _parse_json_block(raw)
    if not parsed:
        raise HTTPException(status_code=422, detail="The AI could not extract structured data from this PDF.")
    name = (parsed.get("supplier_name") or "").strip()
    match = None
    if name:
        match = await db.contacts.find_one(
            {"entity_id": entity_id, "type": {"$in": ["supplier", "both"]},
             "name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}, {"_id": 0})
    cur = (parsed.get("currency") or "ZAR").upper()
    if cur not in ("ZAR", "USD", "EUR", "GBP"):
        cur = "ZAR"
    lines = []
    for li in (parsed.get("line_items") or []):
        try:
            qty = float(li.get("quantity") or 1) or 1
        except Exception:
            qty = 1
        try:
            price = float(li.get("unit_price") or 0)
        except Exception:
            price = 0.0
        try:
            txp = float(li.get("tax_percent") or 0)
        except Exception:
            txp = 0.0
        lines.append({"description": str(li.get("description") or "Item"),
                      "quantity": qty, "unit_price": price, "tax_percent": txp})
    if not lines:
        base = 0.0
        try:
            base = float(parsed.get("subtotal") or parsed.get("total") or 0)
        except Exception:
            base = 0.0
        lines = [{"description": str(parsed.get("invoice_number") or "Imported bill"),
                  "quantity": 1, "unit_price": base, "tax_percent": 0}]
    def _num(v):
        try:
            return float(v or 0)
        except Exception:
            return 0.0
    issue = _safe_iso_date(parsed.get("issue_date"))
    return {
        "supplier_name": name, "supplier_tax_number": parsed.get("supplier_tax_number") or "",
        "matched_contact_id": (match or {}).get("id"),
        "matched_contact_name": (match or {}).get("name"),
        "invoice_number": str(parsed.get("invoice_number") or ""),
        "issue_date": issue, "due_date": _safe_iso_date(parsed.get("due_date")) or issue,
        "currency": cur, "lines": lines,
        "subtotal": _num(parsed.get("subtotal")), "tax_total": _num(parsed.get("tax_total")),
        "total": _num(parsed.get("total")),
    }


_RECEIPT_MIMES = {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic", "image/heif", "application/pdf"}


class ExpenseInput(BaseModel):
    date: str
    supplier_name: Optional[str] = ""
    expense_account_id: str
    payment_account_id: str  # bank/cash GL account
    amount: float  # gross (incl. VAT)
    tax_percent: float = 0
    description: Optional[str] = ""
    receipt_key: Optional[str] = None
    receipt_content_type: Optional[str] = None


async def _suggest_expense_account(entity_id: str, text: str):
    accts = await db.chart_of_accounts.find(
        {"entity_id": entity_id, "account_type": "expense"}, {"_id": 0}).to_list(1000)
    t = (text or "").lower()
    for a in accts:
        toks = [w for w in re.split(r"[^a-z]+", a["name"].lower()) if len(w) > 3]
        if any(tok in t for tok in toks):
            return a
    return next((a for a in accts if a["code"] == "6100"), accts[0] if accts else None)


@api.post("/entities/{entity_id}/receipts/ai-extract")
async def ai_extract_receipt(entity_id: str, file: UploadFile = File(...), user: dict = Depends(current_user)):
    """Read a photographed or scanned retail receipt (image or PDF) with AI
    and return structured fields plus a suggested expense account. The user
    then chooses to save it as a DRAFT bill or record it as a quick expense."""
    await require_entity_access(user, entity_id, "bookkeeper")
    ct = (file.content_type or "").lower()
    fn = (file.filename or "").lower()
    if ct not in _RECEIPT_MIMES and not fn.endswith((".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")):
        raise HTTPException(status_code=400, detail="Please upload a photo (JPG/PNG/HEIC) or PDF of the receipt.")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 15MB).")
    if ct not in _RECEIPT_MIMES:
        ct = "application/pdf" if fn.endswith(".pdf") else "image/jpeg"
    suffix = ".pdf" if ct == "application/pdf" else "." + ct.split("/")[-1]
    try:
        raw = await generate_text(
            _AI_EXTRACT_PROMPT,
            "You extract structured data from retail receipts and reply with strict JSON only.",
            file_data=data,
            file_name=file.filename or f"receipt{suffix}",
            mime_type=ct,
        )
    except Exception as e:
        logger.error("AI receipt extract failed: %s", e)
        raise HTTPException(status_code=502, detail="Could not read the receipt with AI. Please try again or enter it manually.")
    parsed = _parse_json_block(raw)
    if not parsed:
        raise HTTPException(status_code=422, detail="The AI could not read this receipt.")
    # Receipt Vault: store the original only after a successful read (avoids orphaned blobs)
    receipt_key = None
    try:
        receipt_key = f"{APP_NAME}/receipts/{entity_id}/{uuid.uuid4()}{suffix}"
        await asyncio.to_thread(put_object, receipt_key, data, ct)
    except Exception as e:
        logger.error("Receipt store failed: %s", e)
        receipt_key = None

    def _num(v):
        try:
            return float(v or 0)
        except Exception:
            return 0.0
    name = (parsed.get("supplier_name") or "").strip()
    lines = []
    for li in (parsed.get("line_items") or []):
        lines.append({"description": str(li.get("description") or "Item"),
                      "quantity": _num(li.get("quantity")) or 1, "unit_price": _num(li.get("unit_price")),
                      "tax_percent": _num(li.get("tax_percent"))})
    desc_text = name + " " + " ".join(li["description"] for li in lines)
    sugg = await _suggest_expense_account(entity_id, desc_text)
    match = None
    if name:
        match = await db.contacts.find_one(
            {"entity_id": entity_id, "type": {"$in": ["supplier", "both"]},
             "name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}, {"_id": 0})
    cur = (parsed.get("currency") or "ZAR").upper()
    if cur not in ("ZAR", "USD", "EUR", "GBP"):
        cur = "ZAR"
    issue = _safe_iso_date(parsed.get("issue_date"))
    return {
        "supplier_name": name, "supplier_tax_number": parsed.get("supplier_tax_number") or "",
        "matched_contact_id": (match or {}).get("id"), "matched_contact_name": (match or {}).get("name"),
        "invoice_number": str(parsed.get("invoice_number") or ""),
        "issue_date": issue, "due_date": _safe_iso_date(parsed.get("due_date")) or issue,
        "currency": cur, "lines": lines or [{"description": name or "Receipt", "quantity": 1, "unit_price": _num(parsed.get("total")), "tax_percent": 0}],
        "subtotal": _num(parsed.get("subtotal")), "tax_total": _num(parsed.get("tax_total")), "total": _num(parsed.get("total")),
        "suggested_expense_account_id": (sugg or {}).get("id"),
        "suggested_expense_account_name": f"{sugg['code']} — {sugg['name']}" if sugg else None,
        "receipt_key": receipt_key, "receipt_content_type": ct if receipt_key else None,
    }


@api.get("/entities/{entity_id}/receipts/file")
async def get_receipt_file(entity_id: str, key: str, user: dict = Depends(current_user)):
    """Serve a stored receipt image/PDF for viewing (Receipt Vault)."""
    await require_entity_access(user, entity_id)
    if not key.startswith(f"{APP_NAME}/receipts/{entity_id}/"):
        raise HTTPException(status_code=400, detail="Invalid receipt key")
    try:
        data, ct = get_object(key)
    except Exception:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return Response(content=data, media_type=ct)


@api.post("/entities/{entity_id}/expenses")
async def create_expense(entity_id: str, body: ExpenseInput, user: dict = Depends(current_user)):
    """Record a quick expense from a receipt as one posted journal entry:
    Dr expense (net) + Dr VAT input (if any), Cr the chosen bank/cash account."""
    await require_entity_access(user, entity_id, "bookkeeper")
    exp = await db.chart_of_accounts.find_one({"id": body.expense_account_id, "entity_id": entity_id})
    pay = await db.chart_of_accounts.find_one({"id": body.payment_account_id, "entity_id": entity_id})
    if not exp or not pay:
        raise HTTPException(status_code=400, detail="Pick a valid expense account and a payment (bank/cash) account.")
    gross = money(body.amount)
    if gross <= 0:
        raise HTTPException(status_code=400, detail="Enter an amount greater than zero.")
    vat_acct = await _account_by_code(entity_id, "1400") if (body.tax_percent and body.tax_percent > 0) else None
    if vat_acct:
        net = money(gross / (1 + body.tax_percent / 100))
        vat = money(gross - net)
        rows = [(exp, net, 0.0), (vat_acct, vat, 0.0), (pay, 0.0, gross)]
    else:
        rows = [(exp, gross, 0.0), (pay, 0.0, gross)]
    desc = (body.description or body.supplier_name or "Expense").strip()
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": _safe_iso_date(body.date) or date.today().isoformat(),
        "reference": await _next_number(entity_id, db.journal_entries, "EXP"),
        "narration": desc, "source_type": "expense", "source_id": None,
        "created_by": user["id"], "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": money(sum(r[1] for r in rows)), "total_credit": money(sum(r[2] for r in rows)),
        "receipt_key": body.receipt_key, "receipt_content_type": body.receipt_content_type,
        "lines": [{"id": str(uuid.uuid4()), "account_id": a["id"], "account_code": a["code"], "account_name": a["name"],
                   "debit": money(d), "credit": money(c), "description": desc, "contact_id": None, "tracking_category_id": None}
                  for (a, d, c) in rows],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one(je)
    await _audit(entity_id, user, "create", "journal_entries", je["id"], je["reference"], f"Expense {desc} {gross}")
    return {"ok": True, "journal_entry_id": je["id"], "reference": je["reference"]}


@api.post("/entities/{entity_id}/bills")
async def create_bill(entity_id: str, body: BillInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one bill line")
    contact = await db.contacts.find_one({"id": body.contact_id, "entity_id": entity_id})
    if not contact:
        raise HTTPException(status_code=400, detail="Invalid supplier")
    computed, subtotal, tax_total, total = await _compute_bill(entity_id, body.lines)
    number = body.bill_number or await _next_number(entity_id, db.bills, "BILL")
    bill = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": body.contact_id,
        "bill_number": number, "issue_date": body.issue_date, "due_date": body.due_date,
        "currency": body.currency, "exchange_rate": (body.exchange_rate if body.currency != "ZAR" and body.exchange_rate > 0 else 1.0), "reference": body.reference or "",
        "order_number": body.order_number or "", "notes": body.notes or "",
        "receipt_key": body.receipt_key, "receipt_content_type": body.receipt_content_type,
        "status": body.status if body.status in ("draft", "awaiting") else "draft",
        "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if bill["status"] == "awaiting":
        bill["journal_entry_id"] = await _post_bill_journal(entity_id, bill, user)
    await db.bills.insert_one({**bill})
    bill.pop("_id", None)
    await _audit(entity_id, user, "create", "bills", bill["id"], bill["bill_number"], f"{bill['status']} · total {bill['total']}")
    return bill


@api.put("/entities/{entity_id}/bills/{bill_id}")
async def update_bill(entity_id: str, bill_id: str, body: BillInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.bills.find_one({"id": bill_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Bill not found")
    if existing["status"] != "draft":
        raise HTTPException(status_code=400, detail="Only draft bills can be edited")
    computed, subtotal, tax_total, total = await _compute_bill(entity_id, body.lines)
    update = {"contact_id": body.contact_id, "issue_date": body.issue_date, "due_date": body.due_date,
              "currency": body.currency, "exchange_rate": (body.exchange_rate if body.currency != "ZAR" and body.exchange_rate > 0 else 1.0),
              "reference": body.reference or "", "lines": computed, "subtotal": subtotal,
              "tax_total": tax_total, "total": total, "status": body.status,
              "order_number": body.order_number or "", "notes": body.notes or ""}
    if body.status == "awaiting":
        update["journal_entry_id"] = await _post_bill_journal(entity_id, {**existing, **update}, user)
    await db.bills.update_one({"id": bill_id}, {"$set": update})
    return await db.bills.find_one({"id": bill_id}, {"_id": 0})


@api.post("/entities/{entity_id}/bills/{bill_id}/approve")
async def approve_bill(entity_id: str, bill_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    b = await db.bills.find_one({"id": bill_id, "entity_id": entity_id})
    if not b:
        raise HTTPException(status_code=404, detail="Bill not found")
    if b["status"] != "draft":
        raise HTTPException(status_code=400, detail="Bill already approved")
    je_id = await _post_bill_journal(entity_id, b, user)
    await db.bills.update_one({"id": bill_id}, {"$set": {"status": "awaiting", "journal_entry_id": je_id}})
    await _audit(entity_id, user, "approve", "bills", bill_id, b["bill_number"], "Approved & posted")
    return {"ok": True}


@api.post("/entities/{entity_id}/bills/{bill_id}/payment")
async def pay_bill(entity_id: str, bill_id: str, body: PaymentInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    b = await db.bills.find_one({"id": bill_id, "entity_id": entity_id})
    if not b:
        raise HTTPException(status_code=404, detail="Bill not found")
    if b["status"] in ("draft", "void"):
        raise HTTPException(status_code=400, detail="Approve the bill before paying it")
    bank = await db.chart_of_accounts.find_one({"id": body.bank_account_id, "entity_id": entity_id})
    ap = await _account_by_code(entity_id, "2000")
    if not bank or not ap:
        raise HTTPException(status_code=400, detail="Invalid bank account")
    outstanding = money(b["total"] - b.get("amount_paid", 0))
    amount = money(body.amount)
    if amount <= 0 or amount > outstanding + 0.001:
        raise HTTPException(status_code=400, detail=f"Payment must be between 0 and {outstanding:,.2f}")
    rate = b.get("exchange_rate", 1.0) or 1.0
    base = money(amount * rate)
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": body.date,
        "reference": await _next_number(entity_id, db.journal_entries, "PMT"),
        "narration": f"Payment for {b['bill_number']}", "source_type": "payment",
        "source_id": b["id"], "created_by": user["id"], "created_by_name": user.get("full_name"),
        "status": "posted", "total_debit": base, "total_credit": base,
        "lines": [
            {"id": str(uuid.uuid4()), "account_id": ap["id"], "account_code": ap["code"], "account_name": ap["name"],
             "debit": base, "credit": 0.0, "description": f"Payment {b['bill_number']}", "contact_id": b["contact_id"], "tracking_category_id": None},
            {"id": str(uuid.uuid4()), "account_id": bank["id"], "account_code": bank["code"], "account_name": bank["name"],
             "debit": 0.0, "credit": base, "description": f"Payment {b['bill_number']}", "contact_id": b["contact_id"], "tracking_category_id": None},
        ],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    await db.payments.insert_one({
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": b["contact_id"], "date": body.date,
        "amount": amount, "currency": b["currency"], "applied_to": b["id"], "bank_account_id": body.bank_account_id,
        "method": body.method, "reference": body.reference, "journal_entry_id": je["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    new_paid = money(b.get("amount_paid", 0) + amount)
    new_status = "paid" if new_paid >= b["total"] - 0.001 else "partial"
    await db.bills.update_one({"id": bill_id}, {"$set": {"amount_paid": new_paid, "status": new_status}})
    await _audit(entity_id, user, "payment", "bills", bill_id, b["bill_number"], f"Paid {amount} → {new_status}")
    return {"ok": True, "amount_paid": new_paid, "status": new_status}


@api.post("/entities/{entity_id}/bills/{bill_id}/void")
async def void_bill(entity_id: str, bill_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    b = await db.bills.find_one({"id": bill_id, "entity_id": entity_id})
    if not b:
        raise HTTPException(status_code=404, detail="Bill not found")
    if money(b.get("amount_paid", 0)) > 0:
        raise HTTPException(status_code=400, detail="Cannot void a bill with recorded payments.")
    await db.bills.update_one({"id": bill_id}, {"$set": {"status": "void"}})
    if b.get("journal_entry_id"):
        await db.journal_entries.update_one({"id": b["journal_entry_id"]}, {"$set": {"status": "void"}})
    await _audit(entity_id, user, "void", "bills", bill_id, b["bill_number"], "Voided bill")
    return {"ok": True}


@api.get("/entities/{entity_id}/bills/{bill_id}/pdf")
async def bill_pdf(entity_id: str, bill_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    bill = await db.bills.find_one({"id": bill_id, "entity_id": entity_id}, {"_id": 0})
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    entity = await _fetch_entity(entity_id)
    contact = await db.contacts.find_one({"id": bill["contact_id"]}, {"_id": 0})
    return _invoice_pdf(entity, contact, bill, kind="bill")


# ------------------------- Financial Reports -------------------------
async def _net_by_account(entity_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None):
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id}, {"_id": 0}).to_list(1000)
    q = {"entity_id": entity_id, "status": "posted"}
    if date_from or date_to:
        q["date"] = {}
        if date_from:
            q["date"]["$gte"] = date_from
        if date_to:
            q["date"]["$lte"] = date_to
    entries = await db.journal_entries.find(q, {"_id": 0}).to_list(30000)
    nets = {}
    for e in entries:
        for l in e["lines"]:
            nets[l["account_id"]] = nets.get(l["account_id"], 0.0) + l["debit"] - l["credit"]
    for a in accounts:
        a["net"] = money(nets.get(a["id"], 0.0))
    return accounts


async def _prior_year_map(entity_id: str):
    """Prior-year figures come from the imported opening-balance trial balance
    (a full prior-year TB). Returns net (debit-credit) per account code + the COA."""
    je = await db.journal_entries.find_one({"entity_id": entity_id, "source_type": "opening_balance"}, {"_id": 0})
    if not je:
        return None
    coa = {a["code"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    m = {}
    for l in je.get("lines", []):
        code = l.get("account_code")
        m[code] = m.get(code, 0.0) + (l.get("debit", 0) - l.get("credit", 0))
    return {"net": m, "coa": coa}


async def _pl_data(entity_id: str, date_from: Optional[str], date_to: Optional[str]):
    accounts = await _net_by_account(entity_id, date_from, date_to)
    py = await _prior_year_map(entity_id)
    pnet = py["net"] if py else {}
    coa = py["coa"] if py else {}
    revenue = [{"code": a["code"], "name": a["name"], "amount": money(-a["net"]), "prior": money(-pnet.get(a["code"], 0.0))} for a in accounts if a["account_type"] == "revenue" and a["net"] != 0]
    expense = [{"code": a["code"], "name": a["name"], "amount": money(a["net"]), "prior": money(pnet.get(a["code"], 0.0))} for a in accounts if a["account_type"] == "expense" and a["net"] != 0]
    revenue.sort(key=lambda x: x["code"])
    expense.sort(key=lambda x: x["code"])
    total_rev = money(sum(r["amount"] for r in revenue))
    total_exp = money(sum(x["amount"] for x in expense))
    out = {"revenue": revenue, "expense": expense, "total_revenue": total_rev,
           "total_expense": total_exp, "net_income": money(total_rev - total_exp), "has_prior": bool(py)}
    if py:
        pr = money(sum(-v for c, v in pnet.items() if coa.get(c, {}).get("account_type") == "revenue"))
        pe = money(sum(v for c, v in pnet.items() if coa.get(c, {}).get("account_type") == "expense"))
        out.update({"prior_total_revenue": pr, "prior_total_expense": pe, "prior_net_income": money(pr - pe)})
    return out


async def _bs_data(entity_id: str, as_of: Optional[str]):
    accounts = await _net_by_account(entity_id, None, as_of)
    py = await _prior_year_map(entity_id)
    pnet = py["net"] if py else {}
    coa = py["coa"] if py else {}
    assets = [{"code": a["code"], "name": a["name"], "amount": money(a["net"]), "prior": money(pnet.get(a["code"], 0.0))} for a in accounts if a["account_type"] == "asset" and a["net"] != 0]
    liabilities = [{"code": a["code"], "name": a["name"], "amount": money(-a["net"]), "prior": money(-pnet.get(a["code"], 0.0))} for a in accounts if a["account_type"] == "liability" and a["net"] != 0]
    equity = [{"code": a["code"], "name": a["name"], "amount": money(-a["net"]), "prior": money(-pnet.get(a["code"], 0.0))} for a in accounts if a["account_type"] == "equity" and a["net"] != 0]
    total_rev = money(sum(-a["net"] for a in accounts if a["account_type"] == "revenue"))
    total_exp = money(sum(a["net"] for a in accounts if a["account_type"] == "expense"))
    net_income = money(total_rev - total_exp)
    for lst in (assets, liabilities, equity):
        lst.sort(key=lambda x: x["code"])
    equity_display = list(equity) + [{"code": "RE", "name": "Current Year Earnings", "amount": net_income, "prior": 0.0}]
    total_assets = money(sum(a["amount"] for a in assets))
    total_liab = money(sum(l["amount"] for l in liabilities))
    total_equity = money(sum(e["amount"] for e in equity) + net_income)
    out = {"assets": assets, "liabilities": liabilities, "equity": equity_display,
           "total_assets": total_assets, "total_liabilities": total_liab, "total_equity": total_equity,
           "balanced": abs(total_assets - (total_liab + total_equity)) < 0.01, "has_prior": bool(py)}
    if py:
        pa = money(sum(v for c, v in pnet.items() if coa.get(c, {}).get("account_type") == "asset"))
        pl = money(sum(-v for c, v in pnet.items() if coa.get(c, {}).get("account_type") == "liability"))
        pe = money(sum(-v for c, v in pnet.items() if coa.get(c, {}).get("account_type") == "equity"))
        out.update({"prior_total_assets": pa, "prior_total_liabilities": pl, "prior_total_equity": pe})
    return out


@api.get("/entities/{entity_id}/reports/profit-loss")
async def profit_loss(entity_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _pl_data(entity_id, date_from, date_to)


@api.get("/entities/{entity_id}/reports/balance-sheet")
async def balance_sheet(entity_id: str, as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _bs_data(entity_id, as_of)


@api.get("/entities/{entity_id}/reports/profit-loss/export")
async def pl_export(entity_id: str, format: str = Query("pdf"), date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    d = await _pl_data(entity_id, date_from, date_to)
    rows = [["REVENUE", ""]]
    rows += [[f"  {r['code']} {r['name']}", f"{r['amount']:,.2f}"] for r in d["revenue"]]
    rows += [["Total Revenue", f"{d['total_revenue']:,.2f}"], ["", ""], ["EXPENSES", ""]]
    rows += [[f"  {x['code']} {x['name']}", f"{x['amount']:,.2f}"] for x in d["expense"]]
    rows += [["Total Expenses", f"{d['total_expense']:,.2f}"], ["", ""], ["NET INCOME", f"{d['net_income']:,.2f}"]]
    sub = f"{entity['name']} · {date_from or 'start'} to {date_to or 'today'}"
    if format == "excel":
        return _excel_response(f"profit_loss_{entity['name']}", ["Account", "Amount (R)"], rows)
    return _pdf_response("Profit & Loss", sub, ["Account", "Amount (R)"], rows, filename=f"profit_loss_{entity['name']}", entity=entity)


@api.get("/entities/{entity_id}/reports/balance-sheet/export")
async def bs_export(entity_id: str, format: str = Query("pdf"), as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    d = await _bs_data(entity_id, as_of)
    rows = [["ASSETS", ""]] + [[f"  {a['code']} {a['name']}", f"{a['amount']:,.2f}"] for a in d["assets"]]
    rows += [["Total Assets", f"{d['total_assets']:,.2f}"], ["", ""], ["LIABILITIES", ""]]
    rows += [[f"  {l['code']} {l['name']}", f"{l['amount']:,.2f}"] for l in d["liabilities"]]
    rows += [["Total Liabilities", f"{d['total_liabilities']:,.2f}"], ["", ""], ["EQUITY", ""]]
    rows += [[f"  {e['code']} {e['name']}", f"{e['amount']:,.2f}"] for e in d["equity"]]
    rows += [["Total Equity", f"{d['total_equity']:,.2f}"], ["", ""], ["Liabilities + Equity", f"{money(d['total_liabilities'] + d['total_equity']):,.2f}"]]
    sub = f"{entity['name']} · As of {as_of or 'today'}"
    if format == "excel":
        return _excel_response(f"balance_sheet_{entity['name']}", ["Line", "Amount (R)"], rows)
    return _pdf_response("Balance Sheet", sub, ["Line", "Amount (R)"], rows, filename=f"balance_sheet_{entity['name']}", entity=entity)


async def _aging(entity_id: str, collection, statuses, as_of: Optional[str]):
    ref_date = datetime.fromisoformat(as_of).date() if as_of else datetime.now(timezone.utc).date()
    docs = await collection.find({"entity_id": entity_id, "status": {"$in": statuses}}, {"_id": 0}).to_list(5000)
    contacts = {c["id"]: c["name"] for c in await db.contacts.find({"entity_id": entity_id}).to_list(5000)}
    agg = {}
    for d in docs:
        outstanding = money(d["total"] - d.get("amount_paid", 0))
        if outstanding <= 0:
            continue
        due = datetime.fromisoformat(d["due_date"]).date()
        days = (ref_date - due).days
        if days <= 0:
            bucket = "current"
        elif days <= 30:
            bucket = "d30"
        elif days <= 60:
            bucket = "d60"
        elif days <= 90:
            bucket = "d90"
        else:
            bucket = "d90plus"
        name = contacts.get(d["contact_id"], "—")
        row = agg.setdefault(name, {"contact_name": name, "current": 0.0, "d30": 0.0, "d60": 0.0, "d90": 0.0, "d90plus": 0.0, "total": 0.0})
        row[bucket] += outstanding
        row["total"] += outstanding
    rows = sorted(agg.values(), key=lambda r: -r["total"])
    for r in rows:
        for k in r:
            if k != "contact_name":
                r[k] = money(r[k])
    totals = {k: money(sum(r[k] for r in rows)) for k in ["current", "d30", "d60", "d90", "d90plus", "total"]}
    return rows, totals


@api.get("/entities/{entity_id}/reports/aged-receivables")
async def aged_receivables(entity_id: str, as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    rows, totals = await _aging(entity_id, db.invoices, ["sent", "partial", "overdue"], as_of)
    return {"rows": rows, "totals": totals}


@api.get("/entities/{entity_id}/reports/aged-payables")
async def aged_payables(entity_id: str, as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    rows, totals = await _aging(entity_id, db.bills, ["awaiting", "partial", "overdue"], as_of)
    return {"rows": rows, "totals": totals}


@api.get("/entities/{entity_id}/reports/aged-receivables/export")
async def ar_export(entity_id: str, format: str = Query("pdf"), as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    rows, totals = await _aging(entity_id, db.invoices, ["sent", "partial", "overdue"], as_of)
    return _aging_export(entity, "Aged Receivables", rows, totals, format, "Customer")


@api.get("/entities/{entity_id}/reports/aged-payables/export")
async def ap_export(entity_id: str, format: str = Query("pdf"), as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    rows, totals = await _aging(entity_id, db.bills, ["awaiting", "partial", "overdue"], as_of)
    return _aging_export(entity, "Aged Payables", rows, totals, format, "Supplier")


def _aging_export(entity, title, rows, totals, format, who):
    headers = [who, "Current", "1-30", "31-60", "61-90", "90+", "Total"]
    body = [[r["contact_name"], f"{r['current']:,.2f}", f"{r['d30']:,.2f}", f"{r['d60']:,.2f}",
             f"{r['d90']:,.2f}", f"{r['d90plus']:,.2f}", f"{r['total']:,.2f}"] for r in rows]
    body.append(["TOTAL", f"{totals['current']:,.2f}", f"{totals['d30']:,.2f}", f"{totals['d60']:,.2f}",
                 f"{totals['d90']:,.2f}", f"{totals['d90plus']:,.2f}", f"{totals['total']:,.2f}"])
    if format == "excel":
        return _excel_response(f"{title.lower().replace(' ', '_')}_{entity['name']}", headers, body)
    return _pdf_response(title, entity["name"], headers, body, filename=f"{title.lower().replace(' ', '_')}_{entity['name']}", entity=entity)


# ------------------------- Group Consolidation -------------------------
async def _subsidiaries():
    subs = await db.entities.find({"entity_type": "subsidiary"}, {"_id": 0}).to_list(100)
    order = {name: i for i, name in enumerate([x["name"] for x in HAPO_ENTITIES])}
    subs.sort(key=lambda e: order.get(e["name"], 99))
    return subs


async def _require_group(user: dict, entity_id: str):
    entity = await _fetch_entity(entity_id)
    if not entity or entity.get("entity_type") != "holding":
        raise HTTPException(status_code=400, detail="Consolidation is only available on the Hapo Group entity")
    await require_entity_access(user, entity_id)  # a role on the group grants aggregated read access
    return entity


@api.get("/entities/{entity_id}/consolidation/summary")
async def consolidation_summary(entity_id: str, as_of: Optional[str] = None, date_from: Optional[str] = None, user: dict = Depends(current_user)):
    await _require_group(user, entity_id)
    subs = await _subsidiaries()
    out = []
    totals = {"total_assets": 0.0, "total_liabilities": 0.0, "total_equity": 0.0, "total_revenue": 0.0, "total_expense": 0.0, "net_income": 0.0}
    for s in subs:
        pl = await _pl_data(s["id"], date_from, as_of)
        bs = await _bs_data(s["id"], as_of)
        row = {"entity_id": s["id"], "name": s["name"], "base_currency": s["base_currency"],
               "total_assets": bs["total_assets"], "total_liabilities": bs["total_liabilities"],
               "total_equity": bs["total_equity"], "total_revenue": pl["total_revenue"],
               "total_expense": pl["total_expense"], "net_income": pl["net_income"]}
        out.append(row)
        for k in totals:
            totals[k] = money(totals[k] + row[k])
    return {"subsidiaries": out, "totals": totals}


async def _consolidated_by_code(as_of, date_from, kind):
    subs = await _subsidiaries()
    sub_ids = [s["id"] for s in subs]
    codes = {}  # code -> {name, type, values{eid:amount}, total}
    for s in subs:
        data = await (_pl_data(s["id"], date_from, as_of) if kind == "pl" else _bs_data(s["id"], as_of))
        if kind == "pl":
            groups = [("revenue", data["revenue"]), ("expense", data["expense"])]
        else:
            groups = [("asset", data["assets"]), ("liability", data["liabilities"]), ("equity", data["equity"])]
        for gtype, items in groups:
            for it in items:
                key = (gtype, it["code"])
                rec = codes.setdefault(key, {"code": it["code"], "name": it["name"], "type": gtype, "values": {i: 0.0 for i in sub_ids}, "total": 0.0})
                rec["values"][s["id"]] = money(rec["values"][s["id"]] + it["amount"])
                rec["total"] = money(rec["total"] + it["amount"])
    rows = sorted(codes.values(), key=lambda r: (r["type"], r["code"]))
    return subs, rows


@api.get("/entities/{entity_id}/consolidation/profit-loss")
async def consolidated_pl(entity_id: str, as_of: Optional[str] = None, date_from: Optional[str] = None, user: dict = Depends(current_user)):
    await _require_group(user, entity_id)
    subs, rows = await _consolidated_by_code(as_of, date_from, "pl")
    revenue = [r for r in rows if r["type"] == "revenue"]
    expense = [r for r in rows if r["type"] == "expense"]
    def col_totals(items):
        return {s["id"]: money(sum(r["values"][s["id"]] for r in items)) for s in subs}
    return {
        "subsidiaries": [{"id": s["id"], "name": s["name"]} for s in subs],
        "revenue": revenue, "expense": expense,
        "revenue_totals": {**col_totals(revenue), "total": money(sum(r["total"] for r in revenue))},
        "expense_totals": {**col_totals(expense), "total": money(sum(r["total"] for r in expense))},
    }


@api.get("/entities/{entity_id}/consolidation/balance-sheet")
async def consolidated_bs(entity_id: str, as_of: Optional[str] = None, user: dict = Depends(current_user)):
    await _require_group(user, entity_id)
    subs, rows = await _consolidated_by_code(as_of, None, "bs")
    def section(t):
        return [r for r in rows if r["type"] == t]
    def col_totals(items):
        return {s["id"]: money(sum(r["values"][s["id"]] for r in items)) for s in subs}
    assets, liab, equity = section("asset"), section("liability"), section("equity")
    return {
        "subsidiaries": [{"id": s["id"], "name": s["name"]} for s in subs],
        "assets": assets, "liabilities": liab, "equity": equity,
        "asset_totals": {**col_totals(assets), "total": money(sum(r["total"] for r in assets))},
        "liability_totals": {**col_totals(liab), "total": money(sum(r["total"] for r in liab))},
        "equity_totals": {**col_totals(equity), "total": money(sum(r["total"] for r in equity))},
    }


# ===========================================================================
# STAGE 3 — Banking & Reconciliation + Stage 6 Cash Flow
# ===========================================================================

class BankAccountInput(BaseModel):
    name: str
    account_number: Optional[str] = ""
    currency: str = "ZAR"
    gl_account_id: str


class BankTxnRow(BaseModel):
    date: str
    description: Optional[str] = ""
    amount: float  # signed: positive = money in, negative = money out
    direction: Optional[str] = None


class BankImportInput(BaseModel):
    rows: List[BankTxnRow]
    statement_name: Optional[str] = ""


class MatchInput(BaseModel):
    journal_entry_id: str


class CategorizeInput(BaseModel):
    account_id: str
    description: Optional[str] = ""


async def _bank_balance(bank_account_id: str) -> float:
    txns = await db.bank_transactions.find({"bank_account_id": bank_account_id}, {"_id": 0}).to_list(20000)
    return money(sum((t["amount"] if t["direction"] == "in" else -t["amount"]) for t in txns))


@api.get("/entities/{entity_id}/bank-accounts")
async def list_bank_accounts(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    accts = await db.bank_accounts.find({"entity_id": entity_id}, {"_id": 0}).to_list(200)
    gl = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    for a in accts:
        a["current_balance"] = await _bank_balance(a["id"])
        a["gl_account_code"] = gl.get(a["gl_account_id"], {}).get("code")
        a["gl_account_name"] = gl.get(a["gl_account_id"], {}).get("name")
        a["unreconciled_count"] = await db.bank_transactions.count_documents({"bank_account_id": a["id"], "status": "unreconciled"})
    accts.sort(key=lambda a: a["name"].lower())
    return accts


@api.post("/entities/{entity_id}/bank-accounts")
async def create_bank_account(entity_id: str, body: BankAccountInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    gl = await db.chart_of_accounts.find_one({"id": body.gl_account_id, "entity_id": entity_id})
    if not gl:
        raise HTTPException(status_code=400, detail="Invalid GL account")
    if (gl.get("account_subtype") or "") not in ("bank", "cash"):
        raise HTTPException(status_code=400, detail="Linked GL account must be a bank or cash account")
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, **body.model_dump(), "current_balance": 0.0,
           "created_at": datetime.now(timezone.utc).isoformat()}
    await db.bank_accounts.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.put("/entities/{entity_id}/bank-accounts/{bank_id}")
async def update_bank_account(entity_id: str, bank_id: str, body: BankAccountInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    r = await db.bank_accounts.update_one({"id": bank_id, "entity_id": entity_id}, {"$set": body.model_dump()})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Bank account not found")
    return await db.bank_accounts.find_one({"id": bank_id}, {"_id": 0})


@api.delete("/entities/{entity_id}/bank-accounts/{bank_id}")
async def delete_bank_account(entity_id: str, bank_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    await db.bank_transactions.delete_many({"bank_account_id": bank_id})
    r = await db.bank_accounts.delete_one({"id": bank_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Bank account not found")
    return {"ok": True}


@api.post("/entities/{entity_id}/bank-accounts/{bank_id}/import")
async def import_bank_transactions(entity_id: str, bank_id: str, body: BankImportInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    ba = await db.bank_accounts.find_one({"id": bank_id, "entity_id": entity_id})
    if not ba:
        raise HTTPException(status_code=404, detail="Bank account not found")
    batch_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    statement_name = (body.statement_name or "").strip() or f"Import {now[:10]}"
    created = 0
    docs = []
    for row in body.rows:
        direction = row.direction or ("in" if row.amount >= 0 else "out")
        amount = money(abs(row.amount))
        if amount == 0:
            continue
        docs.append({
            "id": str(uuid.uuid4()), "bank_account_id": bank_id, "entity_id": entity_id,
            "date": row.date, "description": row.description or "", "amount": amount,
            "direction": direction, "status": "unreconciled", "matched_journal_entry_id": None,
            "import_batch_id": batch_id, "statement_name": statement_name, "created_at": now,
        })
        created += 1
    if docs:
        await db.bank_transactions.insert_many(docs)
    return {"imported": created, "batch_id": batch_id, "statement_name": statement_name}


@api.get("/entities/{entity_id}/bank-accounts/{bank_id}/batches")
async def list_bank_batches(entity_id: str, bank_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    txns = await db.bank_transactions.find({"bank_account_id": bank_id, "entity_id": entity_id}, {"_id": 0}).to_list(50000)
    batches = {}
    for t in txns:
        bid = t.get("import_batch_id") or "legacy"
        b = batches.setdefault(bid, {"batch_id": bid, "statement_name": t.get("statement_name") or "Earlier import",
                                     "count": 0, "reconciled": 0, "date_from": t["date"], "date_to": t["date"],
                                     "imported_at": t.get("created_at", "")})
        b["count"] += 1
        if t.get("status") == "matched":
            b["reconciled"] += 1
        b["date_from"] = min(b["date_from"], t["date"])
        b["date_to"] = max(b["date_to"], t["date"])
    out = sorted(batches.values(), key=lambda x: x["imported_at"], reverse=True)
    return out


@api.delete("/entities/{entity_id}/bank-accounts/{bank_id}/batches/{batch_id}")
async def delete_bank_batch(entity_id: str, bank_id: str, batch_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    q = {"bank_account_id": bank_id, "entity_id": entity_id}
    q["import_batch_id"] = {"$exists": False} if batch_id == "legacy" else batch_id
    txns = await db.bank_transactions.find(q, {"_id": 0}).to_list(50000)
    if not txns:
        raise HTTPException(status_code=404, detail="No transactions found for this statement")
    txn_ids = [t["id"] for t in txns]
    # Remove categorisation journal entries that were created from these bank transactions
    je_removed = await db.journal_entries.delete_many({"entity_id": entity_id, "source_type": "bank", "source_id": {"$in": txn_ids}})
    deleted = await db.bank_transactions.delete_many(q)
    await _audit(entity_id, user, "delete", "bank_transactions", batch_id, "Statement", f"Deleted {deleted.deleted_count} txns · {je_removed.deleted_count} entries")
    return {"ok": True, "deleted": deleted.deleted_count, "entries_removed": je_removed.deleted_count}


_BANK_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
                "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_BANK_DATE_RE = re.compile(r"^(\d{1,2})\s+([A-Za-z]{3})\s+(\d{2,4})$")


def _bank_iso_date(tok: str):
    m = _BANK_DATE_RE.match((tok or "").strip())
    if m:
        d, mon, y = m.groups()
        mo = _BANK_MONTHS.get(mon.lower())
        if mo:
            y = "20" + y if len(y) == 2 else y
            return f"{y}-{mo:02d}-{int(d):02d}"
    return _safe_iso_date(tok)


def _bank_num(s: str):
    try:
        return float((s or "").replace(",", "").replace(" ", "").replace("R", ""))
    except Exception:
        return None


# Header synonyms → column kind (money-out / money-in / running balance)
_HDR_OUT = {"payments", "payment", "debits", "debit", "withdrawals", "fees", "fee"}
_HDR_IN = {"deposits", "deposit", "credits", "credit"}
_HDR_BAL = {"balance"}


def _parse_bank_pdf_text(pdf_bytes: bytes):
    """Deterministically parse a *text-based* bank statement PDF by column
    x-position. Money values are right-aligned, so each numeric token is
    assigned to the column whose header right-edge is closest to it. Returns
    [] when the PDF has no extractable text (scanned) or no recognizable
    column headers, so the caller can fall back to the AI reader."""
    import pymupdf

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    tmp.write(pdf_bytes); tmp.flush(); tmp.close()
    rows = []
    try:
        doc = pymupdf.open(tmp.name)
        anchors = None  # {"out":[x1..], "in":[x1..], "balance":[x1..], "desc_x0":float}
        for page in doc:
            words = page.get_text("words")
            # group words into visual rows by y-centre
            lines = {}
            for w in words:
                yc = round((w[1] + w[3]) / 2)
                placed = False
                for k in list(lines.keys()):
                    if abs(k - yc) <= 3:
                        lines[k].append(w); placed = True; break
                if not placed:
                    lines[yc] = [w]
            ordered = [sorted(lines[k], key=lambda w: w[0]) for k in sorted(lines.keys())]
            # (re)detect the header row on this page: the single line containing
            # 'balance' plus a money-in/out header (avoids matching keywords that
            # appear inside transaction descriptions, e.g. "IMMEDIATE PAYMENT").
            for ws in ordered:
                low = {w[4].lower().strip() for w in ws}
                if "balance" in low and (low & _HDR_IN) and (low & _HDR_OUT):
                    det = {"out": [], "in": [], "balance": [], "date_x0": None, "desc_x0": None}
                    for w in ws:
                        lw = w[4].lower().strip()
                        if lw in _HDR_OUT:
                            det["out"].append(w[2])
                        elif lw in _HDR_IN:
                            det["in"].append(w[2])
                        elif lw in _HDR_BAL:
                            det["balance"].append(w[2])
                        elif lw == "date" and det["date_x0"] is None:
                            det["date_x0"] = w[0]
                        elif lw in ("description", "details", "narration") and det["desc_x0"] is None:
                            det["desc_x0"] = w[0]
                    if det["in"] and det["out"] and det["balance"]:
                        anchors = det
                    break
            if not anchors:
                continue
            desc_x0 = anchors.get("desc_x0") or 90
            all_money = anchors["out"] + anchors["in"] + anchors["balance"]
            money_left = min(all_money) - 70

            def classify(x1):
                best, bestd = None, 1e9
                for kind in ("out", "in", "balance"):
                    for ax in anchors[kind]:
                        if abs(x1 - ax) < bestd:
                            bestd, best = abs(x1 - ax), kind
                return best if bestd < 22 else None

            current = None
            for k in sorted(lines.keys()):
                ws = sorted(lines[k], key=lambda w: w[0])
                date_toks = [w[4] for w in ws if w[0] < desc_x0 - 3]
                date = _bank_iso_date(" ".join(date_toks[:3])) if date_toks else None
                desc_toks = [w[4] for w in ws if desc_x0 - 3 <= w[0] < money_left]
                amt, direction = None, None
                for w in ws:
                    if w[0] >= money_left and any(c.isdigit() for c in w[4]) and "." in w[4]:
                        kind = classify(w[2])
                        if kind in ("out", "in"):
                            v = _bank_num(w[4])
                            if v is not None and v != 0:
                                amt, direction = abs(v), kind
                if date and amt is not None:
                    current = {"date": date, "description": " ".join(desc_toks).strip(),
                               "amount": round(amt, 2), "direction": direction}
                    rows.append(current)
                elif current and desc_toks and not date:
                    current["description"] = (current["description"] + " " + " ".join(desc_toks)).strip()
        doc.close()
    except Exception as e:
        logger.error("Deterministic bank PDF parse failed: %s", e)
        rows = []
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass
    return rows


_BANK_STMT_PROMPT = """This PDF is a bank statement. Extract EVERY transaction row and return ONLY a JSON object:
{ "rows": [ {"date": "YYYY-MM-DD", "description": string, "amount": number, "direction": "in" | "out"} ] }
Rules: The statement has columns like Date, Description, Payments, Deposits, Bank fees, Balance. A value in Deposits is money IN (direction "in"); a value in Payments or Bank fees is money OUT (direction "out"). Set amount to the POSITIVE transaction value (never the running Balance). Combine a payment and its bank fee into separate rows if both appear. Convert dates like "09 Mar 26" to ISO 2026-03-09. SKIP any opening-balance / closing-balance / brought-forward summary lines that have no payment or deposit value. Amounts are plain numbers with no symbols, signs or thousands separators."""


async def _run_bank_extract(job_id: str, pdf_bytes: bytes):
    # Fast path: text-based PDFs are parsed deterministically by column position
    # (accurate money-in/out allocation, no AI latency). Falls back to AI
    # only for scanned/image statements with no extractable text.
    try:
        det_rows = await asyncio.to_thread(_parse_bank_pdf_text, pdf_bytes)
    except Exception:
        det_rows = []
    if det_rows:
        await db.extract_jobs.update_one({"id": job_id}, {"$set": {"status": "done", "rows": det_rows, "count": len(det_rows)}})
        return
    try:
        raw = await generate_text(
            _BANK_STMT_PROMPT,
            "You extract bank-statement transactions from PDFs and reply with strict JSON only.",
            file_data=pdf_bytes,
            file_name="bank-statement.pdf",
            mime_type="application/pdf",
        )
        parsed = _parse_json_block(raw)
        if not parsed:
            await db.extract_jobs.update_one({"id": job_id}, {"$set": {"status": "error", "error": "The AI could not extract transactions from this PDF."}})
            return
        rows = []
        for r in (parsed.get("rows") or []):
            d = _safe_iso_date(r.get("date"))
            try:
                amt = float(r.get("amount") or 0)
            except Exception:
                amt = 0.0
            if not d or amt == 0:
                continue
            direction = (r.get("direction") or "").lower()
            if direction not in ("in", "out"):
                direction = "out"
            rows.append({"date": d, "description": str(r.get("description") or ""), "amount": round(abs(amt), 2), "direction": direction})
        await db.extract_jobs.update_one({"id": job_id}, {"$set": {"status": "done", "rows": rows, "count": len(rows)}})
    except Exception as e:
        logger.error("AI bank statement extract failed: %s", e)
        await db.extract_jobs.update_one({"id": job_id}, {"$set": {"status": "error", "error": "Could not read the statement with AI. Please try again or import a CSV."}})


@api.post("/entities/{entity_id}/bank-accounts/{bank_id}/ai-extract")
async def ai_extract_bank_statement(entity_id: str, bank_id: str, file: UploadFile = File(...), user: dict = Depends(current_user)):
    """Start a background job to read a bank-statement PDF with AI (statements
    can be many pages, so this runs async — poll the status endpoint for results)."""
    await require_entity_access(user, entity_id, "bookkeeper")
    ba = await db.bank_accounts.find_one({"id": bank_id, "entity_id": entity_id})
    if not ba:
        raise HTTPException(status_code=404, detail="Bank account not found")
    is_pdf = (file.content_type or "") == "application/pdf" or (file.filename or "").lower().endswith(".pdf")
    if not is_pdf:
        raise HTTPException(status_code=400, detail="Please upload a PDF bank statement.")
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="PDF too large (max 20MB).")
    job_id = str(uuid.uuid4())
    await db.extract_jobs.insert_one({
        "id": job_id, "entity_id": entity_id, "bank_id": bank_id, "type": "bank_statement",
        "status": "processing", "statement_name": file.filename or "Statement",
        "rows": [], "count": 0, "error": None, "created_at": datetime.now(timezone.utc).isoformat(),
    })
    asyncio.create_task(_run_bank_extract(job_id, data))
    return {"job_id": job_id, "status": "processing", "statement_name": file.filename or "Statement"}


@api.get("/entities/{entity_id}/bank-accounts/{bank_id}/ai-extract/{job_id}")
async def bank_extract_status(entity_id: str, bank_id: str, job_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    job = await db.extract_jobs.find_one({"id": job_id, "entity_id": entity_id}, {"_id": 0})
    if not job:
        raise HTTPException(status_code=404, detail="Extraction job not found")
    return job


# ===========================================================================
# Admin: reset / wipe company (transactional) data
# ===========================================================================
RESET_CATEGORIES = {
    "sales": ["invoices", "quotes", "sales_orders"],
    "purchases": ["bills", "purchase_orders"],
    "bank_reconciliation": ["bank_transactions"],  # + bank journal entries handled below
    "opening_balances": [],  # opening-balance journal entries handled below
    "journal_entries": ["journal_entries"],
    "inventory": ["inventory_items", "stock_movements"],
    "fixed_assets": ["fixed_assets"],
    "projects": ["projects", "time_entries", "project_costs"],
    "recurring": ["recurring_invoices", "recurring_bills"],
    "audit": ["audit_log"],
}


class ResetDataInput(BaseModel):
    categories: List[str]
    confirm_name: str


@api.post("/entities/{entity_id}/reset-data")
async def reset_entity_data(entity_id: str, body: ResetDataInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    entity = await db.entities.find_one({"id": entity_id})
    if not entity:
        raise HTTPException(status_code=404, detail="Entity not found")
    if (body.confirm_name or "").strip() != entity.get("name"):
        raise HTTPException(status_code=400, detail="Type the exact company name to confirm the reset.")
    result = {}
    for cat in body.categories:
        if cat not in RESET_CATEGORIES:
            continue
        for coll_name in RESET_CATEGORIES[cat]:
            r = await db[coll_name].delete_many({"entity_id": entity_id})
            result[coll_name] = result.get(coll_name, 0) + r.deleted_count
        if cat == "bank_reconciliation":
            r = await db.journal_entries.delete_many({"entity_id": entity_id, "source_type": "bank"})
            result["bank_journal_entries"] = r.deleted_count
        if cat == "opening_balances":
            r = await db.journal_entries.delete_many({"entity_id": entity_id, "source_type": "opening_balance"})
            result["opening_balance_entries"] = r.deleted_count
        if cat == "journal_entries":
            # keep opening balances unless that category is also selected
            keep = "opening_balances" not in body.categories
            if keep:
                await db.journal_entries.delete_many({"entity_id": entity_id, "source_type": {"$ne": "opening_balance"}})
    await _audit(entity_id, user, "reset", "entities", entity_id, entity.get("name"), f"Wiped: {', '.join(body.categories)}")
    logger.warning("DATA RESET on entity %s by %s: %s", entity_id, user.get("email"), result)
    return {"ok": True, "deleted": result}


_CAT_STOP = {"the", "and", "for", "payment", "payments", "from", "card", "purchase", "cheque",
             "pos", "debit", "credit", "order", "ref", "fee", "fees", "immediate", "real", "time",
             "transfer", "eft", "declined", "insuff", "funds", "www", "com", "zaf", "usa"}


def _desc_tokens(desc):
    toks = [w for w in re.split(r"[^a-z0-9]+", (desc or "").lower())
            if len(w) > 3 and w not in _CAT_STOP and not w.isdigit()]
    return toks[:6]


async def _record_category_memory(entity_id, description, account_id, direction):
    for tok in set(_desc_tokens(description)):
        await db.category_memory.update_one(
            {"entity_id": entity_id, "token": tok, "direction": direction, "account_id": account_id},
            {"$inc": {"count": 1}, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
            upsert=True)


async def _learned_account(entity_id, description, direction):
    toks = _desc_tokens(description)
    if not toks:
        return None
    rows = await db.category_memory.find(
        {"entity_id": entity_id, "direction": direction, "token": {"$in": toks}}, {"_id": 0}).to_list(500)
    if not rows:
        return None
    tally = {}
    for r in rows:
        tally[r["account_id"]] = tally.get(r["account_id"], 0) + r.get("count", 1)
    best = max(tally, key=tally.get)
    return await db.chart_of_accounts.find_one({"id": best, "entity_id": entity_id}, {"_id": 0})


def _best_bank_match(txn, candidates, used_ids):
    """Pick the single best ledger entry that reconciles this bank txn.
    Requires an exact amount match; ranks by reference appearing in the
    description, then by date proximity."""
    desc = (txn.get("description") or "").lower()
    amt = txn.get("amount", 0)
    direction = txn.get("direction")
    tdate = txn.get("date", "")

    def daydiff(d):
        try:
            return abs((datetime.fromisoformat(d) - datetime.fromisoformat(tdate)).days)
        except Exception:
            return 9999

    best, best_score = None, None
    for c in candidates:
        if c["id"] in used_ids:
            continue
        val = c["debit"] if direction == "in" else c["credit"]
        if abs(val - amt) >= 0.01:
            continue
        ref = (c.get("reference") or "").lower()
        ref_hit = 1 if ref and ref in desc else 0
        dd = daydiff(c["date"])
        score = (ref_hit, -dd)
        if best_score is None or score > best_score:
            best, best_score = c, score
    if not best:
        return None
    return {"journal_entry_id": best["id"], "reference": best.get("reference"),
            "date": best.get("date"), "narration": best.get("narration"),
            "source_type": best.get("source_type")}


@api.get("/entities/{entity_id}/bank-accounts/{bank_id}/transactions")
async def list_bank_transactions(entity_id: str, bank_id: str, status: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"bank_account_id": bank_id, "entity_id": entity_id}
    if status and status != "all":
        q["status"] = status
    txns = await db.bank_transactions.find(q, {"_id": 0}).to_list(20000)
    je_map = {}
    matched_ids = [t["matched_journal_entry_id"] for t in txns if t.get("matched_journal_entry_id")]
    if matched_ids:
        for je in await db.journal_entries.find({"id": {"$in": matched_ids}}, {"_id": 0}).to_list(20000):
            je_map[je["id"]] = je.get("reference")
    rules = await db.bank_rules.find({"entity_id": entity_id}, {"_id": 0}).to_list(500)
    r_accts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    # Learned categories: preload token→account tallies once (fast, no AI)
    mem = {}
    for mr in await db.category_memory.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000):
        mem.setdefault((mr["direction"], mr["token"]), {})[mr["account_id"]] = mr.get("count", 1)

    def learned_acct_id(desc, direction):
        tally = {}
        for tk in _desc_tokens(desc):
            for aid, c in mem.get((direction, tk), {}).items():
                tally[aid] = tally.get(aid, 0) + c
        return max(tally, key=tally.get) if tally else None

    # ---- Auto-reconcile: build match candidates for this bank's GL account ----
    ba = await db.bank_accounts.find_one({"id": bank_id, "entity_id": entity_id})
    gl_id = ba["gl_account_id"] if ba else None
    candidates, used_ids = [], set()
    if gl_id:
        used = await db.bank_transactions.find(
            {"bank_account_id": bank_id, "matched_journal_entry_id": {"$ne": None}},
            {"matched_journal_entry_id": 1}).to_list(20000)
        used_ids = {u["matched_journal_entry_id"] for u in used}
        for e in await db.journal_entries.find(
                {"entity_id": entity_id, "status": "posted", "lines.account_id": gl_id}, {"_id": 0}).to_list(20000):
            line = next((l for l in e["lines"] if l["account_id"] == gl_id), None)
            if not line:
                continue
            candidates.append({"id": e["id"], "date": e.get("date", ""), "reference": e.get("reference"),
                               "narration": e.get("narration"), "source_type": e.get("source_type"),
                               "debit": line.get("debit", 0), "credit": line.get("credit", 0)})
    for t in txns:
        t["matched_reference"] = je_map.get(t.get("matched_journal_entry_id"))
        rule = _rule_suggestion(rules, t)
        if rule and rule["account_id"] in r_accts:
            a = r_accts[rule["account_id"]]
            t["suggested_account_id"] = a["id"]
            t["suggested_account_name"] = f"{a['code']} — {a['name']}"
        else:
            laid = learned_acct_id(t.get("description"), t["direction"]) if t.get("status") != "matched" else None
            if laid and laid in r_accts:
                a = r_accts[laid]
                t["suggested_account_id"] = a["id"]
                t["suggested_account_name"] = f"{a['code']} — {a['name']} (learned)"
            else:
                t["suggested_account_id"] = None
                t["suggested_account_name"] = None
        t["suggested_match"] = None
        if t.get("status") != "matched":
            t["suggested_match"] = _best_bank_match(t, candidates, used_ids)
    txns.sort(key=lambda t: t["date"], reverse=True)
    return txns


@api.get("/entities/{entity_id}/bank-transactions/{txn_id}/suggestions")
async def match_suggestions(entity_id: str, txn_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    txn = await db.bank_transactions.find_one({"id": txn_id, "entity_id": entity_id})
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    ba = await db.bank_accounts.find_one({"id": txn["bank_account_id"]})
    gl_id = ba["gl_account_id"]
    used = await db.bank_transactions.find({"bank_account_id": ba["id"], "matched_journal_entry_id": {"$ne": None}}, {"matched_journal_entry_id": 1}).to_list(20000)
    used_ids = {u["matched_journal_entry_id"] for u in used}
    entries = await db.journal_entries.find({"entity_id": entity_id, "status": "posted", "lines.account_id": gl_id}, {"_id": 0}).to_list(20000)
    out = []
    for e in entries:
        if e["id"] in used_ids:
            continue
        for l in e["lines"]:
            if l["account_id"] != gl_id:
                continue
            val = l["debit"] if txn["direction"] == "in" else l["credit"]
            if abs(val - txn["amount"]) < 0.01:
                out.append({"journal_entry_id": e["id"], "reference": e.get("reference"), "date": e["date"],
                            "narration": e.get("narration"), "source_type": e.get("source_type"), "amount": txn["amount"]})
                break
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


@api.post("/entities/{entity_id}/bank-transactions/{txn_id}/match")
async def match_transaction(entity_id: str, txn_id: str, body: MatchInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    txn = await db.bank_transactions.find_one({"id": txn_id, "entity_id": entity_id})
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    je = await db.journal_entries.find_one({"id": body.journal_entry_id, "entity_id": entity_id})
    if not je:
        raise HTTPException(status_code=400, detail="Invalid journal entry")
    ba = await db.bank_accounts.find_one({"id": txn["bank_account_id"]})
    gl_id = ba["gl_account_id"]
    line = next((l for l in je["lines"] if l["account_id"] == gl_id), None)
    if not line:
        raise HTTPException(status_code=400, detail="That entry does not affect this bank account")
    val = line["debit"] if txn["direction"] == "in" else line["credit"]
    if abs(val - txn["amount"]) >= 0.01:
        raise HTTPException(status_code=400, detail="Entry amount does not match this transaction")
    dup = await db.bank_transactions.find_one({"bank_account_id": ba["id"], "matched_journal_entry_id": body.journal_entry_id, "id": {"$ne": txn_id}})
    if dup:
        raise HTTPException(status_code=400, detail="That entry is already matched to another transaction")
    await db.bank_transactions.update_one({"id": txn_id}, {"$set": {"status": "matched", "matched_journal_entry_id": body.journal_entry_id}})
    return {"ok": True}


@api.post("/entities/{entity_id}/bank-transactions/{txn_id}/unmatch")
async def unmatch_transaction(entity_id: str, txn_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    await db.bank_transactions.update_one({"id": txn_id, "entity_id": entity_id}, {"$set": {"status": "unreconciled", "matched_journal_entry_id": None}})
    return {"ok": True}


@api.post("/entities/{entity_id}/bank-accounts/{bank_id}/reconcile-all")
async def reconcile_all(entity_id: str, bank_id: str, user: dict = Depends(current_user)):
    """One-click: auto-match every unreconciled transaction that has a confident
    (exact-amount) ledger match, respecting one-match-per-entry."""
    await require_entity_access(user, entity_id, "bookkeeper")
    ba = await db.bank_accounts.find_one({"id": bank_id, "entity_id": entity_id})
    if not ba:
        raise HTTPException(status_code=404, detail="Bank account not found")
    gl_id = ba["gl_account_id"]
    used = await db.bank_transactions.find(
        {"bank_account_id": bank_id, "matched_journal_entry_id": {"$ne": None}},
        {"matched_journal_entry_id": 1}).to_list(20000)
    used_ids = {u["matched_journal_entry_id"] for u in used}
    candidates = []
    for e in await db.journal_entries.find(
            {"entity_id": entity_id, "status": "posted", "lines.account_id": gl_id}, {"_id": 0}).to_list(20000):
        line = next((l for l in e["lines"] if l["account_id"] == gl_id), None)
        if line:
            candidates.append({"id": e["id"], "date": e.get("date", ""), "reference": e.get("reference"),
                               "narration": e.get("narration"), "source_type": e.get("source_type"),
                               "debit": line.get("debit", 0), "credit": line.get("credit", 0)})
    txns = await db.bank_transactions.find(
        {"bank_account_id": bank_id, "entity_id": entity_id, "status": {"$ne": "matched"}}, {"_id": 0}).to_list(20000)
    txns.sort(key=lambda t: t["date"])
    matched = 0
    for t in txns:
        m = _best_bank_match(t, candidates, used_ids)
        if m:
            await db.bank_transactions.update_one(
                {"id": t["id"]}, {"$set": {"status": "matched", "matched_journal_entry_id": m["journal_entry_id"]}})
            used_ids.add(m["journal_entry_id"])
            matched += 1
    return {"matched": matched}


@api.post("/entities/{entity_id}/bank-transactions/{txn_id}/ai-categorize")
async def ai_categorize_transaction(entity_id: str, txn_id: str, user: dict = Depends(current_user)):
    """Smart Categorise: ask AI to pick the best expense/income account for a
    bank transaction that has no matching invoice or bill."""
    await require_entity_access(user, entity_id)
    txn = await db.bank_transactions.find_one({"id": txn_id, "entity_id": entity_id})
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    # Learned first: if we've categorised similar descriptions before, reuse it instantly (no AI)
    learned = await _learned_account(entity_id, txn.get("description"), txn["direction"])
    if learned:
        return {"account_id": learned["id"], "account_code": learned["code"], "account_name": learned["name"],
                "label": f"{learned['code']} — {learned['name']}", "source": "memory"}
    kind = "expense" if txn["direction"] == "out" else "revenue"
    accts = await db.chart_of_accounts.find(
        {"entity_id": entity_id, "account_type": kind}, {"_id": 0}).to_list(1000)
    if not accts:
        raise HTTPException(status_code=404, detail="No suitable accounts found")
    coa_str = "\n".join(f"{a['code']} {a['name']}" for a in accts)
    flow = "money OUT (an expense/payment)" if txn["direction"] == "out" else "money IN (income/revenue)"
    prompt = (f"A South African bank transaction reads: \"{txn.get('description') or ''}\" for R{txn['amount']}. "
              f"It is {flow}. Choose the single best-matching account from this list and reply with ONLY its numeric code.\n{coa_str}")
    try:
        raw = await generate_text(
            prompt,
            "You are a bookkeeping assistant. Reply with a single account code only.",
            json_mode=False,
        )
    except Exception as e:
        logger.error("AI categorise failed: %s", e)
        raise HTTPException(status_code=502, detail="Could not get an AI suggestion. Please pick an account manually.")
    m = re.search(r"\d{3,5}", raw or "")
    acct = next((a for a in accts if a["code"] == m.group(0)), None) if m else None
    if not acct:
        acct = accts[0]
    return {"account_id": acct["id"], "account_code": acct["code"], "account_name": acct["name"],
            "label": f"{acct['code']} — {acct['name']}", "source": "ai"}


@api.post("/entities/{entity_id}/bank-transactions/{txn_id}/categorize")
async def categorize_transaction(entity_id: str, txn_id: str, body: CategorizeInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    txn = await db.bank_transactions.find_one({"id": txn_id, "entity_id": entity_id})
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    ba = await db.bank_accounts.find_one({"id": txn["bank_account_id"]})
    bank_gl = await db.chart_of_accounts.find_one({"id": ba["gl_account_id"], "entity_id": entity_id})
    contra = await db.chart_of_accounts.find_one({"id": body.account_id, "entity_id": entity_id})
    if not contra or not bank_gl:
        raise HTTPException(status_code=400, detail="Invalid category account")
    amount = money(txn["amount"])
    desc = body.description or txn["description"] or "Bank transaction"
    if txn["direction"] == "in":
        lines = [(bank_gl, amount, 0.0), (contra, 0.0, amount)]
    else:
        lines = [(contra, amount, 0.0), (bank_gl, 0.0, amount)]
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": txn["date"],
        "reference": await _next_number(entity_id, db.journal_entries, "BNK"),
        "narration": desc, "source_type": "bank", "source_id": txn["id"],
        "created_by": user["id"], "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": amount, "total_credit": amount,
        "lines": [{"id": str(uuid.uuid4()), "account_id": a["id"], "account_code": a["code"], "account_name": a["name"],
                   "debit": d, "credit": c, "description": desc, "contact_id": None, "tracking_category_id": None} for (a, d, c) in lines],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    await db.bank_transactions.update_one({"id": txn_id}, {"$set": {"status": "matched", "matched_journal_entry_id": je["id"]}})
    await _record_category_memory(entity_id, txn.get("description"), body.account_id, txn["direction"])
    return {"ok": True, "journal_entry_id": je["id"]}


# ------------------------- Cash Flow Statement -------------------------
def _classify_activity(account):
    t = account.get("account_type")
    sub = (account.get("account_subtype") or "").lower()
    name = (account.get("name") or "").lower()
    if t in ("revenue", "expense"):
        return "operating"
    if t == "asset":
        return "investing" if "fixed" in sub else "operating"
    if t == "liability":
        if "non_current" in sub or "loan" in name:
            return "financing"
        return "operating"
    if t == "equity":
        return "financing"
    return "operating"


async def _cash_flow(entity_id: str, date_from: Optional[str], date_to: Optional[str]):
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id}, {"_id": 0}).to_list(1000)
    acc = {a["id"]: a for a in accounts}
    cash_ids = {a["id"] for a in accounts if (a.get("account_subtype") or "") in ("bank", "cash")}

    async def cash_net(dfrom, dto):
        q = {"entity_id": entity_id, "status": "posted"}
        if dfrom or dto:
            q["date"] = {}
            if dfrom:
                q["date"]["$gte"] = dfrom
            if dto:
                q["date"]["$lte"] = dto
        entries = await db.journal_entries.find(q, {"_id": 0}).to_list(30000)
        return entries

    opening = 0.0
    if date_from:
        for e in await cash_net(None, None):
            if e["date"] < date_from:
                for l in e["lines"]:
                    if l["account_id"] in cash_ids:
                        opening += l["debit"] - l["credit"]
    opening = money(opening)

    buckets = {"operating": {}, "investing": {}, "financing": {}}
    period = await cash_net(date_from, date_to)
    for e in period:
        touches_cash = any(l["account_id"] in cash_ids for l in e["lines"])
        if not touches_cash:
            continue
        for l in e["lines"]:
            if l["account_id"] in cash_ids:
                continue
            a = acc.get(l["account_id"])
            if not a:
                continue
            activity = _classify_activity(a)
            amt = l["credit"] - l["debit"]
            b = buckets[activity].setdefault(a["code"], {"code": a["code"], "name": a["name"], "amount": 0.0})
            b["amount"] = money(b["amount"] + amt)

    def section(key):
        items = [v for v in buckets[key].values() if v["amount"] != 0]
        items.sort(key=lambda x: x["code"])
        return items, money(sum(v["amount"] for v in items))

    op_items, op_total = section("operating")
    inv_items, inv_total = section("investing")
    fin_items, fin_total = section("financing")
    net_change = money(op_total + inv_total + fin_total)
    return {
        "opening": opening, "closing": money(opening + net_change), "net_change": net_change,
        "operating": {"items": op_items, "total": op_total},
        "investing": {"items": inv_items, "total": inv_total},
        "financing": {"items": fin_items, "total": fin_total},
    }


@api.get("/entities/{entity_id}/reports/cash-flow")
async def cash_flow(entity_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _cash_flow(entity_id, date_from, date_to)


@api.get("/entities/{entity_id}/reports/cash-flow/export")
async def cash_flow_export(entity_id: str, format: str = Query("pdf"), date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    d = await _cash_flow(entity_id, date_from, date_to)
    rows = [["Opening Cash", f"{d['opening']:,.2f}"], ["", ""]]
    for key, label in [("operating", "OPERATING ACTIVITIES"), ("investing", "INVESTING ACTIVITIES"), ("financing", "FINANCING ACTIVITIES")]:
        rows.append([label, ""])
        rows += [[f"  {i['code']} {i['name']}", f"{i['amount']:,.2f}"] for i in d[key]["items"]]
        rows.append([f"Net {label.title()}", f"{d[key]['total']:,.2f}"])
        rows.append(["", ""])
    rows += [["NET CHANGE IN CASH", f"{d['net_change']:,.2f}"], ["Closing Cash", f"{d['closing']:,.2f}"]]
    sub = f"{entity['name']} · {date_from or 'start'} to {date_to or 'today'}"
    if format == "excel":
        return _excel_response(f"cash_flow_{entity['name']}", ["Line", "Amount (R)"], rows)
    return _pdf_response("Cash Flow Statement", sub, ["Line", "Amount (R)"], rows, filename=f"cash_flow_{entity['name']}", entity=entity)


@api.get("/entities/{entity_id}/consolidation/cash-flow")
async def consolidated_cash_flow(entity_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await _require_group(user, entity_id)
    subs = await _subsidiaries()
    out = []
    totals = {"operating": 0.0, "investing": 0.0, "financing": 0.0, "net_change": 0.0, "opening": 0.0, "closing": 0.0}
    for s in subs:
        d = await _cash_flow(s["id"], date_from, date_to)
        row = {"entity_id": s["id"], "name": s["name"], "operating": d["operating"]["total"],
               "investing": d["investing"]["total"], "financing": d["financing"]["total"],
               "net_change": d["net_change"], "opening": d["opening"], "closing": d["closing"]}
        out.append(row)
        for k in totals:
            totals[k] = money(totals[k] + row[k])
    return {"subsidiaries": out, "totals": totals}


# ------------------------- Bank Feed Rules -------------------------
def _rule_suggestion(rules, txn):
    desc = (txn.get("description") or "").lower()
    if not desc:
        return None
    for r in rules:
        mt = (r.get("match_text") or "").lower().strip()
        if not mt:
            continue
        if mt in desc and r.get("direction", "any") in ("any", txn["direction"]):
            return r
    return None


class BankRuleInput(BaseModel):
    match_text: str
    direction: str = "any"  # in/out/any
    account_id: str


@api.get("/entities/{entity_id}/bank-rules")
async def list_bank_rules(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    rules = await db.bank_rules.find({"entity_id": entity_id}, {"_id": 0}).to_list(500)
    accts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    for r in rules:
        a = accts.get(r["account_id"])
        r["account_code"] = a["code"] if a else None
        r["account_name"] = a["name"] if a else None
    rules.sort(key=lambda r: (r.get("match_text") or "").lower())
    return rules


@api.post("/entities/{entity_id}/bank-rules")
async def create_bank_rule(entity_id: str, body: BankRuleInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    if not body.match_text.strip():
        raise HTTPException(status_code=400, detail="Rule keyword is required")
    if body.direction not in ("any", "in", "out"):
        raise HTTPException(status_code=400, detail="Invalid direction")
    acct = await db.chart_of_accounts.find_one({"id": body.account_id, "entity_id": entity_id})
    if not acct:
        raise HTTPException(status_code=400, detail="Invalid category account")
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, "match_text": body.match_text.strip(),
           "direction": body.direction, "account_id": body.account_id,
           "created_at": datetime.now(timezone.utc).isoformat()}
    await db.bank_rules.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.delete("/entities/{entity_id}/bank-rules/{rule_id}")
async def delete_bank_rule(entity_id: str, rule_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    r = await db.bank_rules.delete_one({"id": rule_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Rule not found")
    return {"ok": True}


# ------------------------- Recurring Invoices -------------------------
class RecurringLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str
    tax_rate_id: Optional[str] = None


class RecurringInvoiceInput(BaseModel):
    contact_id: str
    lines: List[RecurringLineInput]
    frequency: str = "monthly"
    start_date: str
    due_days: int = 30
    end_date: Optional[str] = None
    reference: Optional[str] = ""
    status: str = "active"  # active/paused


def _add_month(iso_date: str) -> str:
    y, m, d = map(int, iso_date.split("-"))
    m += 1
    if m > 12:
        m = 1
        y += 1
    d = min(d, calendar.monthrange(y, m)[1])
    return f"{y:04d}-{m:02d}-{d:02d}"


def _plus_days_iso(iso_date: str, days: int) -> str:
    y, m, d = map(int, iso_date.split("-"))
    return (date(y, m, d) + timedelta(days=days)).isoformat()


async def _generate_recurring_invoice(rec: dict, run_date: str, user_id: str, user_name: str):
    lines = [InvoiceLineInput(**{k: l.get(k) for k in ("description", "quantity", "unit_price", "account_id", "tax_rate_id")}) for l in rec["lines"]]
    computed, subtotal, tax_total, total = await _compute_invoice(rec["entity_id"], lines)
    number = await _next_number(rec["entity_id"], db.invoices, "INV")
    invoice = {
        "id": str(uuid.uuid4()), "entity_id": rec["entity_id"], "contact_id": rec["contact_id"],
        "invoice_number": number, "issue_date": run_date, "due_date": _plus_days_iso(run_date, rec.get("due_days", 30)),
        "currency": "ZAR", "exchange_rate": 1.0, "reference": rec.get("reference", ""),
        "status": "sent", "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None, "recurring_id": rec["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    invoice["journal_entry_id"] = await _post_invoice_journal(rec["entity_id"], invoice, {"id": user_id, "full_name": user_name})
    await db.invoices.insert_one({**invoice})
    invoice.pop("_id", None)
    return invoice


def _record_job_failure(failures, item, exc):
    failures["failure_count"] += 1
    if len(failures["failures"]) < 100:
        failures["failures"].append({
            "item": str(item)[:120],
            "error": f"{type(exc).__name__}: {str(exc)[:300]}",
        })


def _cron_run_id(request, job_name):
    webhook_id = request.headers.get("x-webhook-id", "").strip()
    if not webhook_id:
        return f"{job_name}:manual:{uuid.uuid4().hex}"
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,200}", webhook_id):
        raise HTTPException(status_code=400, detail="Invalid webhook run ID")
    return webhook_id


async def _run_due_recurring(as_of=None):
    today = (as_of or datetime.now(timezone.utc)).date().isoformat()
    recs = await db.recurring_invoices.find({"status": "active"}, {"_id": 0}).to_list(5000)
    generated = 0
    failures = {"failure_count": 0, "failures": []}
    for rec in recs:
        guard = 0
        while rec["next_run_date"] <= today and (not rec.get("end_date") or rec["next_run_date"] <= rec["end_date"]) and guard < 60:
            run_date = rec["next_run_date"]
            try:
                await _generate_recurring_invoice(rec, run_date, "system", "Recurring Scheduler")
            except Exception as e:
                logger.error("Recurring generation failed for %s: %s", rec.get("id"), e)
                _record_job_failure(failures, rec.get("id"), e)
                break
            nxt = _add_month(run_date)
            await db.recurring_invoices.update_one({"id": rec["id"]}, {"$set": {"next_run_date": nxt, "last_run_date": run_date}})
            rec["next_run_date"] = nxt
            generated += 1
            guard += 1
    logger.info("Recurring run generated %d invoices", generated)
    return {"generated": generated, **failures}


async def _recurring_with_meta(entity_id: str):
    recs = await db.recurring_invoices.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    rates = {
        r["id"]: r.get("rate_percent", 0)
        for r in await db.tax_rates.find({"entity_id": entity_id}).to_list(100)
    }
    for r in recs:
        r["contact_name"] = contacts.get(r["contact_id"], {}).get("name", "—")
        r["total"] = _document_total(r["lines"], rates)
    recs.sort(key=lambda r: r.get("next_run_date", ""), reverse=False)
    return recs


@api.get("/entities/{entity_id}/recurring-invoices")
async def list_recurring_invoices(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _recurring_with_meta(entity_id)


@api.post("/entities/{entity_id}/recurring-invoices")
async def create_recurring_invoice(entity_id: str, body: RecurringInvoiceInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one line")
    contact = await db.contacts.find_one({"id": body.contact_id, "entity_id": entity_id})
    if not contact:
        raise HTTPException(status_code=400, detail="Invalid customer")
    # validate lines compute cleanly
    await _compute_invoice(entity_id, [InvoiceLineInput(**l.model_dump()) for l in body.lines])
    doc = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": body.contact_id,
        "lines": [l.model_dump() for l in body.lines], "frequency": "monthly",
        "start_date": body.start_date, "next_run_date": body.start_date, "due_days": body.due_days,
        "end_date": body.end_date or None, "reference": body.reference or "",
        "status": body.status if body.status in ("active", "paused") else "active",
        "last_run_date": None, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.recurring_invoices.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.put("/entities/{entity_id}/recurring-invoices/{rec_id}")
async def update_recurring_invoice(entity_id: str, rec_id: str, body: RecurringInvoiceInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.recurring_invoices.find_one({"id": rec_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Recurring invoice not found")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one line")
    await _compute_invoice(entity_id, [InvoiceLineInput(**l.model_dump()) for l in body.lines])
    update = {
        "contact_id": body.contact_id, "lines": [l.model_dump() for l in body.lines],
        "start_date": body.start_date, "due_days": body.due_days, "end_date": body.end_date or None,
        "reference": body.reference or "", "status": body.status if body.status in ("active", "paused") else "active",
    }
    # keep next_run_date but never let it fall before start_date
    if existing.get("next_run_date", body.start_date) < body.start_date:
        update["next_run_date"] = body.start_date
    await db.recurring_invoices.update_one({"id": rec_id}, {"$set": update})
    return await db.recurring_invoices.find_one({"id": rec_id}, {"_id": 0})


@api.delete("/entities/{entity_id}/recurring-invoices/{rec_id}")
async def delete_recurring_invoice(entity_id: str, rec_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    r = await db.recurring_invoices.delete_one({"id": rec_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Recurring invoice not found")
    return {"ok": True}


@api.post("/entities/{entity_id}/recurring-invoices/{rec_id}/run-now")
async def run_recurring_now(entity_id: str, rec_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    rec = await db.recurring_invoices.find_one({"id": rec_id, "entity_id": entity_id}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="Recurring invoice not found")
    run_date = rec.get("next_run_date") or datetime.now(timezone.utc).date().isoformat()
    inv = await _generate_recurring_invoice(rec, run_date, user["id"], user.get("full_name"))
    await db.recurring_invoices.update_one({"id": rec_id}, {"$set": {"next_run_date": _add_month(run_date), "last_run_date": run_date}})
    return {"ok": True, "invoice_number": inv["invoice_number"], "invoice_id": inv["id"]}


@api.post("/cron/recurring-invoices")
async def cron_recurring_invoices(request: Request, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    job = "recurring-invoices"
    scheduled_for = latest_due_slot(scheduled_jobs.schedules[job], datetime.now(timezone.utc))
    queued = await scheduled_jobs.enqueue(job, _cron_run_id(request, job), scheduled_for)
    return {"ok": True, "queued": queued}


# ------------------------- VAT201 Summary Report -------------------------
async def _vat_summary(entity_id: str, month: str):
    y, m = map(int, month.split("-"))
    date_from = f"{y:04d}-{m:02d}-01"
    date_to = f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"
    # Output side: sales invoices issued in the period (exclude drafts & voids)
    invs = await db.invoices.find(
        {"entity_id": entity_id, "issue_date": {"$gte": date_from, "$lte": date_to},
         "status": {"$nin": ["draft", "void"]}}, {"_id": 0}).to_list(20000)
    std_supplies = zero_supplies = output_vat = 0.0
    for inv in invs:
        for l in inv["lines"]:
            if (l.get("tax_rate_percent") or 0) > 0:
                std_supplies += l["net"]
                output_vat += l.get("tax_amount", 0)
            else:
                zero_supplies += l["net"]
    # Input side: supplier bills dated in the period (exclude drafts & voids)
    bills = await db.bills.find(
        {"entity_id": entity_id, "issue_date": {"$gte": date_from, "$lte": date_to},
         "status": {"$nin": ["draft", "void"]}}, {"_id": 0}).to_list(20000)
    input_vat = purchases_ex = 0.0
    for b in bills:
        input_vat += b.get("tax_total", 0)
        purchases_ex += b.get("subtotal", 0)
    std_supplies, zero_supplies, output_vat = money(std_supplies), money(zero_supplies), money(output_vat)
    input_vat, purchases_ex = money(input_vat), money(purchases_ex)
    total_supplies = money(std_supplies + zero_supplies)
    return {
        "month": month, "date_from": date_from, "date_to": date_to,
        "standard_rated_supplies": std_supplies, "zero_rated_supplies": zero_supplies,
        "total_supplies": total_supplies, "output_vat": output_vat,
        "input_vat": input_vat, "purchases_ex_vat": purchases_ex,
        "net_vat": money(output_vat - input_vat),
        # backward-compatible keys
        "sales_ex_vat": total_supplies,
    }


@api.get("/entities/{entity_id}/reports/vat-summary")
async def vat_summary(entity_id: str, month: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    return await _vat_summary(entity_id, month)


@api.get("/entities/{entity_id}/reports/vat-summary/export")
async def vat_summary_export(entity_id: str, format: str = Query("pdf"), month: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    entity = await _fetch_entity(entity_id)
    d = await _vat_summary(entity_id, month)
    rows = [
        ["OUTPUT TAX", ""],
        ["1  Standard-rated supplies (excl. VAT)", f"{d['standard_rated_supplies']:,.2f}"],
        ["2  Zero-rated supplies", f"{d['zero_rated_supplies']:,.2f}"],
        ["4  Output VAT (15%)", f"{d['output_vat']:,.2f}"],
        ["", ""],
        ["INPUT TAX", ""],
        ["14 Purchases (excl. VAT)", f"{d['purchases_ex_vat']:,.2f}"],
        ["15 Input VAT", f"{d['input_vat']:,.2f}"],
        ["", ""],
        ["20 NET VAT payable / (refundable)", f"{d['net_vat']:,.2f}"],
    ]
    sub = f"{entity['name']} · VAT201 · period {d['date_from']} to {d['date_to']}"
    if format == "excel":
        return _excel_response(f"vat201_{entity['name']}_{month}", ["VAT201 Field", "Amount (R)"], rows)
    return _pdf_response("VAT201 Return", sub, ["VAT201 Field", "Amount (R)"], rows, filename=f"vat201_{entity['name']}_{month}", entity=entity)


# ------------------------- Recurring Bills -------------------------
class RecurringBillLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str
    tax_rate_id: Optional[str] = None


class RecurringBillInput(BaseModel):
    contact_id: str
    lines: List[RecurringBillLineInput]
    frequency: str = "monthly"
    start_date: str
    due_days: int = 30
    end_date: Optional[str] = None
    reference: Optional[str] = ""
    status: str = "active"


async def _generate_recurring_bill(rec: dict, run_date: str, user_id: str, user_name: str):
    lines = [BillLineInput(**{k: l.get(k) for k in ("description", "quantity", "unit_price", "account_id", "tax_rate_id")}) for l in rec["lines"]]
    computed, subtotal, tax_total, total = await _compute_bill(rec["entity_id"], lines)
    number = await _next_number(rec["entity_id"], db.bills, "BILL")
    bill = {
        "id": str(uuid.uuid4()), "entity_id": rec["entity_id"], "contact_id": rec["contact_id"],
        "bill_number": number, "issue_date": run_date, "due_date": _plus_days_iso(run_date, rec.get("due_days", 30)),
        "currency": "ZAR", "exchange_rate": 1.0, "reference": rec.get("reference", ""),
        "status": "awaiting", "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None, "recurring_id": rec["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    bill["journal_entry_id"] = await _post_bill_journal(rec["entity_id"], bill, {"id": user_id, "full_name": user_name})
    await db.bills.insert_one({**bill})
    bill.pop("_id", None)
    return bill


async def _run_due_recurring_bills(as_of=None):
    today = (as_of or datetime.now(timezone.utc)).date().isoformat()
    recs = await db.recurring_bills.find({"status": "active"}, {"_id": 0}).to_list(5000)
    generated = 0
    failures = {"failure_count": 0, "failures": []}
    for rec in recs:
        guard = 0
        while rec["next_run_date"] <= today and (not rec.get("end_date") or rec["next_run_date"] <= rec["end_date"]) and guard < 60:
            run_date = rec["next_run_date"]
            try:
                await _generate_recurring_bill(rec, run_date, "system", "Recurring Scheduler")
            except Exception as e:
                logger.error("Recurring bill generation failed for %s: %s", rec.get("id"), e)
                _record_job_failure(failures, rec.get("id"), e)
                break
            nxt = _add_month(run_date)
            await db.recurring_bills.update_one({"id": rec["id"]}, {"$set": {"next_run_date": nxt, "last_run_date": run_date}})
            rec["next_run_date"] = nxt
            generated += 1
            guard += 1
    logger.info("Recurring bills run generated %d bills", generated)
    return {"generated": generated, **failures}


async def _recurring_bills_with_meta(entity_id: str):
    recs = await db.recurring_bills.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    rates = {
        r["id"]: r.get("rate_percent", 0)
        for r in await db.tax_rates.find({"entity_id": entity_id}).to_list(100)
    }
    for r in recs:
        r["contact_name"] = contacts.get(r["contact_id"], {}).get("name", "—")
        r["total"] = _document_total(r["lines"], rates)
    recs.sort(key=lambda r: r.get("next_run_date", ""))
    return recs


@api.get("/entities/{entity_id}/recurring-bills")
async def list_recurring_bills(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _recurring_bills_with_meta(entity_id)


@api.post("/entities/{entity_id}/recurring-bills")
async def create_recurring_bill(entity_id: str, body: RecurringBillInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one line")
    contact = await db.contacts.find_one({"id": body.contact_id, "entity_id": entity_id})
    if not contact:
        raise HTTPException(status_code=400, detail="Invalid supplier")
    await _compute_bill(entity_id, [BillLineInput(**l.model_dump()) for l in body.lines])
    doc = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": body.contact_id,
        "lines": [l.model_dump() for l in body.lines], "frequency": "monthly",
        "start_date": body.start_date, "next_run_date": body.start_date, "due_days": body.due_days,
        "end_date": body.end_date or None, "reference": body.reference or "",
        "status": body.status if body.status in ("active", "paused") else "active",
        "last_run_date": None, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.recurring_bills.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.put("/entities/{entity_id}/recurring-bills/{rec_id}")
async def update_recurring_bill(entity_id: str, rec_id: str, body: RecurringBillInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.recurring_bills.find_one({"id": rec_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Recurring bill not found")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one line")
    await _compute_bill(entity_id, [BillLineInput(**l.model_dump()) for l in body.lines])
    update = {
        "contact_id": body.contact_id, "lines": [l.model_dump() for l in body.lines],
        "start_date": body.start_date, "due_days": body.due_days, "end_date": body.end_date or None,
        "reference": body.reference or "", "status": body.status if body.status in ("active", "paused") else "active",
    }
    if existing.get("next_run_date", body.start_date) < body.start_date:
        update["next_run_date"] = body.start_date
    await db.recurring_bills.update_one({"id": rec_id}, {"$set": update})
    return await db.recurring_bills.find_one({"id": rec_id}, {"_id": 0})


@api.delete("/entities/{entity_id}/recurring-bills/{rec_id}")
async def delete_recurring_bill(entity_id: str, rec_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    r = await db.recurring_bills.delete_one({"id": rec_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Recurring bill not found")
    return {"ok": True}


@api.post("/entities/{entity_id}/recurring-bills/{rec_id}/run-now")
async def run_recurring_bill_now(entity_id: str, rec_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    rec = await db.recurring_bills.find_one({"id": rec_id, "entity_id": entity_id}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="Recurring bill not found")
    run_date = rec.get("next_run_date") or datetime.now(timezone.utc).date().isoformat()
    bill = await _generate_recurring_bill(rec, run_date, user["id"], user.get("full_name"))
    await db.recurring_bills.update_one({"id": rec_id}, {"$set": {"next_run_date": _add_month(run_date), "last_run_date": run_date}})
    return {"ok": True, "bill_number": bill["bill_number"], "bill_id": bill["id"]}


@api.post("/cron/recurring-bills")
async def cron_recurring_bills(request: Request, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    job = "recurring-bills"
    scheduled_for = latest_due_slot(scheduled_jobs.schedules[job], datetime.now(timezone.utc))
    queued = await scheduled_jobs.enqueue(job, _cron_run_id(request, job), scheduled_for)
    return {"ok": True, "queued": queued}


# ------------------------- Quotes -------------------------
class QuoteLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str
    tax_rate_id: Optional[str] = None
    product_id: Optional[str] = None


class QuoteInput(BaseModel):
    contact_id: str
    quote_number: Optional[str] = ""
    issue_date: str
    expiry_date: str
    reference: Optional[str] = ""
    status: str = "draft"  # draft/sent
    lines: List[QuoteLineInput]


@api.get("/entities/{entity_id}/quotes")
async def list_quotes(entity_id: str, status: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if status and status != "all":
        q["status"] = status
    quotes = await db.quotes.find(q, {"_id": 0}).to_list(3000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    today = datetime.now(timezone.utc).date().isoformat()
    for qt in quotes:
        qt["contact_name"] = contacts.get(qt["contact_id"], {}).get("name", "—")
        qt["status_display"] = "expired" if (qt["status"] == "sent" and qt.get("expiry_date", today) < today) else qt["status"]
    quotes.sort(key=lambda x: (x["issue_date"], x["quote_number"]), reverse=True)
    return quotes


@api.get("/entities/{entity_id}/quotes/{quote_id}")
async def get_quote(entity_id: str, quote_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    qt = await db.quotes.find_one({"id": quote_id, "entity_id": entity_id}, {"_id": 0})
    if not qt:
        raise HTTPException(status_code=404, detail="Quote not found")
    qt["contact"] = await db.contacts.find_one({"id": qt["contact_id"]}, {"_id": 0})
    return qt


@api.post("/entities/{entity_id}/quotes")
async def create_quote(entity_id: str, body: QuoteInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one quote line")
    contact = await db.contacts.find_one({"id": body.contact_id, "entity_id": entity_id})
    if not contact:
        raise HTTPException(status_code=400, detail="Invalid customer")
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, [InvoiceLineInput(**l.model_dump()) for l in body.lines])
    number = body.quote_number or await _next_number(entity_id, db.quotes, "QUO")
    qt = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": body.contact_id,
        "quote_number": number, "issue_date": body.issue_date, "expiry_date": body.expiry_date,
        "due_date": body.expiry_date, "reference": body.reference or "",
        "status": body.status if body.status in ("draft", "sent") else "draft",
        "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "invoice_id": None, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.quotes.insert_one({**qt})
    qt.pop("_id", None)
    return qt


@api.put("/entities/{entity_id}/quotes/{quote_id}")
async def update_quote(entity_id: str, quote_id: str, body: QuoteInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.quotes.find_one({"id": quote_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Quote not found")
    if existing["status"] not in ("draft", "sent"):
        raise HTTPException(status_code=400, detail="Only draft or sent quotes can be edited")
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, [InvoiceLineInput(**l.model_dump()) for l in body.lines])
    update = {"contact_id": body.contact_id, "issue_date": body.issue_date, "expiry_date": body.expiry_date,
              "due_date": body.expiry_date, "reference": body.reference or "", "lines": computed,
              "subtotal": subtotal, "tax_total": tax_total, "total": total, "status": body.status}
    await db.quotes.update_one({"id": quote_id}, {"$set": update})
    return await db.quotes.find_one({"id": quote_id}, {"_id": 0})


async def _set_quote_status(entity_id, quote_id, from_statuses, to_status, user):
    qt = await db.quotes.find_one({"id": quote_id, "entity_id": entity_id})
    if not qt:
        raise HTTPException(status_code=404, detail="Quote not found")
    if qt["status"] not in from_statuses:
        raise HTTPException(status_code=400, detail=f"Quote cannot move to {to_status} from {qt['status']}")
    await db.quotes.update_one({"id": quote_id}, {"$set": {"status": to_status}})
    await _audit(entity_id, user, to_status, "quotes", quote_id, qt["quote_number"], f"Quote → {to_status}")
    return qt


@api.post("/entities/{entity_id}/quotes/{quote_id}/send")
async def send_quote(entity_id: str, quote_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    await _set_quote_status(entity_id, quote_id, ("draft",), "sent", user)
    return {"ok": True}


@api.post("/entities/{entity_id}/quotes/{quote_id}/accept")
async def accept_quote(entity_id: str, quote_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    await _set_quote_status(entity_id, quote_id, ("draft", "sent"), "accepted", user)
    return {"ok": True}


@api.post("/entities/{entity_id}/quotes/{quote_id}/decline")
async def decline_quote(entity_id: str, quote_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    await _set_quote_status(entity_id, quote_id, ("draft", "sent"), "declined", user)
    return {"ok": True}


@api.post("/entities/{entity_id}/quotes/{quote_id}/convert")
async def convert_quote(entity_id: str, quote_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    qt = await db.quotes.find_one({"id": quote_id, "entity_id": entity_id})
    if not qt:
        raise HTTPException(status_code=404, detail="Quote not found")
    if qt["status"] != "accepted":
        raise HTTPException(status_code=400, detail="Only accepted quotes can be converted to an invoice")
    if qt.get("invoice_id"):
        raise HTTPException(status_code=400, detail="Quote already converted")
    line_inputs = [InvoiceLineInput(description=l["description"], quantity=l["quantity"], unit_price=l["unit_price"],
                                    account_id=l["account_id"], tax_rate_id=l.get("tax_rate_id")) for l in qt["lines"]]
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, line_inputs)
    number = await _next_number(entity_id, db.invoices, "INV")
    today = datetime.now(timezone.utc).date().isoformat()
    inv = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": qt["contact_id"],
        "invoice_number": number, "issue_date": today, "due_date": _plus_days_iso(today, 30),
        "currency": "ZAR", "exchange_rate": 1.0, "reference": qt.get("reference", "") or f"From {qt['quote_number']}",
        "status": "draft", "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None, "quote_id": qt["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.invoices.insert_one({**inv})
    await db.quotes.update_one({"id": quote_id}, {"$set": {"status": "invoiced", "invoice_id": inv["id"]}})
    await _audit(entity_id, user, "convert", "quotes", quote_id, qt["quote_number"], f"Converted → invoice {number}")
    return {"ok": True, "invoice_id": inv["id"], "invoice_number": number}


@api.delete("/entities/{entity_id}/quotes/{quote_id}")
async def delete_quote(entity_id: str, quote_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    r = await db.quotes.delete_one({"id": quote_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Quote not found")
    return {"ok": True}


@api.get("/entities/{entity_id}/quotes/{quote_id}/pdf")
async def quote_pdf(entity_id: str, quote_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    qt = await db.quotes.find_one({"id": quote_id, "entity_id": entity_id}, {"_id": 0})
    if not qt:
        raise HTTPException(status_code=404, detail="Quote not found")
    entity = await _fetch_entity(entity_id)
    contact = await db.contacts.find_one({"id": qt["contact_id"]}, {"_id": 0})
    return _invoice_pdf(entity, contact, qt, kind="quote")


# ------------------------- Fixed Assets -------------------------
class FixedAssetInput(BaseModel):
    name: str
    asset_account_id: str
    cost: float
    useful_life_months: int = 0
    depreciation_start_date: str
    salvage_value: float = 0
    reference: Optional[str] = ""
    method: str = "straight_line"  # straight_line / reducing_balance
    annual_rate: float = 0  # % per year, used for reducing_balance


async def _post_depreciation(entity_id, asset, period_date, amount, user_id, user_name):
    dep_exp = await _account_by_code(entity_id, "6700")
    acc_dep = await _account_by_code(entity_id, "1590")
    if not dep_exp or not acc_dep:
        raise HTTPException(status_code=400, detail="Depreciation (6700) or Accumulated Depreciation (1590) account missing")
    existing = await db.journal_entries.find_one({
        "entity_id": entity_id,
        "source_type": "depreciation",
        "source_id": asset["id"],
        "date": period_date,
    }, {"_id": 0, "id": 1})
    if existing:
        return existing["id"]
    amount = money(amount)
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": period_date,
        "reference": await _next_number(entity_id, db.journal_entries, "DEP"),
        "narration": f"Depreciation — {asset['name']}", "source_type": "depreciation", "source_id": asset["id"],
        "created_by": user_id, "created_by_name": user_name, "status": "posted",
        "total_debit": amount, "total_credit": amount,
        "lines": [
            {"id": str(uuid.uuid4()), "account_id": dep_exp["id"], "account_code": dep_exp["code"], "account_name": dep_exp["name"],
             "debit": amount, "credit": 0.0, "description": f"Depreciation {asset['name']}", "contact_id": None, "tracking_category_id": None},
            {"id": str(uuid.uuid4()), "account_id": acc_dep["id"], "account_code": acc_dep["code"], "account_name": acc_dep["name"],
             "debit": 0.0, "credit": amount, "description": f"Depreciation {asset['name']}", "contact_id": None, "tracking_category_id": None},
        ],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    return je["id"]


async def _depreciate_one(entity_id, asset, user_id, user_name):
    remaining = money(asset["depreciable_base"] - asset["accumulated_depreciation"])
    if remaining <= 0.005:
        await db.fixed_assets.update_one({"id": asset["id"]}, {"$set": {"status": "fully_depreciated"}})
        return None
    if asset.get("method") == "reducing_balance":
        book_value = money(asset["cost"] - asset["accumulated_depreciation"])
        amt = money(book_value * (asset.get("annual_rate", 0) / 100.0) / 12.0)
    else:
        amt = asset["monthly_amount"]
    amt = money(min(amt, remaining))
    if amt <= 0.005:
        await db.fixed_assets.update_one({"id": asset["id"]}, {"$set": {"status": "fully_depreciated"}})
        return None
    period = asset["next_depreciation_date"]
    await _post_depreciation(entity_id, asset, period, amt, user_id, user_name)
    new_acc = money(asset["accumulated_depreciation"] + amt)
    status = "fully_depreciated" if new_acc >= asset["depreciable_base"] - 0.005 else "active"
    nxt = _add_month(period)
    await db.fixed_assets.update_one({"id": asset["id"]}, {"$set": {
        "accumulated_depreciation": new_acc, "next_depreciation_date": nxt,
        "last_depreciation_date": period, "status": status}})
    asset["accumulated_depreciation"] = new_acc
    asset["next_depreciation_date"] = nxt
    asset["status"] = status
    return amt


async def _run_due_depreciation(as_of=None):
    today = (as_of or datetime.now(timezone.utc)).date().isoformat()
    assets = await db.fixed_assets.find({"status": "active"}, {"_id": 0}).to_list(5000)
    posted = 0
    failures = {"failure_count": 0, "failures": []}
    for a in assets:
        guard = 0
        while a["status"] == "active" and a["next_depreciation_date"] <= today and guard < 120:
            try:
                r = await _depreciate_one(a["entity_id"], a, "system", "Depreciation Scheduler")
            except Exception as e:
                logger.error("Depreciation failed for %s: %s", a.get("id"), e)
                _record_job_failure(failures, a.get("id"), e)
                break
            if r is None:
                break
            posted += 1
            guard += 1
    logger.info("Depreciation run posted %d entries", posted)
    return {"posted": posted, **failures}


async def _assets_with_meta(entity_id):
    assets = await db.fixed_assets.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    accts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    for a in assets:
        ga = accts.get(a["asset_account_id"])
        a["asset_account_name"] = f"{ga['code']} — {ga['name']}" if ga else "—"
        a["book_value"] = money(a["cost"] - a["accumulated_depreciation"])
    assets.sort(key=lambda a: a.get("created_at", ""), reverse=True)
    return assets


@api.get("/entities/{entity_id}/fixed-assets")
async def list_fixed_assets(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _assets_with_meta(entity_id)


@api.post("/entities/{entity_id}/fixed-assets")
async def create_fixed_asset(entity_id: str, body: FixedAssetInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    method = body.method if body.method in ("straight_line", "reducing_balance") else "straight_line"
    if body.cost <= 0:
        raise HTTPException(status_code=400, detail="Cost must be greater than zero")
    if method == "straight_line" and body.useful_life_months <= 0:
        raise HTTPException(status_code=400, detail="Useful life (months) must be greater than zero")
    if method == "reducing_balance" and body.annual_rate <= 0:
        raise HTTPException(status_code=400, detail="Annual depreciation rate must be greater than zero")
    acct = await db.chart_of_accounts.find_one({"id": body.asset_account_id, "entity_id": entity_id})
    if not acct or (acct.get("account_subtype") or "") != "fixed_asset":
        raise HTTPException(status_code=400, detail="Asset account must be a fixed-asset account")
    depreciable_base = money(body.cost - body.salvage_value)
    monthly = money(depreciable_base / body.useful_life_months) if method == "straight_line" else 0.0
    doc = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "name": body.name,
        "asset_account_id": body.asset_account_id, "cost": money(body.cost),
        "salvage_value": money(body.salvage_value), "useful_life_months": body.useful_life_months,
        "method": method, "annual_rate": money(body.annual_rate),
        "depreciation_start_date": body.depreciation_start_date, "reference": body.reference or "",
        "depreciable_base": depreciable_base, "monthly_amount": monthly,
        "accumulated_depreciation": 0.0, "next_depreciation_date": body.depreciation_start_date,
        "last_depreciation_date": None, "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.fixed_assets.insert_one({**doc})
    doc.pop("_id", None)
    await _audit(entity_id, user, "create", "fixed_assets", doc["id"], body.name, f"Cost {money(body.cost)} · {method}")
    return doc


@api.delete("/entities/{entity_id}/fixed-assets/{asset_id}")
async def delete_fixed_asset(entity_id: str, asset_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    r = await db.fixed_assets.delete_one({"id": asset_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"ok": True}


@api.post("/entities/{entity_id}/fixed-assets/{asset_id}/run-depreciation")
async def run_asset_depreciation(entity_id: str, asset_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    a = await db.fixed_assets.find_one({"id": asset_id, "entity_id": entity_id}, {"_id": 0})
    if not a:
        raise HTTPException(status_code=404, detail="Asset not found")
    if a["status"] != "active":
        raise HTTPException(status_code=400, detail="Asset is fully depreciated or disposed")
    amt = await _depreciate_one(entity_id, a, user["id"], user.get("full_name"))
    if amt is None:
        return {"ok": True, "posted": 0}
    return {"ok": True, "posted": amt, "next_depreciation_date": a["next_depreciation_date"]}


@api.post("/cron/asset-depreciation")
async def cron_asset_depreciation(request: Request, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    job = "asset-depreciation"
    scheduled_for = latest_due_slot(scheduled_jobs.schedules[job], datetime.now(timezone.utc))
    queued = await scheduled_jobs.enqueue(job, _cron_run_id(request, job), scheduled_for)
    return {"ok": True, "queued": queued}


# ------------------------- Historical Invoice Import -------------------------
class InvoiceImportRow(BaseModel):
    invoice_number: str
    customer: str
    issue_date: str
    due_date: Optional[str] = ""
    description: Optional[str] = ""
    quantity: float = 1
    unit_price: float = 0
    account_code: Optional[str] = ""
    tax_percent: Optional[float] = 0
    status: Optional[str] = "sent"  # draft/sent


class InvoiceImportInput(BaseModel):
    rows: List[InvoiceImportRow]


@api.post("/entities/{entity_id}/invoices/import")
async def import_invoices(entity_id: str, body: InvoiceImportInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    accounts = {a["code"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    rates = await db.tax_rates.find({"entity_id": entity_id}).to_list(100)
    contacts = await db.contacts.find({"entity_id": entity_id}).to_list(5000)
    contact_by_name = {c["name"].strip().lower(): c for c in contacts}

    def rate_for(pct):
        pct = pct or 0
        for r in rates:
            if abs(r["rate_percent"] - pct) < 0.001:
                return r["id"]
        return None

    # group rows by invoice_number
    groups = {}
    order = []
    for row in body.rows:
        key = row.invoice_number.strip()
        if not key:
            continue
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)

    imported, errors = 0, []
    for num in order:
        rows = groups[num]
        head = rows[0]
        try:
            existing = await db.invoices.find_one({"entity_id": entity_id, "invoice_number": num})
            if existing:
                errors.append({"invoice_number": num, "error": "Invoice number already exists"})
                continue
            cname = head.customer.strip()
            contact = contact_by_name.get(cname.lower())
            if not contact:
                contact = {"id": str(uuid.uuid4()), "entity_id": entity_id, "name": cname, "type": "customer",
                           "email": "", "phone": "", "billing_address": "", "tax_number": "", "default_currency": "ZAR",
                           "created_at": datetime.now(timezone.utc).isoformat()}
                await db.contacts.insert_one({**contact})
                contact_by_name[cname.lower()] = contact
            line_inputs = []
            for r in rows:
                code = (r.account_code or "").strip() or "4000"
                acct = accounts.get(code)
                if not acct:
                    raise ValueError(f"Unknown account code {code}")
                line_inputs.append(InvoiceLineInput(
                    description=r.description or "Imported line", quantity=r.quantity or 1,
                    unit_price=r.unit_price or 0, account_id=acct["id"], tax_rate_id=rate_for(r.tax_percent)))
            computed, subtotal, tax_total, total = await _compute_invoice(entity_id, line_inputs)
            status = head.status if head.status in ("draft", "sent") else "sent"
            inv = {
                "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": contact["id"],
                "invoice_number": num, "issue_date": head.issue_date,
                "due_date": head.due_date or head.issue_date, "currency": "ZAR", "exchange_rate": 1.0,
                "reference": "Imported", "status": status, "lines": computed, "subtotal": subtotal,
                "tax_total": tax_total, "total": total, "amount_paid": 0.0, "journal_entry_id": None,
                "imported": True, "created_at": datetime.now(timezone.utc).isoformat(),
            }
            if status == "sent":
                inv["journal_entry_id"] = await _post_invoice_journal(entity_id, inv, user)
            await db.invoices.insert_one({**inv})
            imported += 1
        except Exception as e:
            errors.append({"invoice_number": num, "error": str(e)})
    return {"imported": imported, "errors": errors}


# ------------------------- Audit Trail -------------------------
async def _audit(entity_id, user, action, table_name, record_id, label="", detail=""):
    uid = user.get("id") if isinstance(user, dict) else user
    uname = (user.get("full_name") if isinstance(user, dict) else None) or "System"
    await db.audit_log.insert_one({
        "id": str(uuid.uuid4()), "entity_id": entity_id, "user_id": uid, "user_name": uname,
        "action": action, "table_name": table_name, "record_id": record_id,
        "label": label, "detail": detail, "timestamp": datetime.now(timezone.utc).isoformat(),
    })


@api.get("/entities/{entity_id}/audit-log")
async def list_audit_log(entity_id: str, search: Optional[str] = None, table_name: Optional[str] = None,
                         date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if table_name and table_name != "all":
        q["table_name"] = table_name
    if date_from or date_to:
        q["timestamp"] = {}
        if date_from:
            q["timestamp"]["$gte"] = date_from
        if date_to:
            q["timestamp"]["$lte"] = date_to + "T23:59:59.999999+00:00"
    entries = await db.audit_log.find(q, {"_id": 0}).sort("timestamp", -1).to_list(3000)
    # backfill missing user names from users collection
    missing = {e.get("user_id") for e in entries if not e.get("user_name") and e.get("user_id")}
    if missing:
        umap = {}
        for uid in missing:
            udoc = None
            try:
                udoc = await db.users.find_one({"_id": ObjectId(uid)})
            except Exception:
                udoc = None
            umap[uid] = udoc.get("full_name") if udoc else "—"
        for e in entries:
            if not e.get("user_name"):
                e["user_name"] = umap.get(e.get("user_id"), "—")
    if search:
        s = search.lower()
        entries = [e for e in entries if any(s in (e.get(k, "") or "").lower() for k in ("label", "action", "user_name", "table_name", "detail"))]
    return entries[:1000]


# ------------------------- Asset Disposal -------------------------
class DisposeInput(BaseModel):
    disposal_date: str
    proceeds: float = 0
    proceeds_account_id: Optional[str] = None


@api.post("/entities/{entity_id}/fixed-assets/{asset_id}/dispose")
async def dispose_asset(entity_id: str, asset_id: str, body: DisposeInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    a = await db.fixed_assets.find_one({"id": asset_id, "entity_id": entity_id}, {"_id": 0})
    if not a:
        raise HTTPException(status_code=404, detail="Asset not found")
    if a["status"] == "disposed":
        raise HTTPException(status_code=400, detail="Asset already disposed")
    asset_acc = await db.chart_of_accounts.find_one({"id": a["asset_account_id"], "entity_id": entity_id})
    acc_dep = await _account_by_code(entity_id, "1590")
    other_income = await _account_by_code(entity_id, "4200")
    if not asset_acc or not acc_dep or not other_income:
        raise HTTPException(status_code=400, detail="Asset, Accumulated Depreciation (1590) or Other Income (4200) account missing")
    proceeds = money(body.proceeds)
    cost = money(a["cost"])
    accumulated = money(a["accumulated_depreciation"])
    book = money(cost - accumulated)
    gain_loss = money(proceeds - book)
    lines = []

    def add(acc, d, c):
        lines.append({"id": str(uuid.uuid4()), "account_id": acc["id"], "account_code": acc["code"],
                      "account_name": acc["name"], "debit": money(d), "credit": money(c),
                      "description": f"Disposal — {a['name']}", "contact_id": None, "tracking_category_id": None})

    if accumulated > 0.005:
        add(acc_dep, accumulated, 0)
    if proceeds > 0.005:
        bank = await db.chart_of_accounts.find_one({"id": body.proceeds_account_id, "entity_id": entity_id})
        if not bank or (bank.get("account_subtype") or "") not in ("bank", "cash"):
            raise HTTPException(status_code=400, detail="Select a valid bank/cash account for the sale proceeds")
        add(bank, proceeds, 0)
    add(asset_acc, 0, cost)
    if gain_loss > 0.005:
        add(other_income, 0, gain_loss)   # gain on disposal
    elif gain_loss < -0.005:
        add(other_income, -gain_loss, 0)  # loss on disposal
    total_debit = money(sum(l["debit"] for l in lines))
    total_credit = money(sum(l["credit"] for l in lines))
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": body.disposal_date,
        "reference": await _next_number(entity_id, db.journal_entries, "DSP"),
        "narration": f"Disposal of {a['name']}", "source_type": "disposal", "source_id": a["id"],
        "created_by": user["id"], "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": total_debit, "total_credit": total_credit, "lines": lines,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    await db.fixed_assets.update_one({"id": asset_id}, {"$set": {
        "status": "disposed", "disposal_date": body.disposal_date, "disposal_proceeds": proceeds,
        "gain_loss": gain_loss, "next_depreciation_date": None}})
    await _audit(entity_id, user, "dispose", "fixed_assets", asset_id, a["name"],
                 f"Proceeds {proceeds} · book {book} · {'gain' if gain_loss >= 0 else 'loss'} {abs(gain_loss)}")
    return {"ok": True, "gain_loss": gain_loss, "journal_entry_id": je["id"]}


# ------------------------- Budgets & Variance -------------------------
class BudgetRow(BaseModel):
    account_id: str
    amount: float


class BudgetInput(BaseModel):
    month: str
    rows: List[BudgetRow]


@api.get("/entities/{entity_id}/budgets")
async def get_budgets(entity_id: str, month: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    docs = await db.budgets.find({"entity_id": entity_id, "month": month}, {"_id": 0}).to_list(2000)
    return {d["account_id"]: d["amount"] for d in docs}


@api.put("/entities/{entity_id}/budgets")
async def set_budgets(entity_id: str, body: BudgetInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    for r in body.rows:
        await db.budgets.update_one(
            {"entity_id": entity_id, "month": body.month, "account_id": r.account_id},
            {"$set": {"amount": money(r.amount), "entity_id": entity_id, "month": body.month, "account_id": r.account_id}},
            upsert=True)
    await _audit(entity_id, user, "update", "budgets", body.month, f"Budget {body.month}", f"{len(body.rows)} accounts")
    return {"ok": True, "count": len(body.rows)}


@api.get("/entities/{entity_id}/reports/budget-variance")
async def budget_variance(entity_id: str, month: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    y, m = map(int, month.split("-"))
    date_from = f"{y:04d}-{m:02d}-01"
    date_to = f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id, "account_type": {"$in": ["revenue", "expense"]}}, {"_id": 0}).to_list(1000)
    acc_by_id = {a["id"]: a for a in accounts}
    budgets = {b["account_id"]: b["amount"] for b in await db.budgets.find({"entity_id": entity_id, "month": month}).to_list(2000)}
    entries = await db.journal_entries.find({"entity_id": entity_id, "status": "posted", "date": {"$gte": date_from, "$lte": date_to}}, {"_id": 0}).to_list(30000)
    actual = {}
    for e in entries:
        for l in e["lines"]:
            a = acc_by_id.get(l["account_id"])
            if not a:
                continue
            delta = (l["credit"] - l["debit"]) if a["account_type"] == "revenue" else (l["debit"] - l["credit"])
            actual[a["id"]] = actual.get(a["id"], 0) + delta
    rows = []
    tot = {"revenue_budget": 0.0, "revenue_actual": 0.0, "expense_budget": 0.0, "expense_actual": 0.0}
    for a in accounts:
        b = money(budgets.get(a["id"], 0))
        act = money(actual.get(a["id"], 0))
        if b == 0 and act == 0:
            continue
        rows.append({"account_id": a["id"], "code": a["code"], "name": a["name"], "account_type": a["account_type"],
                     "budget": b, "actual": act, "variance": money(act - b),
                     "variance_pct": round((act - b) / b * 100, 1) if b else None})
        tot[f"{a['account_type']}_budget"] += b
        tot[f"{a['account_type']}_actual"] += act
    rows.sort(key=lambda r: (r["account_type"], r["code"]))
    tot = {k: money(v) for k, v in tot.items()}
    tot["net_budget"] = money(tot["revenue_budget"] - tot["expense_budget"])
    tot["net_actual"] = money(tot["revenue_actual"] - tot["expense_actual"])
    return {"month": month, "date_from": date_from, "date_to": date_to, "rows": rows, "totals": tot}


# ------------------------- Inventory -------------------------
class InventoryItemInput(BaseModel):
    name: str
    sku: Optional[str] = ""
    unit_cost: float = 0
    sales_price: float = 0
    opening_quantity: float = 0
    reorder_level: float = 0


class InventoryReceiveInput(BaseModel):
    quantity: float
    unit_cost: float
    date: str
    source: str = "payable"  # payable / opening
    reference: Optional[str] = ""


async def _record_movement(entity_id, item_id, dt, mtype, quantity, unit_cost, balance_after, reference=""):
    await db.stock_movements.insert_one({
        "id": str(uuid.uuid4()), "entity_id": entity_id, "item_id": item_id, "date": dt,
        "type": mtype, "quantity": money(quantity), "unit_cost": money(unit_cost),
        "balance_after": money(balance_after), "reference": reference,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })


async def _post_inventory_receipt(entity_id, item, qty, unit_cost, dt, source, user):
    value = money(qty * unit_cost)
    if value <= 0:
        return None
    inv_acc = await _account_by_code(entity_id, "1200")
    credit_code = "3300" if source == "opening" else "2000"
    credit_acc = await _account_by_code(entity_id, credit_code)
    if not inv_acc or not credit_acc:
        raise HTTPException(status_code=400, detail="Inventory (1200) or offset account missing")
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": dt,
        "reference": await _next_number(entity_id, db.journal_entries, "STK"),
        "narration": f"Stock receipt — {item['name']}", "source_type": "inventory", "source_id": item["id"],
        "created_by": user["id"], "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": value, "total_credit": value,
        "lines": [
            {"id": str(uuid.uuid4()), "account_id": inv_acc["id"], "account_code": inv_acc["code"], "account_name": inv_acc["name"],
             "debit": value, "credit": 0.0, "description": f"Stock in — {item['name']}", "contact_id": None, "tracking_category_id": None},
            {"id": str(uuid.uuid4()), "account_id": credit_acc["id"], "account_code": credit_acc["code"], "account_name": credit_acc["name"],
             "debit": 0.0, "credit": value, "description": f"Stock in — {item['name']}", "contact_id": None, "tracking_category_id": None},
        ],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    return je["id"]


@api.get("/entities/{entity_id}/inventory")
async def list_inventory(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    items = await db.inventory_items.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    for it in items:
        it["stock_value"] = money((it.get("quantity_on_hand", 0) or 0) * (it.get("unit_cost", 0) or 0))
        rl = it.get("reorder_level", 0) or 0
        it["reorder_level"] = money(rl)
        it["low_stock"] = rl > 0 and (it.get("quantity_on_hand", 0) or 0) <= rl
    items.sort(key=lambda i: i["name"].lower())
    return items


@api.get("/entities/{entity_id}/inventory/low-stock")
async def low_stock(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    items = await db.inventory_items.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    out = []
    for it in items:
        rl = it.get("reorder_level", 0) or 0
        if rl > 0 and (it.get("quantity_on_hand", 0) or 0) <= rl:
            out.append({"id": it["id"], "name": it["name"], "sku": it.get("sku", ""),
                        "quantity_on_hand": it.get("quantity_on_hand", 0), "reorder_level": money(rl)})
    out.sort(key=lambda i: i["quantity_on_hand"])
    return out


@api.get("/entities/{entity_id}/inventory/{item_id}/movements")
async def inventory_movements(entity_id: str, item_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    moves = await db.stock_movements.find({"entity_id": entity_id, "item_id": item_id}, {"_id": 0}).to_list(5000)
    moves.sort(key=lambda m: (m.get("date", ""), m.get("created_at", "")))
    return moves


@api.post("/entities/{entity_id}/inventory")
async def create_inventory_item(entity_id: str, body: InventoryItemInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Item name is required")
    doc = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "name": body.name.strip(), "sku": body.sku or "",
        "quantity_on_hand": money(body.opening_quantity), "unit_cost": money(body.unit_cost),
        "sales_price": money(body.sales_price), "reorder_level": money(body.reorder_level),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.inventory_items.insert_one({**doc})
    doc.pop("_id", None)
    if body.opening_quantity > 0:
        if body.unit_cost > 0:
            await _post_inventory_receipt(entity_id, doc, body.opening_quantity, body.unit_cost,
                                          datetime.now(timezone.utc).date().isoformat(), "opening", user)
        await _record_movement(entity_id, doc["id"], datetime.now(timezone.utc).date().isoformat(),
                               "opening", body.opening_quantity, body.unit_cost, body.opening_quantity, "Opening balance")
    await _audit(entity_id, user, "create", "inventory", doc["id"], doc["name"], f"Opening {body.opening_quantity} @ {body.unit_cost}")
    return doc


@api.put("/entities/{entity_id}/inventory/{item_id}")
async def update_inventory_item(entity_id: str, item_id: str, body: InventoryItemInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.inventory_items.find_one({"id": item_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Item not found")
    await db.inventory_items.update_one({"id": item_id}, {"$set": {
        "name": body.name.strip(), "sku": body.sku or "", "sales_price": money(body.sales_price),
        "reorder_level": money(body.reorder_level)}})
    await _audit(entity_id, user, "update", "inventory", item_id, body.name.strip(), "Edited item")
    return await db.inventory_items.find_one({"id": item_id}, {"_id": 0})


@api.delete("/entities/{entity_id}/inventory/{item_id}")
async def delete_inventory_item(entity_id: str, item_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    r = await db.inventory_items.delete_one({"id": item_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Item not found")
    return {"ok": True}


@api.post("/entities/{entity_id}/inventory/{item_id}/receive")
async def receive_inventory(entity_id: str, item_id: str, body: InventoryReceiveInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    item = await db.inventory_items.find_one({"id": item_id, "entity_id": entity_id}, {"_id": 0})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    if body.quantity <= 0 or body.unit_cost < 0:
        raise HTTPException(status_code=400, detail="Quantity must be greater than zero")
    qoh = money(item.get("quantity_on_hand", 0))
    old_cost = money(item.get("unit_cost", 0))
    new_qty = money(qoh + body.quantity)
    # weighted-average cost
    new_cost = money(((qoh * old_cost) + (body.quantity * body.unit_cost)) / new_qty) if new_qty > 0 else money(body.unit_cost)
    await db.inventory_items.update_one({"id": item_id}, {"$set": {"quantity_on_hand": new_qty, "unit_cost": new_cost}})
    source = body.source if body.source in ("payable", "opening") else "payable"
    je_id = await _post_inventory_receipt(entity_id, item, body.quantity, body.unit_cost, body.date, source, user)
    await _record_movement(entity_id, item_id, body.date, "receipt", body.quantity, body.unit_cost, new_qty, body.reference or "Stock receipt")
    await _audit(entity_id, user, "receive", "inventory", item_id, item["name"], f"+{body.quantity} @ {body.unit_cost} · avg {new_cost}")
    return {"ok": True, "quantity_on_hand": new_qty, "unit_cost": new_cost, "journal_entry_id": je_id}


class StockAdjustInput(BaseModel):
    quantity: float  # negative = write-off/loss, positive = found/increase
    date: str
    reason: str
    reference: Optional[str] = ""


@api.post("/entities/{entity_id}/inventory/{item_id}/adjust")
async def adjust_inventory(entity_id: str, item_id: str, body: StockAdjustInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    item = await db.inventory_items.find_one({"id": item_id, "entity_id": entity_id}, {"_id": 0})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    if body.quantity == 0:
        raise HTTPException(status_code=400, detail="Adjustment quantity cannot be zero")
    if not body.reason.strip():
        raise HTTPException(status_code=400, detail="A reason is required for stock adjustments")
    unit_cost = money(item.get("unit_cost", 0) or 0)
    qty = money(body.quantity)
    new_qty = money((item.get("quantity_on_hand", 0) or 0) + qty)
    value = money(abs(qty) * unit_cost)
    inv_acc = await _account_by_code(entity_id, "1200")
    wo_acc = await _account_by_code(entity_id, "5000")  # write-off/adjustment through COGS
    je_id = None
    if value > 0 and inv_acc and wo_acc:
        if qty < 0:
            dr, cr = wo_acc, inv_acc  # write-off: expense stock out
        else:
            dr, cr = inv_acc, wo_acc  # increase: bring stock in, credit expense
        je = {
            "id": str(uuid.uuid4()), "entity_id": entity_id, "date": body.date,
            "reference": await _next_number(entity_id, db.journal_entries, "ADJ"),
            "narration": f"Stock adjustment — {item['name']} ({body.reason})", "source_type": "inventory",
            "source_id": item_id, "created_by": user["id"], "created_by_name": user.get("full_name"),
            "status": "posted", "total_debit": value, "total_credit": value,
            "lines": [
                {"id": str(uuid.uuid4()), "account_id": dr["id"], "account_code": dr["code"], "account_name": dr["name"],
                 "debit": value, "credit": 0.0, "description": f"Stock adjustment — {item['name']}", "contact_id": None, "tracking_category_id": None},
                {"id": str(uuid.uuid4()), "account_id": cr["id"], "account_code": cr["code"], "account_name": cr["name"],
                 "debit": 0.0, "credit": value, "description": f"Stock adjustment — {item['name']}", "contact_id": None, "tracking_category_id": None},
            ],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.journal_entries.insert_one({**je})
        je_id = je["id"]
    await db.inventory_items.update_one({"id": item_id}, {"$set": {"quantity_on_hand": new_qty}})
    await _record_movement(entity_id, item_id, body.date, "adjustment", qty, unit_cost, new_qty, body.reason)
    await _audit(entity_id, user, "adjust", "inventory", item_id, item["name"],
                 f"{'+' if qty > 0 else ''}{qty} · {body.reason}")
    return {"ok": True, "quantity_on_hand": new_qty, "journal_entry_id": je_id}


# ------------------------- Reorder Report -------------------------
async def _reorder_rows(entity_id):
    items = await db.inventory_items.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    out = []
    for it in items:
        rl = money(it.get("reorder_level", 0) or 0)
        qoh = money(it.get("quantity_on_hand", 0) or 0)
        if rl > 0 and qoh <= rl:
            target = money(rl * 2)
            suggested = money(max(target - qoh, rl))
            out.append({
                "id": it["id"], "name": it["name"], "sku": it.get("sku", ""),
                "quantity_on_hand": qoh, "reorder_level": rl,
                "suggested_qty": suggested, "unit_cost": money(it.get("unit_cost", 0) or 0),
                "est_cost": money(suggested * (it.get("unit_cost", 0) or 0)),
            })
    out.sort(key=lambda i: (i["quantity_on_hand"] - i["reorder_level"]))
    return out


@api.get("/entities/{entity_id}/reports/reorder")
async def reorder_report(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    rows = await _reorder_rows(entity_id)
    return {"rows": rows, "total_est_cost": money(sum(r["est_cost"] for r in rows))}


@api.get("/entities/{entity_id}/reports/reorder/export")
async def reorder_report_export(entity_id: str, format: str = "pdf", user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    rows = await _reorder_rows(entity_id)
    headers = ["Item", "SKU", "On Hand", "Reorder Level", "Suggested Qty", "Unit Cost", "Est. Cost"]
    data = [[r["name"], r["sku"], f"{r['quantity_on_hand']:g}", f"{r['reorder_level']:g}",
             f"{r['suggested_qty']:g}", f"{r['unit_cost']:,.2f}", f"{r['est_cost']:,.2f}"] for r in rows]
    if format == "excel":
        return _excel_response("reorder-report", headers, data)
    return _pdf_response("Reorder Report", "Items at or below reorder level", headers, data, "reorder-report", entity)



# ------------------------- Products & Services -------------------------
class ProductInput(BaseModel):
    name: str
    code: Optional[str] = ""
    description: Optional[str] = ""
    type: str = "service"  # service / product
    sales_price: float = 0
    sales_account_id: Optional[str] = None
    tax_rate_id: Optional[str] = None
    purchase_price: float = 0
    purchase_account_id: Optional[str] = None
    inventory_item_id: Optional[str] = None
    is_active: bool = True


@api.get("/entities/{entity_id}/products")
async def list_products(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    items = await db.products.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    accounts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    for p in items:
        sa = accounts.get(p.get("sales_account_id"))
        p["sales_account_name"] = f"{sa['code']} — {sa['name']}" if sa else ""
    items.sort(key=lambda i: (i.get("name") or "").lower())
    return items


@api.post("/entities/{entity_id}/products")
async def create_product(entity_id: str, body: ProductInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Item name is required")
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, **body.model_dump(),
           "name": body.name.strip(), "sales_price": money(body.sales_price),
           "purchase_price": money(body.purchase_price),
           "created_at": datetime.now(timezone.utc).isoformat()}
    await db.products.insert_one({**doc})
    doc.pop("_id", None)
    await _audit(entity_id, user, "create", "products", doc["id"], doc["name"], "Created catalogue item")
    return doc


@api.put("/entities/{entity_id}/products/{product_id}")
async def update_product(entity_id: str, product_id: str, body: ProductInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.products.find_one({"id": product_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Item not found")
    await db.products.update_one({"id": product_id}, {"$set": {
        **body.model_dump(), "name": body.name.strip(),
        "sales_price": money(body.sales_price), "purchase_price": money(body.purchase_price)}})
    await _audit(entity_id, user, "update", "products", product_id, body.name.strip(), "Edited catalogue item")
    return await db.products.find_one({"id": product_id}, {"_id": 0})


@api.delete("/entities/{entity_id}/products/{product_id}")
async def delete_product(entity_id: str, product_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    r = await db.products.delete_one({"id": product_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Item not found")
    return {"ok": True}



# ------------------------- Asset Disposal Report -------------------------
async def _disposal_rows(entity_id, date_from, date_to):
    q = {"entity_id": entity_id, "status": "disposed"}
    if date_from or date_to:
        q["disposal_date"] = {}
        if date_from:
            q["disposal_date"]["$gte"] = date_from
        if date_to:
            q["disposal_date"]["$lte"] = date_to
    assets = await db.fixed_assets.find(q, {"_id": 0}).to_list(5000)
    accts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    rows = []
    for a in assets:
        ga = accts.get(a["asset_account_id"])
        book = money(a["cost"] - a["accumulated_depreciation"])
        rows.append({
            "name": a["name"], "account": f"{ga['code']} — {ga['name']}" if ga else "—",
            "disposal_date": a.get("disposal_date"), "cost": money(a["cost"]),
            "accumulated_depreciation": money(a["accumulated_depreciation"]), "book_value": book,
            "proceeds": money(a.get("disposal_proceeds", 0)), "gain_loss": money(a.get("gain_loss", 0)),
        })
    rows.sort(key=lambda r: r["disposal_date"] or "")
    return rows


@api.get("/entities/{entity_id}/reports/asset-disposals")
async def asset_disposals(entity_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    rows = await _disposal_rows(entity_id, date_from, date_to)
    totals = {
        "cost": money(sum(r["cost"] for r in rows)),
        "accumulated_depreciation": money(sum(r["accumulated_depreciation"] for r in rows)),
        "book_value": money(sum(r["book_value"] for r in rows)),
        "proceeds": money(sum(r["proceeds"] for r in rows)),
        "gain_loss": money(sum(r["gain_loss"] for r in rows)),
    }
    return {"rows": rows, "totals": totals, "date_from": date_from, "date_to": date_to}


@api.get("/entities/{entity_id}/reports/asset-disposals/export")
async def asset_disposals_export(entity_id: str, format: str = Query("pdf"), date_from: Optional[str] = None, date_to: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    entity = await _fetch_entity(entity_id)
    rows = await _disposal_rows(entity_id, date_from, date_to)
    headers = ["Asset", "Disposed", "Cost", "Accum. Dep.", "Book Value", "Proceeds", "Gain/(Loss)"]
    data = [[r["name"], r["disposal_date"], f"{r['cost']:,.2f}", f"{r['accumulated_depreciation']:,.2f}",
             f"{r['book_value']:,.2f}", f"{r['proceeds']:,.2f}", f"{r['gain_loss']:,.2f}"] for r in rows]
    sub = f"{entity['name']} · Asset disposals {date_from or 'start'} to {date_to or 'today'}"
    if format == "excel":
        return _excel_response(f"asset_disposals_{entity['name']}", headers, data)
    return _pdf_response("Asset Disposals", sub, headers, data, filename=f"asset_disposals_{entity['name']}", entity=entity)


@api.get("/")
async def root():
    return {"message": "Hapo Books API", "status": "ok"}


# ---------------------------------------------------------------------------
# Email delivery — quotes, invoices & payment reminders (Resend)
# ---------------------------------------------------------------------------
class EmailSendInput(BaseModel):
    to: Optional[EmailStr] = None
    message: Optional[str] = ""


def _zar(v):
    return f"R {money(v):,.2f}"


async def _make_doc_link(entity_id, doc_type, doc_id, doc_kind):
    """Create a first-party, single-document download link (60-day expiry).
    The managed email proxy strips attachments, so the PDF is served via this
    tokenised public URL on the app's own domain (G3-compliant)."""
    token = uuid.uuid4().hex + uuid.uuid4().hex
    await db.document_tokens.insert_one({
        "token": token, "entity_id": entity_id, "doc_type": doc_type,
        "doc_id": doc_id, "doc_kind": doc_kind,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=60)).isoformat(),
    })
    return _public_api_url(f"/api/public/documents/{token}")


@api.get("/public/documents/{token}")
async def public_document(token: str):
    rec = await db.document_tokens.find_one({"token": token}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="Document not found or link expired.")
    if rec.get("expires_at") and rec["expires_at"] < datetime.now(timezone.utc).isoformat():
        raise HTTPException(status_code=410, detail="This download link has expired.")
    entity = await _fetch_entity(rec["entity_id"])
    coll = db.invoices if rec["doc_type"] == "invoice" else db.quotes
    doc = await coll.find_one({"id": rec["doc_id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    contact = await db.contacts.find_one({"id": doc["contact_id"]}, {"_id": 0})
    pdf_bytes, number = _invoice_pdf(entity, contact, doc, rec.get("doc_kind", "invoice"), as_bytes=True)
    return StreamingResponse(io.BytesIO(pdf_bytes), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{number}.pdf"'})


@api.get("/public/entities/{entity_id}/logo")
async def public_entity_logo(entity_id: str):
    """Public logo for branded emails (brand asset already shown on customer PDFs)."""
    entity = await db.entities.find_one({"id": entity_id})
    if not entity or not entity.get("logo_path"):
        raise HTTPException(status_code=404, detail="No logo")
    data, ct = get_object(entity["logo_path"])
    return Response(content=data, media_type=entity.get("logo_content_type", ct))


async def _email_document(entity_id, doc, kind, to, message, user, heading_prefix, reminder=False):
    entity = await _fetch_entity(entity_id)
    contact = await db.contacts.find_one({"id": doc["contact_id"]}, {"_id": 0})
    recipient = (to or (contact or {}).get("email") or "").strip()
    if not recipient:
        raise HTTPException(status_code=400, detail="No email address for this contact. Add one to the contact or enter a recipient.")
    doc_kind = "invoice" if kind == "invoice" else kind
    _, number = _invoice_pdf(entity, contact, doc, doc_kind, as_bytes=True)
    cur = doc.get("currency") or "ZAR"
    balance = money(doc.get("total", 0) - doc.get("amount_paid", 0))
    heading = f"{heading_prefix} {number}"
    meta = [("Number", number), ("Date", doc.get("issue_date", ""))]
    meta.append(("Expiry" if kind == "quote" else "Due Date", doc.get("due_date", "")))
    meta.append((f"Total ({cur})", f"{money(doc.get('total', 0)):,.2f}"))
    if reminder:
        meta.append((f"Balance Due ({cur})", f"{balance:,.2f}"))
    logo_url = (
        _public_api_url(f"/api/public/entities/{entity_id}/logo")
        if entity.get("logo_path")
        else None
    )
    download_url = await _make_doc_link(entity_id, doc_type=("invoice" if kind == "invoice" else "quote"),
                                        doc_id=doc["id"], doc_kind=doc_kind)
    download_label = "Download Quote (PDF)" if kind == "quote" else "Download Invoice (PDF)"
    pay_url = await _make_pay_link(entity_id, doc) if kind == "invoice" else None
    html = render_email(entity.get("name", "Hapo Group"), heading, message, meta,
                        logo_url=logo_url, download_url=download_url, download_label=download_label,
                        accent=_brand_color(entity), pay_url=pay_url,
                        pay_label=f"Pay {cur} {balance:,.2f} now")
    subject = f"{heading} from {entity.get('name', 'Hapo Group')}"
    eid = await send_email(to=recipient, subject=subject, html=html)
    return recipient, eid, number


@api.post("/entities/{entity_id}/invoices/{invoice_id}/email")
async def email_invoice(entity_id: str, invoice_id: str, body: EmailSendInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    recipient, eid, number = await _email_document(entity_id, inv, "invoice", body.to, body.message, user, "Invoice")
    await db.invoices.update_one({"id": invoice_id}, {"$set": {"last_emailed_at": datetime.now(timezone.utc).isoformat(), "last_emailed_to": recipient}})
    await _audit(entity_id, user, "email", "invoices", invoice_id, number, f"Emailed to {recipient}")
    return {"ok": True, "to": recipient, "email_id": eid}


@api.post("/entities/{entity_id}/quotes/{quote_id}/email")
async def email_quote(entity_id: str, quote_id: str, body: EmailSendInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    qt = await db.quotes.find_one({"id": quote_id, "entity_id": entity_id}, {"_id": 0})
    if not qt:
        raise HTTPException(status_code=404, detail="Quote not found")
    recipient, eid, number = await _email_document(entity_id, qt, "quote", body.to, body.message, user, "Quote")
    await db.quotes.update_one({"id": quote_id}, {"$set": {"last_emailed_at": datetime.now(timezone.utc).isoformat(), "last_emailed_to": recipient}})
    if qt.get("status") == "draft":
        await db.quotes.update_one({"id": quote_id}, {"$set": {"status": "sent"}})
    await _audit(entity_id, user, "email", "quotes", quote_id, number, f"Emailed to {recipient}")
    return {"ok": True, "to": recipient, "email_id": eid}


@api.post("/entities/{entity_id}/invoices/{invoice_id}/reminder")
async def email_invoice_reminder(entity_id: str, invoice_id: str, body: EmailSendInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv.get("status") in ("draft", "void", "paid"):
        raise HTTPException(status_code=400, detail="Reminders are only for unpaid, sent invoices.")
    recipient, eid, number = await _email_document(entity_id, inv, "invoice", body.to, body.message, user, "Payment Reminder —", reminder=True)
    await db.invoices.update_one({"id": invoice_id}, {"$set": {"last_reminded_at": datetime.now(timezone.utc).isoformat()}})
    await _audit(entity_id, user, "reminder", "invoices", invoice_id, number, f"Reminder emailed to {recipient}")
    return {"ok": True, "to": recipient, "email_id": eid}


REMINDER_STAGES = [7, 14, 30]
_REMINDER_COPY = {
    7: "This is a friendly reminder that invoice {n} is now 7 days overdue. If you've already paid, thank you and please ignore this note. Otherwise you can settle it securely using the button below.",
    14: "Invoice {n} is now 14 days overdue. We'd appreciate it if you could arrange payment soon, or let us know if there's anything holding it up.",
    30: "Invoice {n} is now 30 days overdue. Please settle the outstanding balance as a matter of priority, or reply to this email so we can agree on a way forward.",
}


def _due_stage(inv, today):
    """Highest 7/14/30-day stage reached that hasn't been emailed yet."""
    try:
        days = (today - date.fromisoformat(inv.get("due_date", "")[:10])).days
    except ValueError:
        return None
    sent = set(inv.get("reminder_stages_sent") or [])
    reached = [s for s in REMINDER_STAGES if days >= s]
    if not reached or reached[-1] in sent:
        return None
    return reached[-1]


async def _run_payment_reminders(entity_ids=None, as_of=None):
    today = (as_of or datetime.now(timezone.utc)).date()
    sys_user = {"id": "system", "full_name": "System"}
    q = {"auto_reminders": True} if entity_ids is None else {"id": {"$in": entity_ids}}
    ids = [e["id"] for e in await db.entities.find(q, {"id": 1}).to_list(100)]
    sent = 0
    failures = {"failure_count": 0, "failures": []}
    invoices = await db.invoices.find({"entity_id": {"$in": ids}, "status": {"$in": ["sent", "partial"]}}, {"_id": 0}).to_list(5000)
    for inv in invoices:
        if money(inv.get("total", 0) - inv.get("amount_paid", 0)) <= 0:
            continue
        stage = _due_stage(inv, today)
        if not stage:
            continue
        contact = await db.contacts.find_one({"id": inv["contact_id"]}, {"_id": 0})
        if not (contact or {}).get("email"):
            continue
        msg = _REMINDER_COPY[stage].format(n=inv["invoice_number"])
        try:
            await _email_document(inv["entity_id"], inv, "invoice", None, msg, sys_user, f"{stage}-Day Reminder —", reminder=True)
            stages = sorted(set((inv.get("reminder_stages_sent") or []) + [s for s in REMINDER_STAGES if s <= stage]))
            await db.invoices.update_one({"id": inv["id"]}, {"$set": {
                "last_reminded_at": datetime.now(timezone.utc).isoformat(), "reminder_stages_sent": stages}})
            await _audit(inv["entity_id"], sys_user, "reminder", "invoices", inv["id"], inv["invoice_number"], f"Auto {stage}-day reminder to {contact['email']}")
            sent += 1
        except Exception as e:
            logger.error("Reminder failed for %s: %s", inv.get("invoice_number"), e)
            _record_job_failure(failures, inv.get("invoice_number"), e)
    logger.info("Payment reminders sent: %d", sent)
    return {"sent": sent, **failures}


@api.post("/cron/payment-reminders")
async def cron_payment_reminders(request: Request, authorization: Optional[str] = Header(None)):
    token = (authorization or "").replace("Bearer ", "").strip()
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="unauthorized")
    job = "payment-reminders"
    scheduled_for = latest_due_slot(scheduled_jobs.schedules[job], datetime.now(timezone.utc))
    await scheduled_jobs.enqueue(job, _cron_run_id(request, job), scheduled_for)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Email automation settings (per company)
# ---------------------------------------------------------------------------
class EmailAutomationInput(BaseModel):
    auto_reminders: bool
    auto_statements: bool


@api.put("/entities/{entity_id}/email-automation")
async def set_email_automation(entity_id: str, body: EmailAutomationInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "admin")
    await db.entities.update_one({"id": entity_id}, {"$set": body.model_dump()})
    await _audit(entity_id, user, "settings", "entities", entity_id, "Email automation",
                 f"reminders={body.auto_reminders}, statements={body.auto_statements}")
    return {"ok": True, **body.model_dump()}


# ---------------------------------------------------------------------------
# Customer statements
# ---------------------------------------------------------------------------
def _statement_pdf(entity, contact, invs, as_of, cur, activity=None):
    """Branded A4 statement of account: open invoices, ageing summary, banking details."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    ink, grey = colors.HexColor("#1A1A1A"), colors.HexColor("#6B7280")
    brand = colors.HexColor(_brand_color(entity))
    ss = getSampleStyleSheet()
    P = lambda name, **kw: ParagraphStyle(name, parent=ss["Normal"], **{"textColor": ink, **kw})
    title_st = P("t", fontName="Helvetica-Bold", fontSize=26, leading=30)
    sub_st = P("s", fontSize=10, textColor=grey, leading=13)
    sup_st = P("sup", fontSize=9, leading=12, alignment=2)
    cust_st = P("c", fontSize=9, leading=13)
    small = P("sm", fontSize=8, leading=11)
    W = 174 * mm
    fmt = lambda n: f"{money(n):,.2f}"

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=16 * mm, bottomMargin=18 * mm, leftMargin=18 * mm, rightMargin=18 * mm)
    sup = [f"<b>{entity.get('legal_name') or entity.get('name', '')}</b>"]
    if entity.get("address"):
        sup.append(_ml(entity["address"]))
    if entity.get("tax_number"):
        sup.append(f"VAT Number: {entity['tax_number']}")
    logo = _entity_logo_flowable(entity, max_w_mm=42, max_h_mm=20)
    if logo:
        logo.hAlign = "RIGHT"
    right = ([logo, Spacer(1, 3 * mm)] if logo else []) + [Paragraph("<br/>".join(sup), sup_st)]
    period = (f"Statement for {activity['start']} to {activity['end']}" if activity
              else f"Statement of account as at {as_of}")
    header = Table([[[Paragraph("STATEMENT", title_st), Paragraph(period, sub_st)], right]],
                   colWidths=[95 * mm, W - 95 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("LINEBELOW", (0, 0), (-1, 0), 2, brand),
                                ("BOTTOMPADDING", (0, 0), (-1, 0), 8)]))

    cust = [f"<b>{contact.get('name', '')}</b>"]
    if contact.get("contact_person"):
        cust.append(f"Attn: {contact['contact_person']}")
    if contact.get("billing_address"):
        cust.append(_ml(contact["billing_address"]))
    if contact.get("tax_number"):
        cust.append(f"VAT Number: {contact['tax_number']}")
    today = date.fromisoformat(as_of)
    buckets = [0.0] * 5
    total = 0.0
    rows = [["Invoice", "Date", "Due Date", "Days Overdue", f"Total {cur}", f"Paid {cur}", f"Balance {cur}"]]
    for i in invs:
        bal = money(i.get("total", 0) - i.get("amount_paid", 0))
        try:
            od = (today - date.fromisoformat(i.get("due_date", "")[:10])).days
        except ValueError:
            od = 0
        buckets[0 if od <= 0 else 1 if od <= 30 else 2 if od <= 60 else 3 if od <= 90 else 4] += bal
        total += bal
        rows.append([i["invoice_number"], i.get("issue_date", ""), i.get("due_date", ""), str(od) if od > 0 else "—",
                     fmt(i.get("total", 0)), fmt(i.get("amount_paid", 0)), fmt(bal)])
    rows.append(["", "", "", "", "", "TOTAL", fmt(total)])
    col_w = [28 * mm, 22 * mm, 22 * mm, 22 * mm, 27 * mm, 25 * mm, 28 * mm]
    num_from = 3
    if activity:
        rows = [["Date", "Type", "Reference", f"Debit {cur}", f"Credit {cur}", f"Balance {cur}"],
                [activity["start"], "", "Opening balance", "", "", fmt(activity["opening"])]]
        for ln in activity["lines"]:
            rows.append([ln["date"], ln["type"], ln["ref"], fmt(ln["debit"]) if ln["debit"] else "",
                         fmt(ln["credit"]) if ln["credit"] else "", fmt(ln["balance"])])
        rows.append([activity["end"], "", "Closing balance", fmt(activity["invoiced"]), fmt(activity["received"]),
                     fmt(activity["closing"])])
        col_w = [24 * mm, 22 * mm, 50 * mm, 26 * mm, 26 * mm, 26 * mm]
        num_from = 3
    box_label, box_val = ("CLOSING BALANCE", activity["closing"]) if activity else ("TOTAL OUTSTANDING", total)
    due_box = Table([[Paragraph(box_label, P("dl", fontName="Helvetica-Bold", fontSize=8, textColor=grey))],
                     [Paragraph(f"{cur} {fmt(box_val)}", P("dv", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=brand))]],
                    colWidths=[W - 95 * mm])
    due_box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F3F4F6")),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 6),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    party = Table([[Paragraph("<br/>".join(cust), cust_st), due_box]], colWidths=[95 * mm, W - 95 * mm])
    party.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    tbl = Table(rows, colWidths=col_w, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("BACKGROUND", (0, 0), (-1, 0), brand),
        ("ALIGN", (num_from, 0), (-1, -1), "RIGHT"),
        *([("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold")] if activity else []),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F3F3F4")]),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("LINEABOVE", (0, -1), (-1, -1), 1, ink),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    age = Table([["Current", "1–30 days", "31–60 days", "61–90 days", "90+ days"], [fmt(b) for b in buckets]],
                colWidths=[W / 5] * 5)
    age.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                             ("TEXTCOLOR", (0, 0), (-1, 0), grey), ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                             ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D4D4D8")),
                             ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E4E4E7")),
                             ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    bank = [f"<b>{k}:</b> {entity[f]}" for k, f in [("Account Holder", "bank_account_name"), ("Bank", "bank_name"),
            ("Account Number", "bank_account_number"), ("Branch Code", "bank_branch_code"), ("Account Type", "bank_account_type")]
            if entity.get(f)]
    elements = [header, Spacer(1, 7 * mm), party, Spacer(1, 8 * mm), tbl]
    if invs:
        elements += [Spacer(1, 8 * mm), Paragraph(f"<b>Ageing Summary</b> (unpaid invoices as at {as_of})", P("ah", fontSize=9, leading=13)),
                     Spacer(1, 2 * mm), age]
    if bank:
        elements += [Spacer(1, 8 * mm), Paragraph("<b>Payment Details</b>", P("bh", fontSize=9, leading=13)),
                     Paragraph("<br/>".join(bank) + "<br/>Please use your invoice number as the payment reference.", small)]

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(grey)
        bits = []
        if entity.get("company_reg_no"):
            bits.append(f"Company Registration No: {entity['company_reg_no']}.")
        ro = entity.get("registered_office") or entity.get("address") or ""
        if ro:
            bits.append("Registered Office: " + " ".join(str(ro).split()) + ".")
        canvas.drawString(18 * mm, 9 * mm, "  ".join(bits)[:160])
        canvas.drawRightString(18 * mm + W, 9 * mm, f"Page {_doc.page}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


async def _statement_activity(entity_id, contact, start, end):
    """Opening balance, dated invoices & payments, and closing balance for a period."""
    invs = await db.invoices.find({"entity_id": entity_id, "contact_id": contact["id"],
                                   "status": {"$nin": ["draft", "void"]}, "issue_date": {"$lte": end}},
                                  {"_id": 0}).to_list(5000)
    by_id = {i["id"]: i for i in invs}
    pays = await db.payments.find({"entity_id": entity_id, "contact_id": contact["id"],
                                   "applied_to": {"$in": list(by_id)}, "date": {"$lte": end}}, {"_id": 0}).to_list(10000)
    currencies = {i.get("currency") or "ZAR" for i in invs}
    single = len(currencies) <= 1
    cur = currencies.pop() if len(currencies) == 1 else "ZAR"
    conv = lambda amt, inv: money(amt if single else amt * (inv.get("exchange_rate") or 1))
    events = [(i["issue_date"], 0, "Invoice", i["invoice_number"], conv(i.get("total", 0), i), 0.0) for i in invs]
    events += [(p["date"], 1, "Payment", f"{by_id[p['applied_to']]['invoice_number']}" + (f" · {p['reference']}" if p.get("reference") else ""),
                0.0, conv(p["amount"], by_id[p["applied_to"]])) for p in pays]
    events.sort(key=lambda e: (e[0], e[1]))
    opening = money(sum(e[4] - e[5] for e in events if e[0] < start))
    bal, lines = opening, []
    for d, _, typ, ref, dr, cr in (e for e in events if e[0] >= start):
        bal = money(bal + dr - cr)
        lines.append({"date": d, "type": typ, "ref": ref, "debit": dr, "credit": cr, "balance": bal})
    return {"start": start, "end": end, "opening": opening, "closing": bal, "lines": lines, "cur": cur,
            "invoiced": money(sum(l["debit"] for l in lines)), "received": money(sum(l["credit"] for l in lines))}


async def _open_invoices(entity_id, contact, required=True):
    invs = await db.invoices.find({"entity_id": entity_id, "contact_id": contact["id"],
                                   "status": {"$in": ["sent", "partial"]}}, {"_id": 0}).to_list(1000)
    invs = [i for i in invs if money(i.get("total", 0) - i.get("amount_paid", 0)) > 0]
    if not invs and required:
        raise HTTPException(status_code=400, detail="This customer has no outstanding invoices.")
    invs.sort(key=lambda i: i.get("due_date", ""))
    currencies = {i.get("currency") or "ZAR" for i in invs}
    return invs, (currencies.pop() if len(currencies) == 1 else "ZAR")


def _statement_filename(contact, today):
    safe_name = re.sub(r"[^A-Za-z0-9]+", "_", contact["name"]).strip("_")[:40] or "Customer"
    return f"Statement_{safe_name}_{today}.pdf"


class StatementEmailInput(BaseModel):
    to: Optional[EmailStr] = None
    message: Optional[str] = ""
    from_date: Optional[str] = None
    to_date: Optional[str] = None


def _valid_period(start, end):
    if not start and not end:
        return None, None
    try:
        s, e = date.fromisoformat(start or ""), date.fromisoformat(end or "")
    except ValueError:
        raise HTTPException(status_code=400, detail="Pick both a start and end date for the statement period.")
    if s > e:
        raise HTTPException(status_code=400, detail="The start date must be on or before the end date.")
    return s.isoformat(), e.isoformat()


async def _build_statement(entity_id, contact, start=None, end=None):
    """Returns (entity, open_invoices, currency, activity|None, pdf_bytes, as_of)."""
    start, end = _valid_period(start, end)
    entity = await _fetch_entity(entity_id)
    today = datetime.now(timezone.utc).date().isoformat()
    activity = None
    if start:
        activity = await _statement_activity(entity_id, contact, start, end)
        if not activity["lines"] and abs(activity["opening"]) < 0.005:
            raise HTTPException(status_code=400, detail="No invoices, payments or balance for this customer in that period.")
        invs, _ = await _open_invoices(entity_id, contact, required=False)
        cur = activity["cur"]
    else:
        invs, cur = await _open_invoices(entity_id, contact)
    pdf = await asyncio.to_thread(_statement_pdf, entity, contact, invs, today, cur, activity)
    return entity, invs, cur, activity, pdf, today


@api.get("/entities/{entity_id}/contacts/{contact_id}/statement/pdf")
async def statement_pdf(entity_id: str, contact_id: str, preview: bool = False, from_date: Optional[str] = None,
                        to_date: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    contact = await db.contacts.find_one({"id": contact_id, "entity_id": entity_id}, {"_id": 0})
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    _, _, _, activity, pdf, today = await _build_statement(entity_id, contact, from_date, to_date)
    fname = _statement_filename(contact, activity["end"] if activity else today)
    if preview:
        import pymupdf
        def _pages():
            d = pymupdf.open(stream=pdf, filetype="pdf")
            return ["data:image/png;base64," + base64.b64encode(p.get_pixmap(dpi=110).tobytes("png")).decode() for p in d]
        return {"pages": await asyncio.to_thread(_pages), "filename": fname}
    return StreamingResponse(io.BytesIO(pdf), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{fname}"'})


async def _email_statement(entity_id, contact, to=None, message=None, start=None, end=None):
    recipient = (to or contact.get("email") or "").strip()
    if not recipient:
        raise HTTPException(status_code=400, detail="No email address for this contact. Add one to the contact first.")
    entity, invs, cur, activity, pdf, today = await _build_statement(entity_id, contact, start, end)
    currencies = {i.get("currency") or "ZAR" for i in invs}
    currencies = set() if len(currencies) == 1 else currencies
    rows, total_due = [], 0.0
    for i in invs:
        bal = money(i.get("total", 0) - i.get("amount_paid", 0))
        total_due += bal if len(currencies) == 0 else money(bal * (i.get("exchange_rate") or 1))
        rows.append({"number": i["invoice_number"], "date": i.get("issue_date", ""), "due": i.get("due_date", ""),
                     "total": f"{money(i.get('total', 0)):,.2f}", "balance": f"{bal:,.2f}",
                     "overdue": i.get("due_date", "") < today, "pay_url": await _make_pay_link(entity_id, i)})
    greet = f"Hi {contact.get('contact_person') or contact['name']},\n\n"
    if activity:
        msg = message or (greet + f"Please find your statement of account with {entity['name']} for {activity['start']} to "
                          f"{activity['end']}. The full PDF, including every invoice and payment, is attached.")
        summary = [("Opening balance", f"{activity['opening']:,.2f}"), ("Invoiced", f"{activity['invoiced']:,.2f}"),
                   ("Payments received", f"{activity['received']:,.2f}")]
        box = ("CLOSING BALANCE", f"{activity['closing']:,.2f}")
        as_of = f"{activity['start']} to {activity['end']}"
        subject = f"Statement of Account ({activity['start']} to {activity['end']}) from {entity['name']}"
    else:
        msg = message or (greet + f"Please find below your statement of account with {entity['name']}. "
                          "A PDF copy is attached for your records.")
        summary, box, as_of = None, ("TOTAL OUTSTANDING", f"{money(total_due):,.2f}"), today
        subject = f"Statement of Account from {entity['name']}"
    logo_url = f"{PUBLIC_BASE}/api/public/entities/{entity_id}/logo" if entity.get("logo_path") else None
    html = render_statement_email(entity["name"], contact["name"], msg, rows, box[1], cur, as_of,
                                  logo_url=logo_url, accent=_brand_color(entity), box_label=box[0], summary=summary)
    eid = await send_email(to=recipient, subject=subject, html=html, attachment_bytes=pdf,
                           attachment_name=_statement_filename(contact, activity["end"] if activity else today))
    await db.contacts.update_one({"id": contact["id"]}, {"$set": {"last_statement_at": datetime.now(timezone.utc).isoformat()}})
    return recipient, eid, len(activity["lines"]) if activity else len(rows), activity["closing"] if activity else money(total_due)


@api.post("/entities/{entity_id}/contacts/{contact_id}/statement/email")
async def email_statement(entity_id: str, contact_id: str, body: StatementEmailInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    contact = await db.contacts.find_one({"id": contact_id, "entity_id": entity_id}, {"_id": 0})
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    recipient, eid, count, total = await _email_statement(entity_id, contact, body.to, body.message or None,
                                                          body.from_date, body.to_date)
    period = f" for {body.from_date} to {body.to_date}" if body.from_date else ""
    await _audit(entity_id, user, "email", "contacts", contact_id, contact["name"], f"Statement{period} emailed to {recipient}")
    return {"ok": True, "to": recipient, "email_id": eid, "line_count": count, "total_due": total,
            "period": bool(body.from_date)}


def _last_month_range(today):
    last_end = today.replace(day=1) - timedelta(days=1)
    return last_end.replace(day=1).isoformat(), last_end.isoformat()


async def _run_monthly_statements(as_of=None):
    sent = 0
    start, end = _last_month_range((as_of or datetime.now(timezone.utc)).date())
    failures = {"failure_count": 0, "failures": []}
    for ent in await db.entities.find({"auto_statements": True}, {"_id": 0, "id": 1}).to_list(100):
        ids = await db.invoices.distinct("contact_id", {"entity_id": ent["id"], "status": {"$nin": ["draft", "void"]},
                                                       "issue_date": {"$lte": end}})
        for c in await db.contacts.find({"id": {"$in": ids}, "email": {"$nin": [None, ""]}}, {"_id": 0}).to_list(3000):
            try:
                await _email_statement(ent["id"], c, start=start, end=end)
                sent += 1
            except Exception as e:
                logger.error("Statement failed for %s: %s", c.get("name"), e)
                _record_job_failure(failures, c.get("id"), e)
    logger.info("Monthly statements sent: %d (%s to %s)", sent, start, end)
    return {"sent": sent, "period_start": start, "period_end": end, **failures}


@api.post("/cron/customer-statements")
async def cron_customer_statements(request: Request, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = (authorization or "").replace("Bearer ", "").strip()
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="unauthorized")
    job = "customer-statements"
    scheduled_for = latest_due_slot(scheduled_jobs.schedules[job], datetime.now(timezone.utc))
    run_id = _cron_run_id(request, job)
    queued = await scheduled_jobs.enqueue(job, run_id, scheduled_for)
    if not queued:
        return {"ok": True, "duplicate": True}
    return {"ok": True}


class ScheduledJobRetryInput(BaseModel):
    confirm_partial_effects: bool = False
    confirm_duplicate_emails: bool = False


@api.get("/admin/scheduled-jobs")
async def scheduled_job_status(user: dict = Depends(current_user)):
    _assert_super_admin(user)
    return {
        "enabled": scheduled_jobs.enabled,
        "timezone": "Africa/Johannesburg",
        "jobs": [
            {
                "name": job.name,
                "time": f"{job.hour:02d}:{job.minute:02d}",
                "day_of_month": job.day_of_month or None,
                "sends_email": job.sends_email,
            }
            for job in JOB_SCHEDULES
        ],
    }


@api.get("/admin/scheduled-jobs/runs")
async def scheduled_job_runs(limit: int = Query(100, ge=1, le=500), user: dict = Depends(current_user)):
    _assert_super_admin(user)
    return await scheduled_jobs.history(limit)


@api.post("/admin/scheduled-jobs/runs/{run_id}/retry")
async def retry_scheduled_job(
    run_id: str,
    body: ScheduledJobRetryInput,
    user: dict = Depends(current_user),
):
    _assert_super_admin(user)
    try:
        retry = await scheduled_jobs.retry(
            run_id,
            body.confirm_partial_effects,
            body.confirm_duplicate_emails,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not retry:
        raise HTTPException(status_code=409, detail="This scheduled run is not eligible for retry")
    return retry


# ---------------------------------------------------------------------------
# Online payments (Paystack) — "Pay now" links in invoice emails
# ---------------------------------------------------------------------------
async def _make_pay_link(entity_id, inv):
    """Tokenised public pay link; only for ZAR invoices with a balance when Paystack is configured."""
    if not PAYSTACK_SECRET_KEY or (inv.get("currency") or "ZAR") != "ZAR":
        return None
    if inv.get("status") not in ("sent", "partial") or money(inv.get("total", 0) - inv.get("amount_paid", 0)) <= 0:
        return None
    token = uuid.uuid4().hex + uuid.uuid4().hex
    await db.pay_tokens.insert_one({
        "token": token, "entity_id": entity_id, "invoice_id": inv["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=90)).isoformat(),
    })
    return _public_api_url(f"/api/public/pay/{token}")


@api.get("/public/pay/{token}")
async def public_pay(token: str):
    rec = await db.pay_tokens.find_one({"token": token}, {"_id": 0})
    if not rec or rec["expires_at"] < datetime.now(timezone.utc).isoformat():
        return RedirectResponse(f"{PUBLIC_BASE}/pay/result?error=expired", status_code=302)
    inv = await db.invoices.find_one({"id": rec["invoice_id"]}, {"_id": 0})
    balance = money((inv or {}).get("total", 0) - (inv or {}).get("amount_paid", 0))
    if not inv or inv.get("status") not in ("sent", "partial") or balance <= 0:
        return RedirectResponse(f"{PUBLIC_BASE}/pay/result?error=settled", status_code=302)
    contact = await db.contacts.find_one({"id": inv["contact_id"]}, {"_id": 0}) or {}
    reference = f"hapo_{uuid.uuid4().hex[:20]}"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post("https://api.paystack.co/transaction/initialize",
                         headers={"Authorization": f"Bearer {PAYSTACK_SECRET_KEY}"},
                         json={"email": contact.get("email") or os.environ.get("EMAIL_CC"),
                               "amount": int(round(balance * 100)), "currency": "ZAR", "reference": reference,
                               "callback_url": f"{PUBLIC_BASE}/pay/result",
                               "metadata": {"invoice_id": inv["id"], "entity_id": inv["entity_id"],
                                            "invoice_number": inv["invoice_number"]}})
    res = r.json()
    if not res.get("status"):
        logger.error("Paystack init failed: %s", res.get("message"))
        return RedirectResponse(f"{PUBLIC_BASE}/pay/result?error=gateway", status_code=302)
    await db.online_payments.insert_one({
        "reference": reference, "entity_id": inv["entity_id"], "invoice_id": inv["id"],
        "invoice_number": inv["invoice_number"], "amount": balance, "currency": "ZAR",
        "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return RedirectResponse(res["data"]["authorization_url"], status_code=302)


async def _settle_online_payment(reference, data):
    """Idempotently post a successful Paystack charge against its invoice."""
    rec = await db.online_payments.find_one_and_update(
        {"reference": reference, "status": "pending"}, {"$set": {"status": "applying"}})
    if not rec:
        return await db.online_payments.find_one({"reference": reference}, {"_id": 0})
    inv = await db.invoices.find_one({"id": rec["invoice_id"]})
    bank = await _account_by_code(rec["entity_id"], "1000")
    ar = await _account_by_code(rec["entity_id"], "1100")
    paid = money((data.get("amount") or 0) / 100)
    outstanding = money(inv["total"] - inv.get("amount_paid", 0))
    amount = min(paid, outstanding)
    if amount > 0 and bank and ar:
        sys_user = {"id": "system", "full_name": "Paystack"}
        await _apply_invoice_payment(rec["entity_id"], inv, amount, datetime.now(timezone.utc).date().isoformat(),
                                     bank, ar, "card", f"Paystack {reference}", sys_user)
    await db.online_payments.update_one({"reference": reference}, {"$set": {
        "status": "applied", "paid_amount": paid, "applied_amount": amount,
        "paid_at": datetime.now(timezone.utc).isoformat()}})
    return await db.online_payments.find_one({"reference": reference}, {"_id": 0})


@api.get("/public/pay/verify/{reference}")
async def public_pay_verify(reference: str):
    rec = await db.online_payments.find_one({"reference": reference}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="Payment not found")
    if rec["status"] == "pending":
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(f"https://api.paystack.co/transaction/verify/{reference}",
                            headers={"Authorization": f"Bearer {PAYSTACK_SECRET_KEY}"})
        res = r.json()
        if res.get("status") and res["data"]["status"] == "success":
            rec = await _settle_online_payment(reference, res["data"])
        elif res.get("status") and res["data"]["status"] in ("failed", "abandoned"):
            await db.online_payments.update_one({"reference": reference, "status": "pending"}, {"$set": {"status": res["data"]["status"]}})
            rec["status"] = res["data"]["status"]
    entity = await _fetch_entity(rec["entity_id"])
    return {"status": "success" if rec["status"] == "applied" else rec["status"],
            "invoice_number": rec["invoice_number"], "amount": rec.get("paid_amount", rec["amount"]),
            "currency": rec["currency"], "entity_name": entity.get("name"), "brand_color": _brand_color(entity)}


@api.post("/paystack/webhook")
async def paystack_webhook(request: Request):
    body = await request.body()
    sig = request.headers.get("x-paystack-signature") or ""
    expected = hmac.new(PAYSTACK_SECRET_KEY.encode(), body, hashlib.sha512).hexdigest()
    if not PAYSTACK_SECRET_KEY or not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=401, detail="Invalid signature")
    event = json.loads(body or b"{}")
    if event.get("event") == "charge.success":
        ref = event.get("data", {}).get("reference")
        if ref and await db.online_payments.find_one({"reference": ref}):
            await _settle_online_payment(ref, event["data"])
    return {"status": "ok"}


@api.get("/payments/online-status")
async def online_payments_status(user: dict = Depends(current_user)):
    return {"enabled": bool(PAYSTACK_SECRET_KEY)}




# ===========================================================================
# Purchase Orders & Sales Orders (commitments — no ledger posting until convert)
# ===========================================================================
class OrderLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str
    tax_rate_id: Optional[str] = None
    inventory_item_id: Optional[str] = None
    product_id: Optional[str] = None


class OrderInput(BaseModel):
    contact_id: str
    order_number: Optional[str] = ""
    order_date: str
    delivery_date: Optional[str] = ""
    currency: str = "ZAR"
    exchange_rate: float = 1.0
    reference: Optional[str] = ""
    status: str = "draft"  # draft/sent/cancelled
    lines: List[OrderLineInput]


async def _build_order(entity_id, body, prefix, coll):
    contact = await db.contacts.find_one({"id": body.contact_id, "entity_id": entity_id})
    if not contact:
        raise HTTPException(status_code=400, detail="Invalid contact")
    if not body.lines:
        raise HTTPException(status_code=400, detail="Add at least one line")
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, [InvoiceLineInput(**l.model_dump()) for l in body.lines])
    number = body.order_number or await _next_number(entity_id, coll, prefix)
    return {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": body.contact_id,
        "order_number": number, "order_date": body.order_date, "delivery_date": body.delivery_date or "",
        "issue_date": body.order_date, "due_date": body.delivery_date or body.order_date,
        "currency": body.currency,
        "exchange_rate": (body.exchange_rate if body.currency != "ZAR" and body.exchange_rate > 0 else 1.0),
        "reference": body.reference or "", "status": body.status if body.status in ("draft", "sent", "cancelled") else "draft",
        "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "converted_id": None, "converted_number": None, "created_at": datetime.now(timezone.utc).isoformat(),
    }, number


async def _list_orders(entity_id, coll, status):
    q = {"entity_id": entity_id}
    if status and status != "all":
        q["status"] = status
    orders = await coll.find(q, {"_id": 0}).to_list(3000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    for o in orders:
        o["contact_name"] = contacts.get(o["contact_id"], {}).get("name", "—")
    orders.sort(key=lambda o: (o["order_date"], o["order_number"]), reverse=True)
    return orders


# ---- Purchase Orders ----
@api.get("/entities/{entity_id}/purchase-orders")
async def list_purchase_orders(entity_id: str, status: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _list_orders(entity_id, db.purchase_orders, status)


@api.get("/entities/{entity_id}/purchase-orders/{order_id}")
async def get_purchase_order(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    o = await db.purchase_orders.find_one({"id": order_id, "entity_id": entity_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    o["contact"] = await db.contacts.find_one({"id": o["contact_id"]}, {"_id": 0})
    return o


@api.post("/entities/{entity_id}/purchase-orders")
async def create_purchase_order(entity_id: str, body: OrderInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    doc, number = await _build_order(entity_id, body, "PO", db.purchase_orders)
    await db.purchase_orders.insert_one({**doc})
    doc.pop("_id", None)
    await _audit(entity_id, user, "create", "purchase_orders", doc["id"], number, f"{doc['status']} · total {doc['total']}")
    return doc


@api.put("/entities/{entity_id}/purchase-orders/{order_id}")
async def update_purchase_order(entity_id: str, order_id: str, body: OrderInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.purchase_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if existing["status"] in ("billed", "cancelled"):
        raise HTTPException(status_code=400, detail="This order can no longer be edited")
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, [InvoiceLineInput(**l.model_dump()) for l in body.lines])
    await db.purchase_orders.update_one({"id": order_id}, {"$set": {
        "contact_id": body.contact_id, "order_date": body.order_date, "delivery_date": body.delivery_date or "",
        "issue_date": body.order_date, "due_date": body.delivery_date or body.order_date, "currency": body.currency,
        "exchange_rate": (body.exchange_rate if body.currency != "ZAR" and body.exchange_rate > 0 else 1.0),
        "reference": body.reference or "", "status": body.status, "lines": computed,
        "subtotal": subtotal, "tax_total": tax_total, "total": total}})
    return await db.purchase_orders.find_one({"id": order_id}, {"_id": 0})


@api.post("/entities/{entity_id}/purchase-orders/{order_id}/status")
async def set_purchase_order_status(entity_id: str, order_id: str, body: dict, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    new_status = body.get("status")
    if new_status not in ("draft", "sent", "cancelled"):
        raise HTTPException(status_code=400, detail="Invalid status")
    o = await db.purchase_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not o:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    await db.purchase_orders.update_one({"id": order_id}, {"$set": {"status": new_status}})
    await _audit(entity_id, user, new_status, "purchase_orders", order_id, o["order_number"], f"PO → {new_status}")
    return {"ok": True}


@api.post("/entities/{entity_id}/purchase-orders/{order_id}/convert")
async def convert_purchase_order(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    o = await db.purchase_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not o:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if o.get("converted_id"):
        raise HTTPException(status_code=400, detail="This order was already converted to a bill")
    if o["status"] == "cancelled":
        raise HTTPException(status_code=400, detail="Cancelled orders cannot be converted")
    line_inputs = [BillLineInput(description=l["description"], quantity=l["quantity"], unit_price=l["unit_price"],
                                 account_id=l["account_id"], tax_rate_id=l.get("tax_rate_id")) for l in o["lines"]]
    computed, subtotal, tax_total, total = await _compute_bill(entity_id, line_inputs)
    number = await _next_number(entity_id, db.bills, "BILL")
    today = datetime.now(timezone.utc).date().isoformat()
    bill = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": o["contact_id"],
        "bill_number": number, "issue_date": today, "due_date": _plus_days_iso(today, 30),
        "currency": o.get("currency", "ZAR"), "exchange_rate": o.get("exchange_rate", 1.0),
        "reference": o.get("reference", "") or f"From {o['order_number']}", "status": "draft",
        "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None, "purchase_order_id": o["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.bills.insert_one({**bill})
    await db.purchase_orders.update_one({"id": order_id}, {"$set": {"status": "billed", "converted_id": bill["id"], "converted_number": number}})
    await _audit(entity_id, user, "convert", "purchase_orders", order_id, o["order_number"], f"Converted → bill {number}")
    return {"ok": True, "bill_id": bill["id"], "bill_number": number}


@api.get("/entities/{entity_id}/purchase-orders/{order_id}/pdf")
async def purchase_order_pdf(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    o = await db.purchase_orders.find_one({"id": order_id, "entity_id": entity_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    entity = await _fetch_entity(entity_id)
    contact = await db.contacts.find_one({"id": o["contact_id"]}, {"_id": 0})
    return _invoice_pdf(entity, contact, o, kind="purchase_order")


@api.delete("/entities/{entity_id}/purchase-orders/{order_id}")
async def delete_purchase_order(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    o = await db.purchase_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not o:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if o.get("converted_id"):
        raise HTTPException(status_code=400, detail="Cannot delete a converted order")
    await db.purchase_orders.delete_one({"id": order_id})
    return {"ok": True}


# ---- Sales Orders ----
@api.get("/entities/{entity_id}/sales-orders")
async def list_sales_orders(entity_id: str, status: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    return await _list_orders(entity_id, db.sales_orders, status)


@api.get("/entities/{entity_id}/sales-orders/{order_id}")
async def get_sales_order(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    o = await db.sales_orders.find_one({"id": order_id, "entity_id": entity_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Sales order not found")
    o["contact"] = await db.contacts.find_one({"id": o["contact_id"]}, {"_id": 0})
    return o


@api.post("/entities/{entity_id}/sales-orders")
async def create_sales_order(entity_id: str, body: OrderInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    doc, number = await _build_order(entity_id, body, "SO", db.sales_orders)
    await db.sales_orders.insert_one({**doc})
    doc.pop("_id", None)
    await _audit(entity_id, user, "create", "sales_orders", doc["id"], number, f"{doc['status']} · total {doc['total']}")
    return doc


@api.put("/entities/{entity_id}/sales-orders/{order_id}")
async def update_sales_order(entity_id: str, order_id: str, body: OrderInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    existing = await db.sales_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Sales order not found")
    if existing["status"] in ("invoiced", "cancelled"):
        raise HTTPException(status_code=400, detail="This order can no longer be edited")
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, [InvoiceLineInput(**l.model_dump()) for l in body.lines])
    await db.sales_orders.update_one({"id": order_id}, {"$set": {
        "contact_id": body.contact_id, "order_date": body.order_date, "delivery_date": body.delivery_date or "",
        "issue_date": body.order_date, "due_date": body.delivery_date or body.order_date, "currency": body.currency,
        "exchange_rate": (body.exchange_rate if body.currency != "ZAR" and body.exchange_rate > 0 else 1.0),
        "reference": body.reference or "", "status": body.status, "lines": computed,
        "subtotal": subtotal, "tax_total": tax_total, "total": total}})
    return await db.sales_orders.find_one({"id": order_id}, {"_id": 0})


@api.post("/entities/{entity_id}/sales-orders/{order_id}/status")
async def set_sales_order_status(entity_id: str, order_id: str, body: dict, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    new_status = body.get("status")
    if new_status not in ("draft", "sent", "cancelled"):
        raise HTTPException(status_code=400, detail="Invalid status")
    o = await db.sales_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not o:
        raise HTTPException(status_code=404, detail="Sales order not found")
    await db.sales_orders.update_one({"id": order_id}, {"$set": {"status": new_status}})
    await _audit(entity_id, user, new_status, "sales_orders", order_id, o["order_number"], f"SO → {new_status}")
    return {"ok": True}


@api.post("/entities/{entity_id}/sales-orders/{order_id}/convert")
async def convert_sales_order(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    o = await db.sales_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not o:
        raise HTTPException(status_code=404, detail="Sales order not found")
    if o.get("converted_id"):
        raise HTTPException(status_code=400, detail="This order was already converted to an invoice")
    if o["status"] == "cancelled":
        raise HTTPException(status_code=400, detail="Cancelled orders cannot be converted")
    line_inputs = [InvoiceLineInput(description=l["description"], quantity=l["quantity"], unit_price=l["unit_price"],
                                    account_id=l["account_id"], tax_rate_id=l.get("tax_rate_id")) for l in o["lines"]]
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, line_inputs)
    number = await _next_number(entity_id, db.invoices, "INV")
    today = datetime.now(timezone.utc).date().isoformat()
    inv = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": o["contact_id"],
        "invoice_number": number, "issue_date": today, "due_date": _plus_days_iso(today, 30),
        "currency": o.get("currency", "ZAR"), "exchange_rate": o.get("exchange_rate", 1.0),
        "reference": o.get("reference", "") or f"From {o['order_number']}", "status": "draft",
        "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None, "sales_order_id": o["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.invoices.insert_one({**inv})
    await db.sales_orders.update_one({"id": order_id}, {"$set": {"status": "invoiced", "converted_id": inv["id"], "converted_number": number}})
    await _audit(entity_id, user, "convert", "sales_orders", order_id, o["order_number"], f"Converted → invoice {number}")
    return {"ok": True, "invoice_id": inv["id"], "invoice_number": number}


@api.get("/entities/{entity_id}/sales-orders/{order_id}/pdf")
async def sales_order_pdf(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    o = await db.sales_orders.find_one({"id": order_id, "entity_id": entity_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Sales order not found")
    entity = await _fetch_entity(entity_id)
    contact = await db.contacts.find_one({"id": o["contact_id"]}, {"_id": 0})
    return _invoice_pdf(entity, contact, o, kind="sales_order")


@api.delete("/entities/{entity_id}/sales-orders/{order_id}")
async def delete_sales_order(entity_id: str, order_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    o = await db.sales_orders.find_one({"id": order_id, "entity_id": entity_id})
    if not o:
        raise HTTPException(status_code=404, detail="Sales order not found")
    if o.get("converted_id"):
        raise HTTPException(status_code=400, detail="Cannot delete a converted order")
    await db.sales_orders.delete_one({"id": order_id})
    return {"ok": True}


# ===========================================================================
# Project Tracking & Invoicing
# ===========================================================================
class ProjectInput(BaseModel):
    name: str
    code: Optional[str] = ""
    contact_id: Optional[str] = None
    status: str = "active"  # active/completed/archived
    budget_amount: float = 0
    start_date: Optional[str] = ""
    end_date: Optional[str] = ""
    description: Optional[str] = ""


class TimeEntryInput(BaseModel):
    date: str
    description: str
    hours: float
    rate: float = 0
    billable: bool = True


class ProjectCostInput(BaseModel):
    date: str
    description: str
    amount: float
    billable: bool = True


class ProjectInvoiceInput(BaseModel):
    account_id: str
    tax_rate_id: Optional[str] = None
    issue_date: str
    due_date: str


async def _project_or_404(entity_id, project_id):
    p = await db.projects.find_one({"id": project_id, "entity_id": entity_id}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


@api.get("/entities/{entity_id}/projects")
async def list_projects(entity_id: str, status: Optional[str] = None, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    q = {"entity_id": entity_id}
    if status and status != "all":
        q["status"] = status
    projects = await db.projects.find(q, {"_id": 0}).to_list(2000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    for p in projects:
        p["contact_name"] = contacts.get(p.get("contact_id"), {}).get("name", "—")
        te = await db.time_entries.find({"project_id": p["id"]}, {"_id": 0}).to_list(5000)
        costs = await db.project_costs.find({"project_id": p["id"]}, {"_id": 0}).to_list(5000)
        p["actual_cost"] = money(sum(c["amount"] for c in costs))
        p["billable_value"] = money(sum(t["hours"] * t["rate"] for t in te if t.get("billable")) + sum(c["amount"] for c in costs if c.get("billable")))
    projects.sort(key=lambda p: (p["status"] != "active", p["name"].lower()))
    return projects


@api.post("/entities/{entity_id}/projects")
async def create_project(entity_id: str, body: ProjectInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, **body.model_dump(),
           "created_at": datetime.now(timezone.utc).isoformat()}
    await db.projects.insert_one({**doc})
    doc.pop("_id", None)
    await _audit(entity_id, user, "create", "projects", doc["id"], doc["name"], f"Budget {doc['budget_amount']}")
    return doc


@api.put("/entities/{entity_id}/projects/{project_id}")
async def update_project(entity_id: str, project_id: str, body: ProjectInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    await _project_or_404(entity_id, project_id)
    await db.projects.update_one({"id": project_id}, {"$set": body.model_dump()})
    return await db.projects.find_one({"id": project_id}, {"_id": 0})


@api.delete("/entities/{entity_id}/projects/{project_id}")
async def delete_project(entity_id: str, project_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    await _project_or_404(entity_id, project_id)
    await db.time_entries.delete_many({"project_id": project_id})
    await db.project_costs.delete_many({"project_id": project_id})
    await db.projects.delete_one({"id": project_id})
    return {"ok": True}


@api.get("/entities/{entity_id}/projects/{project_id}/summary")
async def project_summary(entity_id: str, project_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    p = await _project_or_404(entity_id, project_id)
    te = await db.time_entries.find({"project_id": project_id}, {"_id": 0}).to_list(5000)
    costs = await db.project_costs.find({"project_id": project_id}, {"_id": 0}).to_list(5000)
    te.sort(key=lambda t: t["date"], reverse=True)
    costs.sort(key=lambda c: c["date"], reverse=True)
    total_hours = sum(t["hours"] for t in te)
    time_value = sum(t["hours"] * t["rate"] for t in te if t.get("billable"))
    cost_total = sum(c["amount"] for c in costs)
    billable_cost = sum(c["amount"] for c in costs if c.get("billable"))
    unbilled_time = sum(t["hours"] * t["rate"] for t in te if t.get("billable") and not t.get("invoiced"))
    unbilled_cost = sum(c["amount"] for c in costs if c.get("billable") and not c.get("invoiced"))
    invoiced_time = sum(t["hours"] * t["rate"] for t in te if t.get("invoiced"))
    invoiced_cost = sum(c["amount"] for c in costs if c.get("invoiced"))
    actual = money(time_value + cost_total)
    budget = money(p.get("budget_amount", 0))
    return {
        "project": p, "time_entries": te, "costs": costs,
        "total_hours": money(total_hours), "time_value": money(time_value),
        "cost_total": money(cost_total), "billable_cost": money(billable_cost),
        "billable_value": money(time_value + billable_cost),
        "unbilled_value": money(unbilled_time + unbilled_cost),
        "invoiced_value": money(invoiced_time + invoiced_cost),
        "budget": budget, "actual": actual, "variance": money(budget - actual),
        "budget_used_pct": (round(actual / budget * 100, 1) if budget > 0 else None),
    }


@api.post("/entities/{entity_id}/projects/{project_id}/time")
async def add_time_entry(entity_id: str, project_id: str, body: TimeEntryInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    await _project_or_404(entity_id, project_id)
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, "project_id": project_id, **body.model_dump(),
           "invoiced": False, "invoice_id": None, "user_name": user.get("full_name"),
           "created_at": datetime.now(timezone.utc).isoformat()}
    await db.time_entries.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.delete("/entities/{entity_id}/projects/{project_id}/time/{entry_id}")
async def delete_time_entry(entity_id: str, project_id: str, entry_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    e = await db.time_entries.find_one({"id": entry_id, "project_id": project_id})
    if not e:
        raise HTTPException(status_code=404, detail="Time entry not found")
    if e.get("invoiced"):
        raise HTTPException(status_code=400, detail="Cannot delete an invoiced time entry")
    await db.time_entries.delete_one({"id": entry_id})
    return {"ok": True}


@api.post("/entities/{entity_id}/projects/{project_id}/costs")
async def add_project_cost(entity_id: str, project_id: str, body: ProjectCostInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    await _project_or_404(entity_id, project_id)
    doc = {"id": str(uuid.uuid4()), "entity_id": entity_id, "project_id": project_id, **body.model_dump(),
           "invoiced": False, "invoice_id": None, "created_at": datetime.now(timezone.utc).isoformat()}
    await db.project_costs.insert_one({**doc})
    doc.pop("_id", None)
    return doc


@api.delete("/entities/{entity_id}/projects/{project_id}/costs/{cost_id}")
async def delete_project_cost(entity_id: str, project_id: str, cost_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    c = await db.project_costs.find_one({"id": cost_id, "project_id": project_id})
    if not c:
        raise HTTPException(status_code=404, detail="Cost not found")
    if c.get("invoiced"):
        raise HTTPException(status_code=400, detail="Cannot delete an invoiced cost")
    await db.project_costs.delete_one({"id": cost_id})
    return {"ok": True}


@api.post("/entities/{entity_id}/projects/{project_id}/invoice")
async def invoice_project(entity_id: str, project_id: str, body: ProjectInvoiceInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "bookkeeper")
    p = await _project_or_404(entity_id, project_id)
    if not p.get("contact_id"):
        raise HTTPException(status_code=400, detail="Assign a client to this project before invoicing.")
    te = await db.time_entries.find({"project_id": project_id, "billable": True, "invoiced": {"$ne": True}}, {"_id": 0}).to_list(5000)
    costs = await db.project_costs.find({"project_id": project_id, "billable": True, "invoiced": {"$ne": True}}, {"_id": 0}).to_list(5000)
    if not te and not costs:
        raise HTTPException(status_code=400, detail="Nothing unbilled to invoice on this project.")
    lines = []
    for t in sorted(te, key=lambda x: x["date"]):
        lines.append(InvoiceLineInput(description=f"{t['date']} — {t['description']} ({t['hours']}h)",
                                      quantity=t["hours"], unit_price=t["rate"], account_id=body.account_id, tax_rate_id=body.tax_rate_id))
    for c in sorted(costs, key=lambda x: x["date"]):
        lines.append(InvoiceLineInput(description=f"{c['date']} — {c['description']}",
                                      quantity=1, unit_price=c["amount"], account_id=body.account_id, tax_rate_id=body.tax_rate_id))
    computed, subtotal, tax_total, total = await _compute_invoice(entity_id, lines)
    number = await _next_number(entity_id, db.invoices, "INV")
    inv = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "contact_id": p["contact_id"],
        "invoice_number": number, "issue_date": body.issue_date, "due_date": body.due_date,
        "currency": "ZAR", "exchange_rate": 1.0, "reference": f"Project: {p['name']}", "status": "draft",
        "lines": computed, "subtotal": subtotal, "tax_total": tax_total, "total": total,
        "amount_paid": 0.0, "journal_entry_id": None, "project_id": project_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.invoices.insert_one({**inv})
    await db.time_entries.update_many({"project_id": project_id, "billable": True, "invoiced": {"$ne": True}},
                                      {"$set": {"invoiced": True, "invoice_id": inv["id"]}})
    await db.project_costs.update_many({"project_id": project_id, "billable": True, "invoiced": {"$ne": True}},
                                       {"$set": {"invoiced": True, "invoice_id": inv["id"]}})
    await _audit(entity_id, user, "invoice", "projects", project_id, p["name"], f"Draft invoice {number} · total {total}")
    return {"ok": True, "invoice_id": inv["id"], "invoice_number": number, "total": total}


# ===========================================================================
# Prior-Year / Opening Balances Import
# ===========================================================================
class OpeningBalanceRow(BaseModel):
    account_id: Optional[str] = None
    account_code: Optional[str] = ""
    debit: float = 0
    credit: float = 0


class OpeningBalancesInput(BaseModel):
    as_of_date: str
    rows: List[OpeningBalanceRow]


@api.get("/entities/{entity_id}/opening-balances")
async def get_opening_balances(entity_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    je = await db.journal_entries.find_one({"entity_id": entity_id, "source_type": "opening_balance"}, {"_id": 0})
    return je or {}


@api.post("/entities/{entity_id}/opening-balances")
async def post_opening_balances(entity_id: str, body: OpeningBalancesInput, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)
    by_id = {a["id"]: a for a in accounts}
    by_code = {a["code"]: a for a in accounts}
    lines, total_debit, total_credit = [], 0.0, 0.0
    for r in body.rows:
        acc = by_id.get(r.account_id) or by_code.get((r.account_code or "").strip())
        if not acc:
            continue
        debit = money(r.debit or 0)
        credit = money(r.credit or 0)
        if debit == 0 and credit == 0:
            continue
        total_debit += debit
        total_credit += credit
        lines.append({"id": str(uuid.uuid4()), "account_id": acc["id"], "account_code": acc["code"],
                      "account_name": acc["name"], "debit": debit, "credit": credit,
                      "description": "Opening balance", "contact_id": None, "tracking_category_id": None})
    if not lines:
        raise HTTPException(status_code=400, detail="No valid account rows to import.")
    diff = money(total_debit - total_credit)
    if abs(diff) > 0.009:
        retained = by_code.get("3000") or by_code.get("3300")
        if not retained:
            raise HTTPException(status_code=400, detail="Opening balances do not balance and no Retained Earnings (3000) account exists to absorb the difference.")
        if diff > 0:
            lines.append({"id": str(uuid.uuid4()), "account_id": retained["id"], "account_code": retained["code"],
                          "account_name": retained["name"], "debit": 0.0, "credit": diff,
                          "description": "Opening balance equity (auto-balance)", "contact_id": None, "tracking_category_id": None})
            total_credit += diff
        else:
            lines.append({"id": str(uuid.uuid4()), "account_id": retained["id"], "account_code": retained["code"],
                          "account_name": retained["name"], "debit": -diff, "credit": 0.0,
                          "description": "Opening balance equity (auto-balance)", "contact_id": None, "tracking_category_id": None})
            total_debit += -diff
    je_total = money(max(total_debit, total_credit))
    await db.journal_entries.delete_many({"entity_id": entity_id, "source_type": "opening_balance"})
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": body.as_of_date,
        "reference": "OPENING", "narration": f"Opening balances as at {body.as_of_date}",
        "source_type": "opening_balance", "source_id": None, "created_by": user["id"],
        "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": je_total, "total_credit": je_total, "lines": lines,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.journal_entries.insert_one({**je})
    await _audit(entity_id, user, "opening_balance", "journal_entries", je["id"], "OPENING", f"{len(lines)} lines · {je_total}")
    return {"ok": True, "lines": len(lines), "total": je_total, "as_of_date": body.as_of_date}


@api.post("/entities/{entity_id}/opening-balances/ai-extract")
async def ai_extract_opening_balances(entity_id: str, file: UploadFile = File(...), user: dict = Depends(current_user)):
    """Read a prior-year trial balance / financial statement PDF with AI and
    map each line to this company's chart of accounts for review."""
    await require_entity_access(user, entity_id, "accountant")
    is_pdf = (file.content_type or "") == "application/pdf" or (file.filename or "").lower().endswith(".pdf")
    if not is_pdf:
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="PDF too large (max 15MB).")
    prompt = (
        "This PDF is a trial balance or financial statement prepared by an accountant. Extract every ledger "
        "account line and return ONLY a JSON object: {\"as_of_date\": \"YYYY-MM-DD\", \"rows\": [ {\"account_name\": string, "
        "\"account_code\": string, \"debit\": number, \"credit\": number} ] }. Put the closing balance of each account into "
        "debit OR credit (never both) as a positive number; use 0 for the other. Use \"\" if a code is not shown. "
        "Amounts are plain numbers with no symbols or thousands separators.")
    try:
        raw = await generate_text(
            prompt,
            "You extract trial-balance data from accounting PDFs and reply with strict JSON only.",
            file_data=data,
            file_name=file.filename or "opening-balances.pdf",
            mime_type="application/pdf",
        )
    except Exception as e:
        logger.error("AI opening-balance extract failed: %s", e)
        raise HTTPException(status_code=502, detail="Could not read the PDF with AI. Please try again or enter balances manually.")
    parsed = _parse_json_block(raw)
    if not parsed:
        raise HTTPException(status_code=422, detail="The AI could not extract a trial balance from this PDF.")
    accounts = await db.chart_of_accounts.find({"entity_id": entity_id}, {"_id": 0}).to_list(1000)
    by_code = {a["code"]: a for a in accounts}
    by_name = {a["name"].lower(): a for a in accounts}

    def _match(name, code):
        code = (code or "").strip()
        if code and code in by_code:
            return by_code[code]
        nm = (name or "").strip().lower()
        if nm in by_name:
            return by_name[nm]
        for a in accounts:
            if nm and (nm in a["name"].lower() or a["name"].lower() in nm):
                return a
        return None

    def _num(v):
        try:
            return float(v or 0)
        except Exception:
            return 0.0

    out_rows = []
    for r in (parsed.get("rows") or []):
        acc = _match(r.get("account_name"), r.get("account_code"))
        out_rows.append({
            "account_name": r.get("account_name") or "", "account_code": r.get("account_code") or "",
            "debit": _num(r.get("debit")), "credit": _num(r.get("credit")),
            "matched_account_id": (acc or {}).get("id"),
            "matched_account_label": (f"{acc['code']} — {acc['name']}" if acc else None),
        })
    return {"as_of_date": _safe_iso_date(parsed.get("as_of_date")) or "", "rows": out_rows}


# ---------------------------------------------------------------------------
# Startup: indexes + seeding
# ---------------------------------------------------------------------------
async def seed():
    await db.users.create_index("email", unique=True)
    await db.entities.create_index("id", unique=True)
    await db.chart_of_accounts.create_index([("entity_id", 1), ("code", 1)])
    await db.journal_entries.create_index([("entity_id", 1), ("date", 1)])
    await db.user_entity_roles.create_index([("user_id", 1), ("entity_id", 1)])

    # Seed entities
    existing = await db.entities.count_documents({})
    entity_ids = {}
    if existing == 0:
        group_id = None
        # create subsidiaries + group, link parent
        created = []
        for e in HAPO_ENTITIES:
            eid = str(uuid.uuid4())
            entity_ids[e["name"]] = eid
            created.append({**e, "id": eid})
        group_id = entity_ids.get("Hapo Group")
        for c in created:
            c["base_currency"] = "ZAR"
            c["tax_number"] = ""
            c["fiscal_year_start"] = "03-01"
            c["parent_entity_id"] = None if c["entity_type"] == "holding" else group_id
            await db.entities.insert_one(c)
        # Standard COA per entity
        for name, eid in entity_ids.items():
            docs = []
            for code, aname, atype, asub in STANDARD_COA:
                docs.append({
                    "id": str(uuid.uuid4()), "entity_id": eid, "code": code, "name": aname,
                    "account_type": atype, "account_subtype": asub, "is_group_account": False,
                    "tax_rate_id": None, "is_active": True,
                })
            if docs:
                await db.chart_of_accounts.insert_many(docs)
        logger.info("Seeded %d entities with standard COA", len(entity_ids))
    else:
        ents = await db.entities.find({}, {"_id": 0}).to_list(100)
        entity_ids = {e["name"]: e["id"] for e in ents}

    # Seed admin (owner on all entities)
    admin_id = await _ensure_bootstrap_admin()
    # ensure owner role on all entities
    all_ents = await db.entities.find({}, {"_id": 0}).to_list(100)
    for e in all_ents:
        exists = await db.user_entity_roles.find_one({"user_id": admin_id, "entity_id": e["id"]})
        if not exists:
            await db.user_entity_roles.insert_one({"user_id": admin_id, "entity_id": e["id"], "role": "owner"})
    admin_email = os.environ["ADMIN_EMAIL"].strip().lower()
    await db.users.update_one({"email": admin_email}, {"$set": {"is_super_admin": True}})

    # Seed default tax rates per entity (South African VAT)
    await db.invoices.create_index([("entity_id", 1), ("invoice_number", 1)])
    await db.bills.create_index([("entity_id", 1), ("bill_number", 1)])
    await db.contacts.create_index([("entity_id", 1)])
    for e in all_ents:
        if await db.tax_rates.count_documents({"entity_id": e["id"]}) == 0:
            await db.tax_rates.insert_many([
                {"id": str(uuid.uuid4()), "entity_id": e["id"], "name": "VAT 15%",
                 "rate_percent": 15.0, "tax_type": "output", "is_active": True},
                {"id": str(uuid.uuid4()), "entity_id": e["id"], "name": "Zero-Rated 0%",
                 "rate_percent": 0.0, "tax_type": "output", "is_active": True},
            ])


async def _ensure_bootstrap_admin():
    admin_email = os.environ["ADMIN_EMAIL"].strip().lower()
    admin = await db.users.find_one({"email": admin_email})
    if admin:
        return str(admin["_id"])

    admin_pw = os.environ["ADMIN_PASSWORD"]
    if admin_pw.strip().lower().startswith(
        ("replace-with-", "change-me", "changeme", "your-")
    ):
        raise RuntimeError(
            "ADMIN_PASSWORD must be replaced with a unique bootstrap password."
        )
    admin_name = os.environ.get("ADMIN_NAME", "Admin")
    result = await db.users.insert_one({
        "email": admin_email,
        "full_name": admin_name,
        "password_hash": hash_password(admin_pw),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return str(result.inserted_id)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _storage_ready
    _storage_ready = False
    get_jwt_secret()
    validate_cloud_run_config()
    await db.connect()
    try:
        await seed()
        try:
            init_storage()
            _storage_ready = True
            logger.info("Object storage initialized")
        except Exception as e:
            _storage_ready = False
            logger.error(f"Storage init failed: {e}")
        await scheduled_jobs.start()
        yield
    finally:
        await scheduled_jobs.stop()
        _storage_ready = False
        await db.close()


scheduled_jobs = BackgroundScheduler(db.cron_runs, enabled=HAPO_SCHEDULER_ENABLED)
scheduled_jobs.configure({
    "recurring-invoices": lambda scheduled_for: _run_due_recurring(scheduled_for),
    "recurring-bills": lambda scheduled_for: _run_due_recurring_bills(scheduled_for),
    "asset-depreciation": lambda scheduled_for: _run_due_depreciation(scheduled_for),
    "payment-reminders": lambda scheduled_for: _run_payment_reminders(as_of=scheduled_for),
    "customer-statements": lambda scheduled_for: _run_monthly_statements(scheduled_for),
})


app = FastAPI(title="Hapo Books", lifespan=lifespan)
app.include_router(api)

cors_origins = _configured_cors_origins()

# Wrap FastAPI so CORS headers are also applied to unhandled error responses.
app = CORSMiddleware(
    app=app,
    allow_origins=sorted(cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import os
import io
import uuid
import hmac
import asyncio
import calendar
import logging
from datetime import datetime, timezone, date, timedelta
from typing import List, Optional

from fastapi import FastAPI, APIRouter, Depends, HTTPException, Request, Response, Query, UploadFile, File, Header
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import StreamingResponse
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, EmailStr
from bson import ObjectId

from auth import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    get_current_user_from_db,
)
from seed_data import HAPO_ENTITIES, STANDARD_COA
from storage import init_storage, put_object, get_object, APP_NAME

# ---------------------------------------------------------------------------
# DB setup
# ---------------------------------------------------------------------------
mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]

app = FastAPI(title="Hapo Group Accounting Platform")
api = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("hapo")

ROLE_RANK = {"viewer": 1, "bookkeeper": 2, "accountant": 3, "admin": 4, "owner": 5}
WEBHOOK_CRON_SECRET = os.environ.get("WEBHOOK_CRON_SECRET", "")


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class RegisterInput(BaseModel):
    email: EmailStr
    password: str
    full_name: str


class LoginInput(BaseModel):
    email: EmailStr
    password: str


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
    role = await user_role_for_entity(user["id"], entity_id)
    if not role:
        raise HTTPException(status_code=403, detail="No access to this entity")
    if ROLE_RANK.get(role, 0) < ROLE_RANK.get(min_role, 0):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return role


def set_auth_cookies(response: Response, access: str, refresh: str):
    response.set_cookie("access_token", access, httponly=True, secure=True, samesite="none", max_age=43200, path="/")
    response.set_cookie("refresh_token", refresh, httponly=True, secure=True, samesite="none", max_age=604800, path="/")


def money(v) -> float:
    return round(float(v or 0), 2)


# ---------------------------------------------------------------------------
# Auth endpoints
# ---------------------------------------------------------------------------
@api.post("/auth/register")
async def register(body: RegisterInput, response: Response):
    email = body.email.lower().strip()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    doc = {
        "email": email,
        "full_name": body.full_name,
        "password_hash": hash_password(body.password),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.users.insert_one(doc)
    uid = str(res.inserted_id)
    # New self-registered users get viewer role on all entities by default
    entities = await db.entities.find({}, {"_id": 0}).to_list(100)
    for e in entities:
        await db.user_entity_roles.insert_one({"user_id": uid, "entity_id": e["id"], "role": "viewer"})
    access, refresh = create_access_token(uid, email), create_refresh_token(uid)
    set_auth_cookies(response, access, refresh)
    return {"id": uid, "email": email, "full_name": body.full_name, "access_token": access}


@api.post("/auth/login")
async def login(body: LoginInput, response: Response):
    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    uid = str(user["_id"])
    access, refresh = create_access_token(uid, email), create_refresh_token(uid)
    set_auth_cookies(response, access, refresh)
    return {"id": uid, "email": email, "full_name": user.get("full_name"), "access_token": access}


@api.post("/auth/logout")
async def logout(response: Response, user: dict = Depends(current_user)):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")
    return {"ok": True}


@api.get("/auth/me")
async def me(user: dict = Depends(current_user)):
    return user


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------
@api.get("/entities")
async def list_entities(user: dict = Depends(current_user)):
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
# Company logos (Emergent object storage)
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
        f"Chart of Accounts", _entity_name(entity),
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
    name: str
    type: str = "customer"  # customer/supplier/both
    email: Optional[str] = ""
    phone: Optional[str] = ""
    billing_address: Optional[str] = ""
    tax_number: Optional[str] = ""
    default_currency: str = "ZAR"


class InvoiceLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str
    tax_rate_id: Optional[str] = None
    inventory_item_id: Optional[str] = None


class InvoiceInput(BaseModel):
    contact_id: str
    invoice_number: Optional[str] = ""
    issue_date: str
    due_date: str
    currency: str = "ZAR"
    reference: Optional[str] = ""
    status: str = "draft"  # draft/sent
    lines: List[InvoiceLineInput]


class PaymentInput(BaseModel):
    date: str
    amount: float
    bank_account_id: str  # chart_of_accounts id (bank GL)
    method: Optional[str] = "eft"
    reference: Optional[str] = ""


class InviteInput(BaseModel):
    email: EmailStr
    full_name: str
    password: str
    roles: List[dict] = []  # [{entity_id, role}]


class RoleInput(BaseModel):
    user_id: str
    entity_id: str
    role: str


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
    used = await db.invoices.find_one({"entity_id": entity_id, "contact_id": contact_id})
    if used:
        raise HTTPException(status_code=400, detail="Cannot delete a contact with invoices")
    r = await db.contacts.delete_one({"id": contact_id, "entity_id": entity_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Contact not found")
    return {"ok": True}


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
        net = money(l.quantity * l.unit_price)
        rate = rates.get(l.tax_rate_id)
        rate_pct = rate["rate_percent"] if rate else 0.0
        tax = money(net * rate_pct / 100)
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


async def _post_invoice_journal(entity_id: str, invoice: dict, user: dict):
    ar = await _account_by_code(entity_id, "1100")  # Accounts Receivable
    vat = await _account_by_code(entity_id, "2100")  # VAT Output
    if not ar:
        raise HTTPException(status_code=400, detail="Accounts Receivable (1100) account missing")
    lines = [{
        "id": str(uuid.uuid4()), "account_id": ar["id"], "account_code": ar["code"], "account_name": ar["name"],
        "debit": invoice["total"], "credit": 0.0, "description": f"Invoice {invoice['invoice_number']}",
        "contact_id": invoice["contact_id"], "tracking_category_id": None,
    }]
    for l in invoice["lines"]:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": l["account_id"], "account_code": l["account_code"],
            "account_name": l["account_name"], "debit": 0.0, "credit": l["net"],
            "description": l["description"], "contact_id": invoice["contact_id"], "tracking_category_id": None,
        })
    if invoice["tax_total"] > 0 and vat:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": vat["id"], "account_code": vat["code"],
            "account_name": vat["name"], "debit": 0.0, "credit": invoice["tax_total"],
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
    je_total = money(invoice["total"] + cogs_total)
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
        "currency": body.currency, "exchange_rate": 1.0, "reference": body.reference or "",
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
        "reference": body.reference or "", "lines": computed, "subtotal": subtotal,
        "tax_total": tax_total, "total": total, "status": body.status,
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
        raise HTTPException(status_code=400, detail=f"Payment must be between 0 and R{outstanding:,.2f}")
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": body.date,
        "reference": await _next_number(entity_id, db.journal_entries, "PMT"),
        "narration": f"Payment for {inv['invoice_number']}", "source_type": "payment",
        "source_id": inv["id"], "created_by": user["id"], "created_by_name": user.get("full_name"),
        "status": "posted", "total_debit": amount, "total_credit": amount,
        "lines": [
            {"id": str(uuid.uuid4()), "account_id": bank["id"], "account_code": bank["code"],
             "account_name": bank["name"], "debit": amount, "credit": 0.0,
             "description": f"Payment {inv['invoice_number']}", "contact_id": inv["contact_id"], "tracking_category_id": None},
            {"id": str(uuid.uuid4()), "account_id": ar["id"], "account_code": ar["code"],
             "account_name": ar["name"], "debit": 0.0, "credit": amount,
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
    await _audit(entity_id, user, "void", "invoices", invoice_id, inv["invoice_number"], "Voided invoice")
    return {"ok": True}


@api.get("/entities/{entity_id}/invoices/{invoice_id}/pdf")
async def invoice_pdf(entity_id: str, invoice_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id)
    inv = await db.invoices.find_one({"id": invoice_id, "entity_id": entity_id}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    entity = await _fetch_entity(entity_id)
    contact = await db.contacts.find_one({"id": inv["contact_id"]}, {"_id": 0})
    return _invoice_pdf(entity, contact, inv)


def _invoice_pdf(entity, contact, inv, kind="invoice"):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    is_bill = kind == "bill"
    is_quote = kind == "quote"
    if is_bill:
        number = inv["bill_number"]; doc_title = "SUPPLIER BILL"; party_label = "From (Supplier)"; number_label = "Bill #"; due_label = "Due Date"
    elif is_quote:
        number = inv["quote_number"]; doc_title = "QUOTATION"; party_label = "Quote For"; number_label = "Quote #"; due_label = "Valid Until"
    else:
        number = inv["invoice_number"]; doc_title = "TAX INVOICE"; party_label = "Bill To"; number_label = "Invoice #"; due_label = "Due Date"

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=18 * mm, bottomMargin=15 * mm, leftMargin=18 * mm, rightMargin=18 * mm)
    styles = getSampleStyleSheet()
    klein = colors.HexColor(_brand_color(entity))
    title = ParagraphStyle("t", parent=styles["Title"], fontSize=26, textColor=klein, alignment=2)
    company = ParagraphStyle("c", parent=styles["Normal"], fontSize=13, textColor=colors.HexColor("#09090B"), leading=16)
    small = ParagraphStyle("s", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#52525B"), leading=13)
    bold = ParagraphStyle("b", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#09090B"), leading=13)

    logo = _entity_logo_flowable(entity, max_w_mm=45, max_h_mm=22)
    left_cell = [logo, Paragraph(f"<b>{entity['legal_name']}</b><br/>{entity['name']}", company)] if logo else Paragraph(f"<b>{entity['legal_name']}</b><br/>{entity['name']}", company)
    header = Table([[
        left_cell,
        Paragraph(doc_title, title),
    ]], colWidths=[95 * mm, 75 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0)]))

    meta = Table([
        [Paragraph(f"<b>{party_label}</b>", bold), Paragraph(f"<b>{number_label}</b>", bold), Paragraph(number, small)],
        [Paragraph(f"{contact.get('name','') if contact else ''}<br/>{(contact or {}).get('billing_address','') or ''}<br/>{(contact or {}).get('email','') or ''}", small),
         Paragraph("<b>Issue Date</b>", bold), Paragraph(inv["issue_date"], small)],
        ["", Paragraph(f"<b>{due_label}</b>", bold), Paragraph(inv["due_date"], small)],
    ], colWidths=[95 * mm, 35 * mm, 40 * mm])
    meta.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3)]))

    data = [["Description", "Qty", "Unit Price", "VAT %", "Amount"]]
    for l in inv["lines"]:
        data.append([l["description"], f"{l['quantity']:g}", f"R {l['unit_price']:,.2f}",
                     f"{l['tax_rate_percent']:g}%", f"R {l['net']:,.2f}"])
    tbl = Table(data, colWidths=[80 * mm, 18 * mm, 30 * mm, 18 * mm, 24 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), klein), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E4E4E7")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F4F5")]),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    totals = Table([
        ["Subtotal", f"R {inv['subtotal']:,.2f}"],
        ["VAT", f"R {inv['tax_total']:,.2f}"],
        ["Total Due", f"R {inv['total']:,.2f}"],
        ["Paid", f"R {inv.get('amount_paid', 0):,.2f}"],
        ["Balance", f"R {money(inv['total'] - inv.get('amount_paid', 0)):,.2f}"],
    ], colWidths=[35 * mm, 35 * mm], hAlign="RIGHT")
    totals.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 10), ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("LINEABOVE", (0, 2), (-1, 2), 1, klein), ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 2), (-1, 2), klein), ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]))

    elements = [header, Spacer(1, 8 * mm), meta, Spacer(1, 8 * mm), tbl, Spacer(1, 6 * mm), totals]
    doc.build(elements)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf",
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
    # Only users who are owner/admin on at least one entity may view the team
    my_roles = await db.user_entity_roles.find({"user_id": user["id"]}).to_list(100)
    if not any(r["role"] in ("owner", "admin") for r in my_roles):
        raise HTTPException(status_code=403, detail="Only owners/admins can view the team")
    users = await db.users.find({}, {"password_hash": 0}).to_list(1000)
    all_roles = await db.user_entity_roles.find({}).to_list(5000)
    roles_by_user = {}
    for r in all_roles:
        roles_by_user.setdefault(r["user_id"], {})[r["entity_id"]] = r["role"]
    out = []
    for u in users:
        uid = str(u["_id"])
        out.append({"id": uid, "email": u["email"], "full_name": u.get("full_name"),
                    "roles": roles_by_user.get(uid, {})})
    out.sort(key=lambda x: (x["full_name"] or x["email"]).lower())
    return out


async def _assert_can_manage(user: dict, entity_id: str):
    role = await user_role_for_entity(user["id"], entity_id)
    if role not in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="Only owners/admins can manage access for this entity")


@api.post("/team/invite")
async def team_invite(body: InviteInput, user: dict = Depends(current_user)):
    for r in body.roles:
        await _assert_can_manage(user, r["entity_id"])
    if not body.roles:
        raise HTTPException(status_code=400, detail="Assign at least one entity role")
    email = body.email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing:
        uid = str(existing["_id"])
    else:
        res = await db.users.insert_one({
            "email": email, "full_name": body.full_name,
            "password_hash": hash_password(body.password),
            "created_at": datetime.now(timezone.utc).isoformat()})
        uid = str(res.inserted_id)
    for r in body.roles:
        if r["role"] not in ROLE_RANK:
            continue
        await db.user_entity_roles.update_one(
            {"user_id": uid, "entity_id": r["entity_id"]},
            {"$set": {"user_id": uid, "entity_id": r["entity_id"], "role": r["role"]}}, upsert=True)
    return {"id": uid, "email": email, "full_name": body.full_name}


@api.put("/team/roles")
async def set_role(body: RoleInput, user: dict = Depends(current_user)):
    await _assert_can_manage(user, body.entity_id)
    if body.role not in ROLE_RANK:
        raise HTTPException(status_code=400, detail="Invalid role")
    await db.user_entity_roles.update_one(
        {"user_id": body.user_id, "entity_id": body.entity_id},
        {"$set": {"user_id": body.user_id, "entity_id": body.entity_id, "role": body.role}}, upsert=True)
    return {"ok": True}


@api.delete("/team/roles")
async def remove_role(user_id: str, entity_id: str, user: dict = Depends(current_user)):
    await _assert_can_manage(user, entity_id)
    if user_id == user["id"]:
        raise HTTPException(status_code=400, detail="You cannot remove your own access")
    await db.user_entity_roles.delete_one({"user_id": user_id, "entity_id": entity_id})
    return {"ok": True}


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
    reference: Optional[str] = ""
    status: str = "draft"  # draft/awaiting
    lines: List[BillLineInput]


async def _compute_bill(entity_id: str, lines):
    rates = {r["id"]: r for r in await db.tax_rates.find({"entity_id": entity_id}).to_list(100)}
    accounts = {a["id"]: a for a in await db.chart_of_accounts.find({"entity_id": entity_id}).to_list(1000)}
    computed, subtotal, tax_total = [], 0.0, 0.0
    for l in lines:
        if l.account_id not in accounts:
            raise HTTPException(status_code=400, detail="Invalid expense account on a line")
        net = money(l.quantity * l.unit_price)
        rate = rates.get(l.tax_rate_id)
        rate_pct = rate["rate_percent"] if rate else 0.0
        tax = money(net * rate_pct / 100)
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
    lines = []
    for l in bill["lines"]:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": l["account_id"], "account_code": l["account_code"],
            "account_name": l["account_name"], "debit": l["net"], "credit": 0.0,
            "description": l["description"], "contact_id": bill["contact_id"], "tracking_category_id": None,
        })
    if bill["tax_total"] > 0 and vat_in:
        lines.append({
            "id": str(uuid.uuid4()), "account_id": vat_in["id"], "account_code": vat_in["code"],
            "account_name": vat_in["name"], "debit": bill["tax_total"], "credit": 0.0,
            "description": f"VAT on {bill['bill_number']}", "contact_id": bill["contact_id"], "tracking_category_id": None,
        })
    lines.append({
        "id": str(uuid.uuid4()), "account_id": ap["id"], "account_code": ap["code"], "account_name": ap["name"],
        "debit": 0.0, "credit": bill["total"], "description": f"Bill {bill['bill_number']}",
        "contact_id": bill["contact_id"], "tracking_category_id": None,
    })
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": bill["issue_date"],
        "reference": bill["bill_number"], "narration": f"Supplier bill {bill['bill_number']}",
        "source_type": "bill", "source_id": bill["id"], "created_by": user["id"],
        "created_by_name": user.get("full_name"), "status": "posted",
        "total_debit": bill["total"], "total_credit": bill["total"], "lines": lines,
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
        "currency": body.currency, "exchange_rate": 1.0, "reference": body.reference or "",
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
              "reference": body.reference or "", "lines": computed, "subtotal": subtotal,
              "tax_total": tax_total, "total": total, "status": body.status}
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
        raise HTTPException(status_code=400, detail=f"Payment must be between 0 and R{outstanding:,.2f}")
    je = {
        "id": str(uuid.uuid4()), "entity_id": entity_id, "date": body.date,
        "reference": await _next_number(entity_id, db.journal_entries, "PMT"),
        "narration": f"Payment for {b['bill_number']}", "source_type": "payment",
        "source_id": b["id"], "created_by": user["id"], "created_by_name": user.get("full_name"),
        "status": "posted", "total_debit": amount, "total_credit": amount,
        "lines": [
            {"id": str(uuid.uuid4()), "account_id": ap["id"], "account_code": ap["code"], "account_name": ap["name"],
             "debit": amount, "credit": 0.0, "description": f"Payment {b['bill_number']}", "contact_id": b["contact_id"], "tracking_category_id": None},
            {"id": str(uuid.uuid4()), "account_id": bank["id"], "account_code": bank["code"], "account_name": bank["name"],
             "debit": 0.0, "credit": amount, "description": f"Payment {b['bill_number']}", "contact_id": b["contact_id"], "tracking_category_id": None},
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


async def _pl_data(entity_id: str, date_from: Optional[str], date_to: Optional[str]):
    accounts = await _net_by_account(entity_id, date_from, date_to)
    revenue = [{"code": a["code"], "name": a["name"], "amount": money(-a["net"])} for a in accounts if a["account_type"] == "revenue" and a["net"] != 0]
    expense = [{"code": a["code"], "name": a["name"], "amount": money(a["net"])} for a in accounts if a["account_type"] == "expense" and a["net"] != 0]
    revenue.sort(key=lambda x: x["code"])
    expense.sort(key=lambda x: x["code"])
    total_rev = money(sum(r["amount"] for r in revenue))
    total_exp = money(sum(x["amount"] for x in expense))
    return {"revenue": revenue, "expense": expense, "total_revenue": total_rev,
            "total_expense": total_exp, "net_income": money(total_rev - total_exp)}


async def _bs_data(entity_id: str, as_of: Optional[str]):
    accounts = await _net_by_account(entity_id, None, as_of)
    assets = [{"code": a["code"], "name": a["name"], "amount": money(a["net"])} for a in accounts if a["account_type"] == "asset" and a["net"] != 0]
    liabilities = [{"code": a["code"], "name": a["name"], "amount": money(-a["net"])} for a in accounts if a["account_type"] == "liability" and a["net"] != 0]
    equity = [{"code": a["code"], "name": a["name"], "amount": money(-a["net"])} for a in accounts if a["account_type"] == "equity" and a["net"] != 0]
    total_rev = money(sum(-a["net"] for a in accounts if a["account_type"] == "revenue"))
    total_exp = money(sum(a["net"] for a in accounts if a["account_type"] == "expense"))
    net_income = money(total_rev - total_exp)
    for lst in (assets, liabilities, equity):
        lst.sort(key=lambda x: x["code"])
    equity_display = list(equity) + [{"code": "RE", "name": "Current Year Earnings", "amount": net_income}]
    total_assets = money(sum(a["amount"] for a in assets))
    total_liab = money(sum(l["amount"] for l in liabilities))
    total_equity = money(sum(e["amount"] for e in equity) + net_income)
    return {"assets": assets, "liabilities": liabilities, "equity": equity_display,
            "total_assets": total_assets, "total_liabilities": total_liab, "total_equity": total_equity,
            "balanced": abs(total_assets - (total_liab + total_equity)) < 0.01}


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
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        created += 1
    if docs:
        await db.bank_transactions.insert_many(docs)
    return {"imported": created}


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
    for t in txns:
        t["matched_reference"] = je_map.get(t.get("matched_journal_entry_id"))
        rule = _rule_suggestion(rules, t)
        if rule and rule["account_id"] in r_accts:
            a = r_accts[rule["account_id"]]
            t["suggested_account_id"] = a["id"]
            t["suggested_account_name"] = f"{a['code']} — {a['name']}"
        else:
            t["suggested_account_id"] = None
            t["suggested_account_name"] = None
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


async def _run_due_recurring():
    today = datetime.now(timezone.utc).date().isoformat()
    recs = await db.recurring_invoices.find({"status": "active"}, {"_id": 0}).to_list(5000)
    generated = 0
    for rec in recs:
        guard = 0
        while rec["next_run_date"] <= today and (not rec.get("end_date") or rec["next_run_date"] <= rec["end_date"]) and guard < 60:
            run_date = rec["next_run_date"]
            try:
                await _generate_recurring_invoice(rec, run_date, "system", "Recurring Scheduler")
            except Exception as e:
                logger.error("Recurring generation failed for %s: %s", rec.get("id"), e)
                break
            nxt = _add_month(run_date)
            await db.recurring_invoices.update_one({"id": rec["id"]}, {"$set": {"next_run_date": nxt, "last_run_date": run_date}})
            rec["next_run_date"] = nxt
            generated += 1
            guard += 1
    logger.info("Recurring run generated %d invoices", generated)
    return generated


async def _recurring_with_meta(entity_id: str):
    recs = await db.recurring_invoices.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    for r in recs:
        r["contact_name"] = contacts.get(r["contact_id"], {}).get("name", "—")
        r["total"] = money(sum((l.get("quantity", 1) or 0) * (l.get("unit_price", 0) or 0) for l in r["lines"]))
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
async def cron_recurring_invoices(authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    asyncio.create_task(_run_due_recurring())
    return {"ok": True, "queued": True}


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


async def _run_due_recurring_bills():
    today = datetime.now(timezone.utc).date().isoformat()
    recs = await db.recurring_bills.find({"status": "active"}, {"_id": 0}).to_list(5000)
    generated = 0
    for rec in recs:
        guard = 0
        while rec["next_run_date"] <= today and (not rec.get("end_date") or rec["next_run_date"] <= rec["end_date"]) and guard < 60:
            run_date = rec["next_run_date"]
            try:
                await _generate_recurring_bill(rec, run_date, "system", "Recurring Scheduler")
            except Exception as e:
                logger.error("Recurring bill generation failed for %s: %s", rec.get("id"), e)
                break
            nxt = _add_month(run_date)
            await db.recurring_bills.update_one({"id": rec["id"]}, {"$set": {"next_run_date": nxt, "last_run_date": run_date}})
            rec["next_run_date"] = nxt
            generated += 1
            guard += 1
    logger.info("Recurring bills run generated %d bills", generated)
    return generated


async def _recurring_bills_with_meta(entity_id: str):
    recs = await db.recurring_bills.find({"entity_id": entity_id}, {"_id": 0}).to_list(5000)
    contacts = {c["id"]: c for c in await db.contacts.find({"entity_id": entity_id}).to_list(3000)}
    for r in recs:
        r["contact_name"] = contacts.get(r["contact_id"], {}).get("name", "—")
        r["total"] = money(sum((l.get("quantity", 1) or 0) * (l.get("unit_price", 0) or 0) for l in r["lines"]))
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
async def cron_recurring_bills(authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    asyncio.create_task(_run_due_recurring_bills())
    return {"ok": True, "queued": True}


# ------------------------- Quotes -------------------------
class QuoteLineInput(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    account_id: str
    tax_rate_id: Optional[str] = None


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


async def _run_due_depreciation():
    today = datetime.now(timezone.utc).date().isoformat()
    assets = await db.fixed_assets.find({"status": "active"}, {"_id": 0}).to_list(5000)
    posted = 0
    for a in assets:
        guard = 0
        while a["status"] == "active" and a["next_depreciation_date"] <= today and guard < 120:
            try:
                r = await _depreciate_one(a["entity_id"], a, "system", "Depreciation Scheduler")
            except Exception as e:
                logger.error("Depreciation failed for %s: %s", a.get("id"), e)
                break
            if r is None:
                break
            posted += 1
            guard += 1
    logger.info("Depreciation run posted %d entries", posted)
    return posted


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
async def cron_asset_depreciation(authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not hmac.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    asyncio.create_task(_run_due_depreciation())
    return {"ok": True, "queued": True}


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
    return {"message": "Hapo Group Accounting API", "status": "ok"}


app.include_router(api)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    admin_email = os.environ["ADMIN_EMAIL"].lower()
    admin_pw = os.environ["ADMIN_PASSWORD"]
    admin_name = os.environ.get("ADMIN_NAME", "Admin")
    admin = await db.users.find_one({"email": admin_email})
    if not admin:
        res = await db.users.insert_one({
            "email": admin_email, "full_name": admin_name,
            "password_hash": hash_password(admin_pw),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        admin_id = str(res.inserted_id)
    else:
        admin_id = str(admin["_id"])
        if not verify_password(admin_pw, admin["password_hash"]):
            await db.users.update_one({"_id": admin["_id"]}, {"$set": {"password_hash": hash_password(admin_pw)}})
    # ensure owner role on all entities
    all_ents = await db.entities.find({}, {"_id": 0}).to_list(100)
    for e in all_ents:
        exists = await db.user_entity_roles.find_one({"user_id": admin_id, "entity_id": e["id"]})
        if not exists:
            await db.user_entity_roles.insert_one({"user_id": admin_id, "entity_id": e["id"], "role": "owner"})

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


@app.on_event("startup")
async def on_startup():
    await seed()
    try:
        init_storage()
        logger.info("Object storage initialized")
    except Exception as e:
        logger.error(f"Storage init failed: {e}")


@app.on_event("shutdown")
async def on_shutdown():
    client.close()

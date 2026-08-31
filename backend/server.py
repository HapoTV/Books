from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import os
import io
import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import FastAPI, APIRouter, Depends, HTTPException, Request, Response, Query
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
    order = {name: i for i, name in enumerate([x["name"] for x in HAPO_ENTITIES])}
    entities.sort(key=lambda e: order.get(e["name"], 99))
    return entities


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
    await db.audit_log.insert_one({
        "id": str(uuid.uuid4()), "entity_id": entity_id, "user_id": user["id"],
        "action": "create", "table_name": "journal_entries", "record_id": doc["id"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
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
    return await db.journal_entries.find_one({"id": entry_id}, {"_id": 0})


@api.post("/entities/{entity_id}/journal-entries/{entry_id}/void")
async def void_journal_entry(entity_id: str, entry_id: str, user: dict = Depends(current_user)):
    await require_entity_access(user, entity_id, "accountant")
    existing = await db.journal_entries.find_one({"id": entry_id, "entity_id": entity_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    await db.journal_entries.update_one({"id": entry_id}, {"$set": {"status": "void"}})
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
        filename=f"chart_of_accounts_{entity['name']}",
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
        filename=f"journal_entries_{entity['name']}",
    )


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


def _pdf_response(title, subtitle, headers, rows, filename="export"):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=18 * mm, bottomMargin=15 * mm,
                            leftMargin=15 * mm, rightMargin=15 * mm)
    styles = getSampleStyleSheet()
    h = ParagraphStyle("h", parent=styles["Title"], fontSize=18, textColor=colors.HexColor("#09090B"))
    sub = ParagraphStyle("sub", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#52525B"))
    elements = [
        Paragraph(f"Hapo Group — {title}", h),
        Paragraph(f"{subtitle} &nbsp;•&nbsp; Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}", sub),
        Spacer(1, 8 * mm),
    ]
    data = [headers] + (rows if rows else [["No data"] + [""] * (len(headers) - 1)])
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#002FA7")),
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


@app.on_event("startup")
async def on_startup():
    await seed()


@app.on_event("shutdown")
async def on_shutdown():
    client.close()

"""Iteration-19: email automation toggles, statements, reminder cadence (Cloud entity), crons, brand accent, payment regression."""
import os
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values
from postgres_test_store import PostgresTestDatabase

ENV = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
ENV.update(os.environ)
BASE_URL = (ENV.get("REACT_APP_BACKEND_URL") or "").rstrip("/")
CRON = ENV.get("WEBHOOK_CRON_SECRET")
DATABASE_URL = ENV.get("SUPABASE_DB_URL") or ENV.get("DATABASE_URL")
if not BASE_URL or not DATABASE_URL:
    pytest.skip("Cloud integration tests require REACT_APP_BACKEND_URL and SUPABASE_DB_URL.", allow_module_level=True)
OWNER = {"email": "dumile@hapogroup.co.za", "password": "Hapo@2026"}
CLOUD = "ebf0468e-196c-4630-b16f-6ce96e987118"
ELEC = "5313db7f-91dd-4479-a500-f28b287297ad"
TEST_TO = "delivered@resend.dev"
mdb = PostgresTestDatabase(DATABASE_URL)
CREATED = {"contacts": [], "invoices": []}


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{BASE_URL}/api/auth/login", json=OWNER, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    mdb.entities.update_many({}, {"$set": {"auto_reminders": False, "auto_statements": False}})
    ids = CREATED["invoices"]
    if ids:
        je = [i["journal_entry_id"] for i in mdb.invoices.find({"id": {"$in": ids}}) if i.get("journal_entry_id")]
        je += [p["journal_entry_id"] for p in mdb.payments.find({"applied_to": {"$in": ids}})]
        mdb.journal_entries.delete_many({"id": {"$in": je}})
        mdb.payments.delete_many({"applied_to": {"$in": ids}})
        mdb.document_tokens.delete_many({"doc_id": {"$in": ids}})
        mdb.invoices.delete_many({"id": {"$in": ids}})
    if CREATED["contacts"]:
        mdb.contacts.delete_many({"id": {"$in": CREATED["contacts"]}})


def _contact(h, eid, email=TEST_TO, ctype="customer"):
    r = requests.post(f"{BASE_URL}/api/entities/{eid}/contacts", headers=h, timeout=30, json={
        "name": f"TEST_I19_{uuid.uuid4().hex[:6]}", "type": ctype, "email": email, "default_currency": "ZAR"})
    assert r.status_code == 200, r.text
    CREATED["contacts"].append(r.json()["id"])
    return r.json()["id"]


def _acct(h, eid, code):
    r = requests.get(f"{BASE_URL}/api/entities/{eid}/accounts", headers=h, timeout=30)
    return next(a["id"] for a in r.json() if a["code"] == code)


def _invoice(h, eid, cid, days_overdue, send=True, amount=100.0):
    r = requests.post(f"{BASE_URL}/api/entities/{eid}/invoices", headers=h, timeout=30, json={
        "contact_id": cid, "issue_date": (date.today() - timedelta(days=days_overdue + 30)).isoformat(),
        "due_date": (date.today() - timedelta(days=days_overdue)).isoformat(), "currency": "ZAR", "exchange_rate": 1.0,
        "reference": "TEST_I19", "lines": [{"description": "TEST", "quantity": 1, "unit_price": amount, "account_id": _acct(h, eid, "4000")}]})
    assert r.status_code == 200, r.text
    inv = r.json()
    CREATED["invoices"].append(inv["id"])
    if send:
        assert requests.post(f"{BASE_URL}/api/entities/{eid}/invoices/{inv['id']}/send", headers=h, timeout=30).status_code == 200
    return inv


def _safe_only_cloud_reminders():
    """Safety: no entity other than CLOUD may have auto_reminders on; no real overdue invoices in CLOUD."""
    assert mdb.entities.count_documents({"auto_reminders": True, "id": {"$ne": CLOUD}}) == 0
    today = date.today().isoformat()
    real = [i for i in mdb.invoices.find({"entity_id": CLOUD, "status": {"$in": ["sent", "partial"]}, "due_date": {"$lt": today}})
            if i["id"] not in CREATED["invoices"]]
    assert not real, f"unsafe: real overdue invoices in CLOUD {[i['invoice_number'] for i in real]}"


class TestBrandAccent:
    def test_render_accent(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from email_util import render_email, render_statement_email
        from server import _brand_color
        assert _brand_color({"brand_color": "#FF5500"}) == "#FF5500"
        assert _brand_color({"brand_color": "red"}) == "#002FA7"
        assert _brand_color({}) == "#002FA7"
        html = render_email("TEST Co", "Invoice X", "hi", [("Number", "X")], download_url="https://x.example/d", accent="#FF5500")
        assert "#FF5500" in html and "Pay now" not in html
        html2 = render_email("TEST Co", "Invoice X", "hi", [], pay_url="https://x.example/p", pay_label="Pay ZAR 1.00 now", accent="#FF5500")
        assert "Pay ZAR 1.00 now" in html2
        s = render_statement_email("TEST Co", "Cust", "msg", [{"number": "INV1", "date": "2026-01-01", "due": "2026-01-02",
                                   "total": "1.00", "balance": "1.00", "overdue": True, "pay_url": None}], "1.00", "ZAR", "2026-01-03", accent="#FF5500")
        assert "#FF5500" in s and "INV1" in s and ">Pay<" not in s


class TestAutomationAndStatus:
    def test_online_status(self, h):
        r = requests.get(f"{BASE_URL}/api/payments/online-status", headers=h, timeout=30)
        assert r.status_code == 200 and r.json() == {"enabled": False}

    def test_toggle_persist(self, h):
        for flags in ({"auto_reminders": True, "auto_statements": False}, {"auto_reminders": False, "auto_statements": False}):
            r = requests.put(f"{BASE_URL}/api/entities/{CLOUD}/email-automation", headers=h, json=flags, timeout=30)
            assert r.status_code == 200 and r.json()["auto_reminders"] == flags["auto_reminders"]
            ent = next(e for e in requests.get(f"{BASE_URL}/api/entities", headers=h, timeout=30).json() if e["id"] == CLOUD)
            assert ent["auto_reminders"] == flags["auto_reminders"] and ent["auto_statements"] is False

    def test_toggle_unauth(self):
        r = requests.put(f"{BASE_URL}/api/entities/{CLOUD}/email-automation", json={"auto_reminders": True, "auto_statements": True}, timeout=30)
        assert r.status_code == 401


class TestStatement:
    def test_no_outstanding(self, h):
        cid = _contact(h, CLOUD)
        r = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/contacts/{cid}/statement/email", headers=h, json={}, timeout=30)
        assert r.status_code == 400 and "no outstanding invoices" in r.json()["detail"].lower()

    def test_no_email(self, h):
        cid = _contact(h, CLOUD, email="")
        _invoice(h, CLOUD, cid, days_overdue=-20)
        r = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/contacts/{cid}/statement/email", headers=h, json={}, timeout=30)
        assert r.status_code == 400 and "email" in r.json()["detail"].lower()

    def test_success(self, h):
        cid = _contact(h, CLOUD)
        a = _invoice(h, CLOUD, cid, days_overdue=-20, amount=100)
        _invoice(h, CLOUD, cid, days_overdue=-25, amount=50)
        _invoice(h, CLOUD, cid, days_overdue=-5, send=False)
        r = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/contacts/{cid}/statement/email", headers=h, json={}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["invoice_count"] == 2 and d["to"] == TEST_TO
        assert abs(d["total_due"] - (a["total"] + a["total"] / 2)) < 0.02


class TestManualEmailAndPayment:
    def test_email_reminder_payment(self, h):
        cid = _contact(h, CLOUD)
        inv = _invoice(h, CLOUD, cid, days_overdue=-20)
        r = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/invoices/{inv['id']}/email", headers=h, json={}, timeout=60)
        assert r.status_code == 200 and r.json()["to"] == TEST_TO
        r = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/invoices/{inv['id']}/reminder", headers=h, json={}, timeout=60)
        assert r.status_code == 200 and r.json()["ok"]
        assert mdb.invoices.find_one({"id": inv["id"]}).get("last_reminded_at")
        assert mdb.pay_tokens.count_documents({"invoice_id": inv["id"]}) == 0
        bank = _acct(h, CLOUD, "1000")
        p = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/invoices/{inv['id']}/payment", headers=h, timeout=30,
                          json={"date": date.today().isoformat(), "amount": 30, "bank_account_id": bank, "method": "eft", "reference": "TEST"})
        assert p.status_code == 200 and p.json()["status"] == "partial" and abs(p.json()["amount_paid"] - 30) < 0.01
        p = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/invoices/{inv['id']}/payment", headers=h, timeout=30,
                          json={"date": date.today().isoformat(), "amount": round(inv["total"] - 30, 2), "bank_account_id": bank})
        assert p.status_code == 200 and p.json()["status"] == "paid"
        assert requests.post(f"{BASE_URL}/api/entities/{CLOUD}/invoices/{inv['id']}/payment", headers=h, timeout=30,
                             json={"date": date.today().isoformat(), "amount": 1, "bank_account_id": bank}).status_code == 400
        r = requests.post(f"{BASE_URL}/api/entities/{CLOUD}/invoices/{inv['id']}/reminder", headers=h, json={}, timeout=30)
        assert r.status_code == 400  # paid -> no reminder
        pays = list(mdb.payments.find({"applied_to": inv["id"]}))
        assert len(pays) == 2
        for pm in pays:
            je = mdb.journal_entries.find_one({"id": pm["journal_entry_id"]})
            assert je["total_debit"] == je["total_credit"] and je["source_type"] == "payment"


class TestCrons:
    def test_statements_cron(self):
        assert mdb.entities.count_documents({"auto_statements": True}) == 0
        assert requests.post(f"{BASE_URL}/api/cron/customer-statements", timeout=30).status_code == 401
        wid = f"TEST_{uuid.uuid4().hex}"
        hh = {"Authorization": f"Bearer {CRON}", "X-Webhook-Id": wid}
        r = requests.post(f"{BASE_URL}/api/cron/customer-statements", headers=hh, timeout=30)
        assert r.status_code == 200 and r.json() == {"ok": True}
        r = requests.post(f"{BASE_URL}/api/cron/customer-statements", headers=hh, timeout=30)
        assert r.status_code == 200 and r.json().get("duplicate") is True
        mdb.cron_runs.delete_one({"run_id": wid})

    def test_reminder_cron_401(self):
        assert requests.post(f"{BASE_URL}/api/cron/payment-reminders", timeout=30).status_code == 401
        assert requests.post(f"{BASE_URL}/api/cron/payment-reminders", headers={"Authorization": "Bearer x"}, timeout=30).status_code == 401

    def test_reminder_cadence(self, h):
        c_on = _contact(h, CLOUD)
        c_off = _contact(h, ELEC)
        inv15 = _invoice(h, CLOUD, c_on, days_overdue=15)
        inv3 = _invoice(h, CLOUD, c_on, days_overdue=3)
        inv_off = _invoice(h, ELEC, c_off, days_overdue=15)
        r = requests.put(f"{BASE_URL}/api/entities/{CLOUD}/email-automation", headers=h, timeout=30,
                         json={"auto_reminders": True, "auto_statements": False})
        assert r.status_code == 200
        _safe_only_cloud_reminders()
        hh = {"Authorization": f"Bearer {CRON}"}
        try:
            assert requests.post(f"{BASE_URL}/api/cron/payment-reminders", headers=hh, timeout=30).json() == {"ok": True}
            time.sleep(12)
            d15 = mdb.invoices.find_one({"id": inv15["id"]})
            assert d15.get("reminder_stages_sent") == [7, 14], d15.get("reminder_stages_sent")
            assert not mdb.invoices.find_one({"id": inv3["id"]}).get("reminder_stages_sent")
            assert not mdb.invoices.find_one({"id": inv_off["id"]}).get("reminder_stages_sent")
            first = d15["last_reminded_at"]
            requests.post(f"{BASE_URL}/api/cron/payment-reminders", headers=hh, timeout=30)
            time.sleep(8)
            d15b = mdb.invoices.find_one({"id": inv15["id"]})
            assert d15b["last_reminded_at"] == first and d15b["reminder_stages_sent"] == [7, 14]
        finally:
            mdb.entities.update_one({"id": CLOUD}, {"$set": {"auto_reminders": False}})

"""Stage-19: Paystack pay links (no key), customer statements, email automation toggles, overdue reminders cron, payment regression."""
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
ELEC = "5313db7f-91dd-4479-a500-f28b287297ad"   # auto_reminders will be toggled on here (no real open invoices)
CLOUD = "ebf0468e-196c-4630-b16f-6ce96e987118"  # auto_reminders stays off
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
    # restore automation flags + delete only what we created
    for eid in (ELEC, CLOUD):
        mdb.entities.update_one({"id": eid}, {"$set": {"auto_reminders": False, "auto_statements": False}})
    inv_ids = CREATED["invoices"]
    if inv_ids:
        je_ids = [i["journal_entry_id"] for i in mdb.invoices.find({"id": {"$in": inv_ids}}) if i.get("journal_entry_id")]
        je_ids += [p["journal_entry_id"] for p in mdb.payments.find({"applied_to": {"$in": inv_ids}})]
        mdb.journal_entries.delete_many({"id": {"$in": je_ids}})
        mdb.payments.delete_many({"applied_to": {"$in": inv_ids}})
        mdb.document_tokens.delete_many({"doc_id": {"$in": inv_ids}})
        mdb.invoices.delete_many({"id": {"$in": inv_ids}})
    if CREATED["contacts"]:
        mdb.contacts.delete_many({"id": {"$in": CREATED["contacts"]}})


def _contact(h, eid):
    r = requests.post(f"{BASE_URL}/api/entities/{eid}/contacts", headers=h, timeout=30, json={
        "name": f"TEST_S19_{uuid.uuid4().hex[:6]}", "type": "customer", "email": TEST_TO, "default_currency": "ZAR"})
    assert r.status_code == 200, r.text
    CREATED["contacts"].append(r.json()["id"])
    return r.json()["id"]


def _acct(h, eid, code):
    r = requests.get(f"{BASE_URL}/api/entities/{eid}/accounts", headers=h, timeout=30)
    return next(a["id"] for a in r.json() if a["code"] == code)


def _invoice(h, eid, cid, days_overdue, send=True, amount=100.0):
    due = (date.today() - timedelta(days=days_overdue)).isoformat()
    r = requests.post(f"{BASE_URL}/api/entities/{eid}/invoices", headers=h, timeout=30, json={
        "contact_id": cid, "issue_date": (date.today() - timedelta(days=days_overdue + 30)).isoformat(),
        "due_date": due, "currency": "ZAR", "exchange_rate": 1.0, "reference": "TEST_S19",
        "lines": [{"description": "TEST line", "quantity": 1, "unit_price": amount, "account_id": _acct(h, eid, "4000")}]})
    assert r.status_code == 200, r.text
    inv = r.json()
    CREATED["invoices"].append(inv["id"])
    if send:
        s = requests.post(f"{BASE_URL}/api/entities/{eid}/invoices/{inv['id']}/send", headers=h, timeout=30)
        assert s.status_code == 200, s.text
    return inv


# --- unit: reminder cadence logic
class TestDueStage:
    def test_due_stage(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from server import _due_stage
        t = date(2026, 1, 31)
        d = lambda n: {"due_date": (t - timedelta(days=n)).isoformat()}
        assert _due_stage(d(3), t) is None
        assert _due_stage(d(6), t) is None
        assert _due_stage(d(7), t) == 7
        assert _due_stage(d(13), t) == 7
        assert _due_stage(d(14), t) == 14
        assert _due_stage(d(29), t) == 14
        assert _due_stage(d(30), t) == 30
        assert _due_stage(d(90), t) == 30
        assert _due_stage({**d(10), "reminder_stages_sent": [7]}, t) is None
        assert _due_stage({**d(20), "reminder_stages_sent": [7]}, t) == 14
        assert _due_stage({**d(40), "reminder_stages_sent": [7, 14, 30]}, t) is None
        assert _due_stage({"due_date": ""}, t) is None


# --- online payments status / public pages
class TestPublicPaystack:
    def test_online_status_disabled(self, h):
        r = requests.get(f"{BASE_URL}/api/payments/online-status", headers=h, timeout=30)
        assert r.status_code == 200 and r.json() == {"enabled": False}

    def test_online_status_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/payments/online-status", timeout=30)
        assert r.status_code == 401

    def test_bad_pay_token_redirect(self):
        r = requests.get(f"{BASE_URL}/api/public/pay/badtoken123", allow_redirects=False, timeout=30)
        assert r.status_code == 302
        assert r.headers["location"].endswith("/pay/result?error=expired")

    def test_webhook_bad_signature(self):
        r = requests.post(f"{BASE_URL}/api/paystack/webhook", data=b'{"event":"charge.success"}',
                          headers={"x-paystack-signature": "bad", "Content-Type": "application/json"}, timeout=30)
        assert r.status_code == 401

    def test_verify_unknown_reference(self):
        r = requests.get(f"{BASE_URL}/api/public/pay/verify/hapo_doesnotexist", timeout=30)
        assert r.status_code == 404


# --- email automation toggles
class TestEmailAutomation:
    def test_toggle_persists(self, h):
        r = requests.put(f"{BASE_URL}/api/entities/{CLOUD}/email-automation", headers=h, timeout=30,
                         json={"auto_reminders": True, "auto_statements": False})
        assert r.status_code == 200 and r.json()["auto_reminders"] is True
        ent = next(e for e in requests.get(f"{BASE_URL}/api/entities", headers=h, timeout=30).json() if e["id"] == CLOUD)
        assert ent["auto_reminders"] is True and ent["auto_statements"] is False
        r = requests.put(f"{BASE_URL}/api/entities/{CLOUD}/email-automation", headers=h, timeout=30,
                         json={"auto_reminders": False, "auto_statements": False})
        assert r.status_code == 200
        ent = next(e for e in requests.get(f"{BASE_URL}/api/entities", headers=h, timeout=30).json() if e["id"] == CLOUD)
        assert ent["auto_reminders"] is False

    def test_toggle_validation(self, h):
        r = requests.put(f"{BASE_URL}/api/entities/{CLOUD}/email-automation", headers=h, timeout=30, json={"auto_reminders": True})
        assert r.status_code == 422


# --- statements + invoice email + payment regression
class TestStatementsAndEmail:
    def test_statement_no_outstanding(self, h):
        cid = _contact(h, ELEC)
        r = requests.post(f"{BASE_URL}/api/entities/{ELEC}/contacts/{cid}/statement/email", headers=h, json={}, timeout=30)
        assert r.status_code == 400
        assert "no outstanding invoices" in r.json()["detail"].lower()

    def test_statement_404(self, h):
        r = requests.post(f"{BASE_URL}/api/entities/{ELEC}/contacts/nope/statement/email", headers=h, json={}, timeout=30)
        assert r.status_code == 404

    def test_statement_success_and_invoice_email_and_payment(self, h):
        cid = _contact(h, ELEC)
        inv1 = _invoice(h, ELEC, cid, days_overdue=3)
        _invoice(h, ELEC, cid, days_overdue=-10)
        _invoice(h, ELEC, cid, days_overdue=0, send=False)  # draft: excluded
        r = requests.post(f"{BASE_URL}/api/entities/{ELEC}/contacts/{cid}/statement/email", headers=h, json={}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["invoice_count"] == 2 and d["to"] == TEST_TO and abs(d["total_due"] - 2 * inv1["total"]) < 0.01
        assert mdb.contacts.find_one({"id": cid}).get("last_statement_at")
        # invoice email still works; no pay token without Paystack key
        r = requests.post(f"{BASE_URL}/api/entities/{ELEC}/invoices/{inv1['id']}/email", headers=h, json={}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["ok"] and r.json()["to"] == TEST_TO
        assert mdb.pay_tokens.count_documents({"invoice_id": inv1["id"]}) == 0
        # manual payment regression (partial then full)
        bank = _acct(h, ELEC, "1000")
        p = requests.post(f"{BASE_URL}/api/entities/{ELEC}/invoices/{inv1['id']}/payment", headers=h, timeout=30,
                          json={"date": date.today().isoformat(), "amount": 40, "bank_account_id": bank, "method": "eft", "reference": "TEST"})
        assert p.status_code == 200, p.text
        assert p.json()["status"] == "partial" and abs(p.json()["amount_paid"] - 40) < 0.01
        rest = round(inv1["total"] - 40, 2)
        p = requests.post(f"{BASE_URL}/api/entities/{ELEC}/invoices/{inv1['id']}/payment", headers=h, timeout=30,
                          json={"date": date.today().isoformat(), "amount": rest, "bank_account_id": bank})
        assert p.status_code == 200 and p.json()["status"] == "paid"
        over = requests.post(f"{BASE_URL}/api/entities/{ELEC}/invoices/{inv1['id']}/payment", headers=h, timeout=30,
                             json={"date": date.today().isoformat(), "amount": 1, "bank_account_id": bank})
        assert over.status_code == 400
        pays = list(mdb.payments.find({"applied_to": inv1["id"]}))
        assert len(pays) == 2
        je = mdb.journal_entries.find_one({"id": pays[0]["journal_entry_id"]})
        assert je and je["total_debit"] == je["total_credit"] and je["source_type"] == "payment"
        inv_db = mdb.invoices.find_one({"id": inv1["id"]})
        assert inv_db["status"] == "paid"


# --- cron endpoints
class TestCrons:
    def test_statements_cron_auth_and_dedupe(self):
        assert mdb.entities.count_documents({"auto_statements": True}) == 0, "unsafe: some entity has auto_statements on"
        assert requests.post(f"{BASE_URL}/api/cron/customer-statements", timeout=30).status_code == 401
        assert requests.post(f"{BASE_URL}/api/cron/customer-statements", headers={"Authorization": "Bearer wrong"}, timeout=30).status_code == 401
        wid = f"TEST_{uuid.uuid4().hex}"
        hh = {"Authorization": f"Bearer {CRON}", "X-Webhook-Id": wid}
        r = requests.post(f"{BASE_URL}/api/cron/customer-statements", headers=hh, timeout=30)
        assert r.status_code == 200 and r.json() == {"ok": True}
        r = requests.post(f"{BASE_URL}/api/cron/customer-statements", headers=hh, timeout=30)
        assert r.status_code == 200 and r.json().get("duplicate") is True
        mdb.cron_runs.delete_one({"run_id": wid})

    def test_reminders_cron_auth(self):
        assert requests.post(f"{BASE_URL}/api/cron/payment-reminders", timeout=30).status_code == 401

    def test_reminders_cron_flow(self, h):
        c_on = _contact(h, ELEC)
        c_off = _contact(h, CLOUD)
        inv_on = _invoice(h, ELEC, c_on, days_overdue=10)
        inv_recent = _invoice(h, ELEC, c_on, days_overdue=2)
        inv_off = _invoice(h, CLOUD, c_off, days_overdue=10)
        r = requests.put(f"{BASE_URL}/api/entities/{ELEC}/email-automation", headers=h, timeout=30,
                         json={"auto_reminders": True, "auto_statements": False})
        assert r.status_code == 200
        hh = {"Authorization": f"Bearer {CRON}"}
        assert requests.post(f"{BASE_URL}/api/cron/payment-reminders", headers=hh, timeout=30).json() == {"ok": True}
        time.sleep(12)
        assert mdb.invoices.find_one({"id": inv_on["id"]}).get("reminder_stages_sent") == [7]
        assert not mdb.invoices.find_one({"id": inv_recent["id"]}).get("reminder_stages_sent")
        assert not mdb.invoices.find_one({"id": inv_off["id"]}).get("reminder_stages_sent")
        first_at = mdb.invoices.find_one({"id": inv_on["id"]}).get("last_reminded_at")
        # second run: same stage must not resend
        requests.post(f"{BASE_URL}/api/cron/payment-reminders", headers=hh, timeout=30)
        time.sleep(8)
        doc = mdb.invoices.find_one({"id": inv_on["id"]})
        assert doc["reminder_stages_sent"] == [7] and doc["last_reminded_at"] == first_at
        # escalate: 35 days overdue -> 30-day stage, records 7/14/30
        mdb.invoices.update_one({"id": inv_on["id"]}, {"$set": {"due_date": (date.today() - timedelta(days=35)).isoformat()}})
        requests.post(f"{BASE_URL}/api/cron/payment-reminders", headers=hh, timeout=30)
        time.sleep(10)
        assert mdb.invoices.find_one({"id": inv_on["id"]})["reminder_stages_sent"] == [7, 14, 30]
        mdb.entities.update_one({"id": ELEC}, {"$set": {"auto_reminders": False}})

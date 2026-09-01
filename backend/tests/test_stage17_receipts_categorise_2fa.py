"""Stage-17 tests: bank PDF import, quick expense, smart categorise (AI),
receipt scan (AI), 2FA enable/wrong-code/disable, and contacts CRUD + CSV import
+ delete guard.

Run:
  pytest /app/backend/tests/test_stage17_receipts_categorise_2fa.py -v \
    -o addopts= --junitxml=/app/test_reports/pytest/stage17.xml
"""
import os
import time
import uuid
import pytest
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"

EMAIL = "dumile@hapogroup.co.za"
PASSWORD = "Hapo@2026"
HAPO_CLOUD = "ebf0468e-196c-4630-b16f-6ce96e987118"
HAPO_ELEC = "5313db7f-91dd-4479-a500-f28b287297ad"
PDF_PATH = "/tmp/sb_stmt.pdf"


# ------------------------- Fixtures -------------------------
@pytest.fixture(scope="session")
def token():
    r = requests.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    assert r.status_code == 200, f"Login failed: {r.status_code} {r.text}"
    j = r.json()
    if j.get("twofa_required"):
        # Force-disable 2FA if it was left on by a previous run — we need a token first.
        # Try to disable via seeded hash flow if possible, else skip.
        pytest.skip("2FA is currently enabled for the test account — cannot obtain access_token without OTP.")
    assert j.get("access_token"), j
    return j["access_token"]


@pytest.fixture(scope="session")
def H(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def cloud_bank_id(H):
    r = requests.get(f"{API}/entities/{HAPO_CLOUD}/bank-accounts", headers=H, timeout=30)
    assert r.status_code == 200, r.text
    banks = r.json()
    assert banks, "Hapo Cloud should already have at least one bank account"
    return banks[0]["id"]


# ------------------------- 1) BANK PDF IMPORT (P0) -------------------------
class TestBankPdfImport:
    def test_bank_pdf_parses_deterministically(self, H, cloud_bank_id):
        assert Path(PDF_PATH).exists(), f"Missing test PDF at {PDF_PATH}"
        with open(PDF_PATH, "rb") as fh:
            r = requests.post(
                f"{API}/entities/{HAPO_CLOUD}/bank-accounts/{cloud_bank_id}/ai-extract",
                headers=H, files={"file": ("sb_stmt.pdf", fh, "application/pdf")}, timeout=60,
            )
        assert r.status_code == 200, r.text
        job_id = r.json()["job_id"]

        # Poll — deterministic parser should be near-instant, but allow up to 60s.
        deadline = time.time() + 60
        job = None
        while time.time() < deadline:
            s = requests.get(
                f"{API}/entities/{HAPO_CLOUD}/bank-accounts/{cloud_bank_id}/ai-extract/{job_id}",
                headers=H, timeout=30)
            assert s.status_code == 200, s.text
            job = s.json()
            if job["status"] in ("done", "error"):
                break
            time.sleep(1.0)

        assert job is not None and job["status"] == "done", f"Job did not complete: {job}"
        rows = job.get("rows") or []
        assert len(rows) >= 400, f"Expected ~450 rows, got {len(rows)}"

        tot_in = round(sum(float(r["amount"]) for r in rows if r.get("direction") == "in"), 2)
        tot_out = round(sum(float(r["amount"]) for r in rows if r.get("direction") == "out"), 2)
        assert tot_in == 995552.15, f"tot_in={tot_in}"
        assert tot_out == 932899.14, f"tot_out={tot_out}"
        # Not all 'in' (bug regression)
        n_in = sum(1 for r in rows if r.get("direction") == "in")
        n_out = sum(1 for r in rows if r.get("direction") == "out")
        assert n_out > 0 and n_in > 0
        # Descriptions non-empty
        assert all((r.get("description") or "").strip() for r in rows[:20])


# ------------------------- 2) QUICK EXPENSE -------------------------
class TestQuickExpense:
    def test_create_quick_expense_posts_balanced_je(self, H):
        # Find an expense account and the bank/cash GL 1000
        accts = requests.get(f"{API}/entities/{HAPO_ELEC}/accounts", headers=H, timeout=30).json()
        exp = next((a for a in accts if a["account_type"] == "expense"), None)
        pay = next((a for a in accts if a.get("code") == "1000"), None)
        assert exp and pay, "Need an expense account and code 1000 bank/cash"
        payload = {
            "date": "2026-01-05",
            "supplier_name": "TEST_Woolworths",
            "expense_account_id": exp["id"],
            "payment_account_id": pay["id"],
            "amount": 115.0,
            "tax_percent": 15,
            "description": "TEST_QuickExpense",
        }
        r = requests.post(f"{API}/entities/{HAPO_ELEC}/expenses", headers=H, json=payload, timeout=30)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("ok") is True and j.get("journal_entry_id")
        je_id = j["journal_entry_id"]

        # Fetch back JE and check lines
        je = requests.get(f"{API}/entities/{HAPO_ELEC}/journal-entries/{je_id}", headers=H, timeout=30)
        assert je.status_code == 200, je.text
        je = je.json()
        assert je["status"] == "posted"
        assert round(je["total_debit"], 2) == round(je["total_credit"], 2) == 115.0
        # Expense debit = 100, VAT (1400) debit = 15, bank credit = 115
        by_code = {l["account_code"]: l for l in je["lines"]}
        assert "1400" in by_code
        assert round(by_code["1400"]["debit"], 2) == 15.0
        # Bank (1000) credit = 115
        assert round(by_code["1000"]["credit"], 2) == 115.0
        # Cleanup — void/delete not directly available for JEs; leave (TEST_ tagged).


# ------------------------- 3) SMART CATEGORISE (AI) -------------------------
class TestAiCategorize:
    def _get_or_create_bank_txn(self, H, entity_id, bank_id, direction="out"):
        # Try to find any existing unreconciled txn to reuse
        r = requests.get(
            f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/transactions",
            headers=H, timeout=60)
        assert r.status_code == 200, r.text
        for t in r.json():
            if t.get("direction") == direction and t.get("status") != "matched":
                return t
        # Create one via import
        imp = requests.post(
            f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/import",
            headers=H, json={"statement_name": "TEST_stmt", "rows": [{
                "date": "2026-01-05", "description": "TEST_UBER TRIP JHB",
                "amount": -123.45, "direction": direction}]}, timeout=30)
        assert imp.status_code in (200, 201), imp.text
        r = requests.get(
            f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/transactions",
            headers=H, timeout=60)
        return next(t for t in r.json() if t["description"].startswith("TEST_UBER"))

    def test_ai_categorize_out_returns_expense_account(self, H, cloud_bank_id):
        txn = self._get_or_create_bank_txn(H, HAPO_CLOUD, cloud_bank_id, "out")
        r = requests.post(
            f"{API}/entities/{HAPO_CLOUD}/bank-transactions/{txn['id']}/ai-categorize",
            headers=H, timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        for k in ("account_id", "account_code", "account_name", "label"):
            assert j.get(k), f"missing {k}: {j}"
        # Verify it's an expense account
        acct = requests.get(f"{API}/entities/{HAPO_CLOUD}/accounts", headers=H).json()
        picked = next((a for a in acct if a["id"] == j["account_id"]), None)
        assert picked and picked["account_type"] == "expense"


# ------------------------- 4) RECEIPT SCAN (AI) -------------------------
class TestReceiptScan:
    def test_receipt_ai_extract_returns_structured(self, H):
        with open(PDF_PATH, "rb") as fh:
            r = requests.post(
                f"{API}/entities/{HAPO_ELEC}/receipts/ai-extract",
                headers=H, files={"file": ("receipt.pdf", fh, "application/pdf")}, timeout=120,
            )
        # Some receipts may 422 if AI cannot parse; PDF here is a bank statement so
        # the model may still return partial data. Accept 200 with fields present,
        # otherwise a graceful 422.
        assert r.status_code in (200, 422), r.text
        if r.status_code == 200:
            j = r.json()
            assert "supplier_name" in j
            assert "lines" in j and isinstance(j["lines"], list)
            assert "total" in j
            assert "currency" in j
            assert "suggested_expense_account_id" in j
            assert "suggested_expense_account_name" in j


# ------------------------- 5) 2FA (email OTP) -------------------------
class TestTwoFA:
    def test_2fa_enable_login_wrong_code_then_disable(self, token):
        H = {"Authorization": f"Bearer {token}"}
        # Ensure clean baseline: disable first, then enable
        requests.post(f"{API}/auth/2fa/toggle", headers=H, json={"enabled": False}, timeout=30)
        try:
            r = requests.post(f"{API}/auth/2fa/toggle", headers=H, json={"enabled": True}, timeout=30)
            assert r.status_code == 200 and r.json().get("twofa_enabled") is True

            lg = requests.post(f"{API}/auth/login",
                               json={"email": EMAIL, "password": PASSWORD}, timeout=30)
            assert lg.status_code == 200, lg.text
            body = lg.json()
            assert body.get("twofa_required") is True
            assert body.get("email") == EMAIL
            assert "access_token" not in body

            wrong = requests.post(f"{API}/auth/2fa/verify",
                                  json={"email": EMAIL, "code": "000000"}, timeout=30)
            assert wrong.status_code == 401, wrong.text
        finally:
            # CRITICAL: always disable 2FA at the end so subsequent tests/logins work.
            off = requests.post(f"{API}/auth/2fa/toggle", headers=H,
                                json={"enabled": False}, timeout=30)
            assert off.status_code == 200 and off.json().get("twofa_enabled") is False

        # Confirm login works again with plain access_token
        lg2 = requests.post(f"{API}/auth/login",
                            json={"email": EMAIL, "password": PASSWORD}, timeout=30)
        assert lg2.status_code == 200 and lg2.json().get("access_token")


# ------------------------- 6) CONTACTS: fields + CSV import + delete guard -------------------------
class TestContacts:
    def test_create_update_persists_new_fields(self, H):
        payload = {
            "name": f"TEST_Co_{uuid.uuid4().hex[:6]}",
            "type": "supplier",
            "contact_person": "Jane Doe",
            "email": "jane@test.co.za",
            "phone": "0111111111",
            "billing_address": "1 Main St",
            "postal_address": "PO Box 99",
            "tax_number": "VAT12345",
        }
        r = requests.post(f"{API}/entities/{HAPO_ELEC}/contacts", headers=H, json=payload, timeout=30)
        assert r.status_code == 200, r.text
        c = r.json()
        cid = c["id"]
        assert c["contact_person"] == "Jane Doe"
        assert c["postal_address"] == "PO Box 99"

        upd = {**payload, "contact_person": "John Doe", "postal_address": "PO Box 100"}
        u = requests.put(f"{API}/entities/{HAPO_ELEC}/contacts/{cid}", headers=H, json=upd, timeout=30)
        assert u.status_code == 200, u.text
        assert u.json()["contact_person"] == "John Doe"
        assert u.json()["postal_address"] == "PO Box 100"

        # Delete unused contact — should succeed
        d = requests.delete(f"{API}/entities/{HAPO_ELEC}/contacts/{cid}", headers=H, timeout=30)
        assert d.status_code == 200 and d.json().get("ok") is True

    def test_csv_import_creates_and_updates(self, H):
        name = f"TEST_ImpCo_{uuid.uuid4().hex[:6]}"
        payload = {"contacts": [
            {"name": name, "type": "supplier", "contact_person": "Alice",
             "email": "a@x.co", "phone": "0212223333", "billing_address": "B1",
             "postal_address": "P1", "tax_number": "T1"}
        ]}
        r = requests.post(f"{API}/entities/{HAPO_ELEC}/contacts/import",
                          headers=H, json=payload, timeout=30)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("created") == 1 and j.get("updated") == 0

        # Re-import same → updated=1
        payload["contacts"][0]["contact_person"] = "Alice Updated"
        r2 = requests.post(f"{API}/entities/{HAPO_ELEC}/contacts/import",
                           headers=H, json=payload, timeout=30)
        assert r2.status_code == 200
        assert r2.json().get("updated") == 1

        # Verify persisted
        lst = requests.get(f"{API}/entities/{HAPO_ELEC}/contacts", headers=H, timeout=30).json()
        row = next((c for c in lst if c["name"] == name), None)
        assert row and row["contact_person"] == "Alice Updated"

        # Cleanup
        requests.delete(f"{API}/entities/{HAPO_ELEC}/contacts/{row['id']}", headers=H, timeout=30)

    def test_delete_blocked_when_contact_has_bills(self, H):
        # Use an existing customer that has invoices, or create a bill on a new supplier
        name = f"TEST_LinkedCo_{uuid.uuid4().hex[:6]}"
        c = requests.post(f"{API}/entities/{HAPO_ELEC}/contacts", headers=H,
                          json={"name": name, "type": "supplier"}, timeout=30).json()
        cid = c["id"]
        # Create a draft bill on this contact
        accts = requests.get(f"{API}/entities/{HAPO_ELEC}/accounts", headers=H).json()
        exp = next(a for a in accts if a["account_type"] == "expense")
        bill = {
            "contact_id": cid, "issue_date": "2026-01-05", "due_date": "2026-01-20",
            "currency": "ZAR", "status": "draft",
            "lines": [{"description": "x", "quantity": 1, "unit_price": 10, "account_id": exp["id"]}],
        }
        br = requests.post(f"{API}/entities/{HAPO_ELEC}/bills", headers=H, json=bill, timeout=30)
        assert br.status_code == 200, br.text
        bill_id = br.json()["id"]
        try:
            d = requests.delete(f"{API}/entities/{HAPO_ELEC}/contacts/{cid}", headers=H, timeout=30)
            assert d.status_code == 400
            detail = (d.json().get("detail") or "").lower()
            assert "bill" in detail, f"Expected clear error mentioning bills, got: {detail}"
        finally:
            # cleanup: delete bill, then contact
            requests.delete(f"{API}/entities/{HAPO_ELEC}/bills/{bill_id}", headers=H, timeout=30)
            requests.delete(f"{API}/entities/{HAPO_ELEC}/contacts/{cid}", headers=H, timeout=30)

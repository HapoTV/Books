"""Stage 16 tests: Auto-Reconcile suggested_match + Year-on-Year prior columns."""
import os
import uuid
import pytest
import requests
from datetime import date
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL not set"
API = f"{BASE_URL}/api"
EMAIL = "dumile@hapogroup.co.za"
PASSWORD = "Hapo@2026"
HAPO_ELEC_ID = "5313db7f-91dd-4479-a500-f28b287297ad"


@pytest.fixture(scope="session")
def token():
    r = requests.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def h(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="session")
def entities(h):
    r = requests.get(f"{API}/entities", headers=h, timeout=30)
    assert r.status_code == 200
    return r.json()


# ---------- Year-on-Year Reports ----------
class TestYoY:
    def test_pl_has_prior_for_hapo_electronics(self, h):
        r = requests.get(f"{API}/entities/{HAPO_ELEC_ID}/reports/profit-loss", headers=h, timeout=30)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("has_prior") is True, "Hapo Electronics has opening balances → has_prior must be True"
        assert "prior_total_revenue" in data
        assert "prior_total_expense" in data
        for line in data.get("revenue", []) + data.get("expense", []):
            assert "prior" in line, f"Missing 'prior' in {line}"
            assert isinstance(line["prior"], (int, float))

    def test_bs_has_prior_for_hapo_electronics(self, h):
        r = requests.get(f"{API}/entities/{HAPO_ELEC_ID}/reports/balance-sheet", headers=h, timeout=30)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("has_prior") is True
        for k in ("prior_total_assets", "prior_total_liabilities", "prior_total_equity"):
            assert k in data, f"Missing {k}"
        for line in data.get("assets", []) + data.get("liabilities", []) + data.get("equity", []):
            assert "prior" in line

    def test_no_prior_when_no_opening_balances(self, h, entities):
        # Find an entity without opening_balance journal entries
        target = None
        for e in entities:
            if e["id"] == HAPO_ELEC_ID:
                continue
            r = requests.get(f"{API}/entities/{e['id']}/reports/profit-loss", headers=h, timeout=30)
            if r.status_code == 200 and r.json().get("has_prior") is False:
                target = e
                break
        if not target:
            pytest.skip("All entities have opening balances; cannot test has_prior=False path")
        data = requests.get(f"{API}/entities/{target['id']}/reports/profit-loss", headers=h, timeout=30).json()
        assert data["has_prior"] is False
        assert "prior_total_revenue" not in data
        bs = requests.get(f"{API}/entities/{target['id']}/reports/balance-sheet", headers=h, timeout=30).json()
        assert bs["has_prior"] is False
        assert "prior_total_assets" not in bs


# ---------- Auto-Reconcile ----------
@pytest.fixture(scope="module")
def recon_ctx(h, entities):
    """Build (or reuse) an entity with: a bank account, a sent invoice, a payment
    against the bank account, and a matching imported bank transaction."""
    # Prefer a subsidiary (not the parent Hapo Group). Use the first that has contacts+revenue accounts.
    chosen = None
    for e in entities:
        eid = e["id"]
        contacts = requests.get(f"{API}/entities/{eid}/contacts", headers=h, timeout=30).json()
        accts = requests.get(f"{API}/entities/{eid}/accounts", headers=h, timeout=30).json()
        rev = [a for a in accts if a.get("account_type") == "revenue"]
        bank_gls = [a for a in accts if a.get("account_subtype") in ("bank", "cash")]
        cust = [c for c in contacts if c.get("type") in ("customer", "both")]
        if cust and rev and bank_gls:
            chosen = {"entity": e, "contacts": cust, "rev": rev, "bank_gls": bank_gls, "accts": accts}
            break
    assert chosen, "No subsidiary entity has customers+revenue+bank accounts to run auto-reconcile test"

    eid = chosen["entity"]["id"]
    bank_gl = chosen["bank_gls"][0]

    # Reuse or create bank account
    banks = requests.get(f"{API}/entities/{eid}/bank-accounts", headers=h, timeout=30).json()
    bank = next((b for b in banks if b["gl_account_id"] == bank_gl["id"]), None)
    if not bank:
        r = requests.post(
            f"{API}/entities/{eid}/bank-accounts", headers=h, timeout=30,
            json={"name": f"TEST Bank {uuid.uuid4().hex[:6]}", "gl_account_id": bank_gl["id"], "currency": "ZAR"},
        )
        assert r.status_code == 200, r.text
        bank = r.json()

    # Unique amount to guarantee no collision
    amount = round(1000 + (uuid.uuid4().int % 100000) / 100.0, 2)
    today = date.today().isoformat()

    # Create + send invoice
    inv_payload = {
        "contact_id": chosen["contacts"][0]["id"],
        "issue_date": today, "due_date": today,
        "currency": "ZAR", "status": "sent",
        "lines": [{"description": "TEST auto-reconcile", "quantity": 1, "unit_price": amount,
                   "account_id": chosen["rev"][0]["id"]}],
    }
    r = requests.post(f"{API}/entities/{eid}/invoices", headers=h, timeout=30, json=inv_payload)
    assert r.status_code == 200, r.text
    inv = r.json()

    # Record payment (uses bank GL id, not bank_account id)
    r = requests.post(
        f"{API}/entities/{eid}/invoices/{inv['id']}/payment", headers=h, timeout=30,
        json={"date": today, "amount": inv["total"], "bank_account_id": bank_gl["id"],
              "method": "eft", "reference": f"TESTPMT-{uuid.uuid4().hex[:6]}"},
    )
    assert r.status_code == 200, r.text

    # Import bank transaction with same amount and direction=in
    r = requests.post(
        f"{API}/entities/{eid}/bank-accounts/{bank['id']}/import", headers=h, timeout=30,
        json={"statement_name": "TEST stmt",
              "rows": [
                  {"date": today, "description": "Deposit ABC", "amount": inv["total"], "direction": "in"},
                  # Non-matching noise: unusual amount
                  {"date": today, "description": "Random fee", "amount": 0.07, "direction": "out"},
              ]},
    )
    assert r.status_code == 200, r.text

    return {"eid": eid, "bank": bank, "amount": inv["total"], "invoice_id": inv["id"]}


class TestAutoReconcile:
    def test_suggested_match_populated_on_matching_txn(self, h, recon_ctx):
        eid = recon_ctx["eid"]
        bank_id = recon_ctx["bank"]["id"]
        r = requests.get(f"{API}/entities/{eid}/bank-accounts/{bank_id}/transactions", headers=h, timeout=30)
        assert r.status_code == 200, r.text
        txns = r.json()
        # Find our matching in-txn (amount + description)
        matching = [t for t in txns if t.get("description") == "Deposit ABC" and abs(t["amount"] - recon_ctx["amount"]) < 0.01]
        assert matching, "Imported matching txn not found"
        t = matching[0]
        assert t.get("suggested_match") is not None, f"suggested_match should be populated: {t}"
        sm = t["suggested_match"]
        assert sm.get("journal_entry_id")
        assert "reference" in sm
        assert "date" in sm

    def test_suggested_match_null_for_nonmatching(self, h, recon_ctx):
        eid = recon_ctx["eid"]
        bank_id = recon_ctx["bank"]["id"]
        txns = requests.get(f"{API}/entities/{eid}/bank-accounts/{bank_id}/transactions", headers=h, timeout=30).json()
        noise = [t for t in txns if t.get("description") == "Random fee" and abs(t["amount"] - 0.07) < 0.01]
        assert noise, "Noise txn not found"
        assert noise[0].get("suggested_match") is None

    def test_one_click_match_and_used_ids_exclusion(self, h, recon_ctx):
        eid = recon_ctx["eid"]
        bank_id = recon_ctx["bank"]["id"]
        txns = requests.get(f"{API}/entities/{eid}/bank-accounts/{bank_id}/transactions", headers=h, timeout=30).json()
        t = next(t for t in txns if t.get("description") == "Deposit ABC" and abs(t["amount"] - recon_ctx["amount"]) < 0.01)
        sm = t["suggested_match"]
        je_id = sm["journal_entry_id"]

        # Import a second identical 'in' transaction BEFORE matching so we can test exclusion
        today = t["date"]
        r = requests.post(
            f"{API}/entities/{eid}/bank-accounts/{bank_id}/import", headers=h, timeout=30,
            json={"statement_name": "TEST stmt 2",
                  "rows": [{"date": today, "description": "Deposit ABC 2", "amount": recon_ctx["amount"], "direction": "in"}]},
        )
        assert r.status_code == 200

        # Match the first
        r = requests.post(f"{API}/entities/{eid}/bank-transactions/{t['id']}/match", headers=h, timeout=30,
                          json={"journal_entry_id": je_id})
        assert r.status_code == 200, r.text

        # Re-list
        txns2 = requests.get(f"{API}/entities/{eid}/bank-accounts/{bank_id}/transactions", headers=h, timeout=30).json()
        # Original matched txn now has status matched → suggested_match must be None
        orig = next(x for x in txns2 if x["id"] == t["id"])
        assert orig.get("status") == "matched"
        assert orig.get("suggested_match") is None, "Matched txn must not carry a suggestion"

        # Second identical txn must not be offered the same JE (used_ids exclusion)
        dup = next(x for x in txns2 if x.get("description") == "Deposit ABC 2")
        sm2 = dup.get("suggested_match")
        if sm2 is not None:
            assert sm2["journal_entry_id"] != je_id, "Already-used JE was offered as suggestion again"

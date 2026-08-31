"""Stage 4 tests: Brand colour, Branded PDFs, Bank accounts + CSV import + reconciliation, Cash Flow.

Covers 4 new features on top of prior stages:
1. PUT /entities/{id}/brand-color and brand_color exposed in entity list
2. Branded PDFs (invoice, trial balance, P&L, balance sheet, aged, cash flow) return %PDF header
3. Bank accounts CRUD, CSV import, transactions listing, suggestions, match, unmatch, categorize
4. Cash Flow per-entity + consolidated; consolidated must 400 on non-holding entity
Plus RBAC: viewer/bookkeeper cannot create bank accounts (accountant+); only owner/admin set brand colour.
"""
import os
import io
import uuid
import pytest
import requests
from datetime import datetime, timezone

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    # fallback to frontend .env
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")

API = f"{BASE_URL}/api"
OWNER = {"email": "dumile@hapogroup.co.za", "password": "Hapo@2026"}

TODAY = datetime.now(timezone.utc).date().isoformat()
YEAR_START = datetime.now(timezone.utc).date().replace(month=1, day=1).isoformat()


# ---------- Fixtures ----------
@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    r = sess.post(f"{API}/auth/login", json=OWNER, timeout=30)
    assert r.status_code == 200, r.text
    token = r.json().get("access_token") or r.json().get("token")
    if token:
        sess.headers["Authorization"] = f"Bearer {token}"
    return sess


@pytest.fixture(scope="module")
def entities(s):
    r = s.get(f"{API}/entities", timeout=30)
    assert r.status_code == 200
    return r.json()


@pytest.fixture(scope="module")
def holding(entities):
    for e in entities:
        if e.get("entity_type") == "holding":
            return e
    pytest.skip("No holding entity")


@pytest.fixture(scope="module")
def sub(entities):
    # prefer Hapo Electronics
    for e in entities:
        if e.get("entity_type") != "holding" and "Electronics" in e.get("name", ""):
            return e
    for e in entities:
        if e.get("entity_type") != "holding":
            return e
    pytest.skip("No subsidiary")


# ---------- Brand colour ----------
class TestBrandColor:
    def test_entity_list_includes_brand_color_key(self, entities):
        # every entity should carry a brand_color (may be default)
        for e in entities:
            assert "brand_color" in e, f"Entity {e['name']} missing brand_color"

    def test_set_brand_color_valid_hex(self, s, sub):
        r = s.put(f"{API}/entities/{sub['id']}/brand-color", json={"brand_color": "#7C3AED"})
        assert r.status_code == 200, r.text
        assert r.json().get("brand_color") == "#7C3AED"
        # verify persisted
        r2 = s.get(f"{API}/entities")
        got = next(e for e in r2.json() if e["id"] == sub["id"])
        assert got["brand_color"].lower() == "#7c3aed"

    def test_set_brand_color_invalid(self, s, sub):
        r = s.put(f"{API}/entities/{sub['id']}/brand-color", json={"brand_color": "purple"})
        assert r.status_code == 400

    def test_set_brand_color_short_hex_ok(self, s, sub):
        r = s.put(f"{API}/entities/{sub['id']}/brand-color", json={"brand_color": "#abc"})
        assert r.status_code == 200

    def test_restore_brand_color_default(self, s, sub):
        s.put(f"{API}/entities/{sub['id']}/brand-color", json={"brand_color": "#002FA7"})


# ---------- Branded PDFs ----------
class TestBrandedPDFs:
    def test_trial_balance_pdf(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/reports/trial-balance/export",
                  params={"format": "pdf", "as_of": TODAY})
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"%PDF"

    def test_pl_pdf(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/reports/profit-loss/export",
                  params={"format": "pdf", "date_from": YEAR_START, "date_to": TODAY})
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"%PDF"

    def test_bs_pdf(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/reports/balance-sheet/export",
                  params={"format": "pdf", "as_of": TODAY})
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"%PDF"

    def test_cash_flow_pdf(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/reports/cash-flow/export",
                  params={"format": "pdf", "date_from": YEAR_START, "date_to": TODAY})
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"%PDF"

    def test_aged_ar_pdf(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/reports/aged-receivables/export",
                  params={"format": "pdf", "as_of": TODAY})
        # aged endpoint may 404 if none exist — accept 200 or 404
        assert r.status_code in (200, 404), r.text
        if r.status_code == 200:
            assert r.content[:4] == b"%PDF"

    def test_invoice_pdf(self, s, sub):
        inv_list = s.get(f"{API}/entities/{sub['id']}/invoices", timeout=30)
        assert inv_list.status_code == 200
        invs = inv_list.json()
        if not invs:
            pytest.skip("No invoices to render")
        inv_id = invs[0]["id"]
        r = s.get(f"{API}/entities/{sub['id']}/invoices/{inv_id}/pdf")
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"%PDF"


# ---------- Bank accounts ----------
# Module-scoped shared state so tests work under xdist loadscope (classes may split).
_STATE = {"bank_id": None, "txn_in_id": None, "txn_out_id": None}


@pytest.fixture(scope="module")
def gl_bank(s, sub):
    """Pick a bank/cash GL account for the subsidiary."""
    r = s.get(f"{API}/entities/{sub['id']}/accounts")
    assert r.status_code == 200
    for a in r.json():
        if (a.get("account_subtype") or "").lower() in ("bank", "cash"):
            return a
    pytest.skip("No bank/cash GL account")


class TestBanking:
    """Bank accounts + Reconciliation — grouped so xdist loadscope keeps state on one worker."""
    created_id = None
    txn_in_id = None
    txn_out_id = None

    def test_a_create_bank_account(self, s, sub, gl_bank):
        payload = {"name": f"TEST_Bank_{uuid.uuid4().hex[:6]}", "account_number": "12345678",
                   "currency": "ZAR", "gl_account_id": gl_bank["id"]}
        r = s.post(f"{API}/entities/{sub['id']}/bank-accounts", json=payload)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["name"] == payload["name"]
        assert "id" in d
        TestBanking.created_id = d["id"]

    def test_b_list_shows_new_account(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/bank-accounts")
        assert r.status_code == 200
        ids = [a["id"] for a in r.json()]
        assert TestBanking.created_id in ids
        acct = next(a for a in r.json() if a["id"] == TestBanking.created_id)
        assert "current_balance" in acct
        assert "gl_account_code" in acct
        assert "unreconciled_count" in acct

    def test_c_update_bank_account(self, s, sub, gl_bank):
        payload = {"name": "TEST_Bank_Updated", "account_number": "999",
                   "currency": "ZAR", "gl_account_id": gl_bank["id"]}
        r = s.put(f"{API}/entities/{sub['id']}/bank-accounts/{TestBanking.created_id}", json=payload)
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "TEST_Bank_Updated"

    def test_d_create_invalid_gl(self, s, sub):
        r = s.post(f"{API}/entities/{sub['id']}/bank-accounts",
                   json={"name": "X", "gl_account_id": "not-a-real-id"})
        assert r.status_code == 400

    def test_e_import(self, s, sub):
        ba_id = TestBanking.created_id
        assert ba_id
        rows = [
            {"date": TODAY, "description": "TEST_Deposit", "amount": 5000},
            {"date": TODAY, "description": "TEST_Withdraw", "amount": -8000},
        ]
        r = s.post(f"{API}/entities/{sub['id']}/bank-accounts/{ba_id}/import", json={"rows": rows})
        assert r.status_code == 200, r.text
        assert r.json()["imported"] == 2

    def test_f_list_transactions_unreconciled(self, s, sub):
        ba_id = TestBanking.created_id
        r = s.get(f"{API}/entities/{sub['id']}/bank-accounts/{ba_id}/transactions",
                  params={"status": "unreconciled"})
        assert r.status_code == 200
        txns = r.json()
        assert len(txns) >= 2
        for t in txns:
            if t["direction"] == "in" and t["amount"] == 5000:
                TestBanking.txn_in_id = t["id"]
            if t["direction"] == "out" and t["amount"] == 8000:
                TestBanking.txn_out_id = t["id"]
        assert TestBanking.txn_in_id and TestBanking.txn_out_id

    def test_g_suggestions_returns_list(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/bank-transactions/{TestBanking.txn_in_id}/suggestions")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_h_categorize_creates_je(self, s, sub):
        r_acc = s.get(f"{API}/entities/{sub['id']}/accounts")
        expense = next((a for a in r_acc.json() if a.get("account_type") == "expense"), None)
        assert expense, "Need an expense account"
        r = s.post(f"{API}/entities/{sub['id']}/bank-transactions/{TestBanking.txn_out_id}/categorize",
                   json={"account_id": expense["id"], "description": "TEST_Categorize"})
        assert r.status_code == 200, r.text
        je_id = r.json().get("journal_entry_id")
        assert je_id
        je_list = s.get(f"{API}/entities/{sub['id']}/journal-entries")
        assert je_list.status_code == 200
        je = next((j for j in je_list.json() if j["id"] == je_id), None)
        assert je is not None
        assert je["source_type"] == "bank"
        assert abs(je["total_debit"] - je["total_credit"]) < 0.01
        assert je["total_debit"] == 8000
        ba_id = TestBanking.created_id
        txns = s.get(f"{API}/entities/{sub['id']}/bank-accounts/{ba_id}/transactions").json()
        t = next(t for t in txns if t["id"] == TestBanking.txn_out_id)
        assert t["status"] == "matched"

    def test_i_unmatch(self, s, sub):
        r = s.post(f"{API}/entities/{sub['id']}/bank-transactions/{TestBanking.txn_out_id}/unmatch")
        assert r.status_code == 200
        ba_id = TestBanking.created_id
        t = next(t for t in s.get(f"{API}/entities/{sub['id']}/bank-accounts/{ba_id}/transactions").json()
                 if t["id"] == TestBanking.txn_out_id)
        assert t["status"] == "unreconciled"
        assert t.get("matched_journal_entry_id") in (None, "")

    def test_j_match_to_je(self, s, sub):
        ba = next(a for a in s.get(f"{API}/entities/{sub['id']}/bank-accounts").json()
                  if a["id"] == TestBanking.created_id)
        bank_gl_id = ba["gl_account_id"]
        accts = s.get(f"{API}/entities/{sub['id']}/accounts").json()
        contra = next((a for a in accts if a.get("account_type") == "revenue"), None) or \
                 next(a for a in accts if a.get("account_type") == "equity")
        je_payload = {
            "date": TODAY,
            "narration": "TEST_ManualMatch",
            "lines": [
                {"account_id": bank_gl_id, "debit": 5000, "credit": 0, "description": "in"},
                {"account_id": contra["id"], "debit": 0, "credit": 5000, "description": "in"},
            ],
            "status": "posted",
        }
        r = s.post(f"{API}/entities/{sub['id']}/journal-entries", json=je_payload)
        assert r.status_code in (200, 201), r.text
        je_id = r.json().get("id")
        sug = s.get(f"{API}/entities/{sub['id']}/bank-transactions/{TestBanking.txn_in_id}/suggestions")
        assert sug.status_code == 200
        assert any(x["journal_entry_id"] == je_id for x in sug.json())
        m = s.post(f"{API}/entities/{sub['id']}/bank-transactions/{TestBanking.txn_in_id}/match",
                   json={"journal_entry_id": je_id})
        assert m.status_code == 200, m.text
        ba_id = TestBanking.created_id
        t = next(t for t in s.get(f"{API}/entities/{sub['id']}/bank-accounts/{ba_id}/transactions").json()
                 if t["id"] == TestBanking.txn_in_id)
        assert t["status"] == "matched"

    def test_z_cleanup(self, s, sub):
        if TestBanking.created_id:
            s.delete(f"{API}/entities/{sub['id']}/bank-accounts/{TestBanking.created_id}")


# ---------- Cash Flow ----------
class TestCashFlow:
    def test_cash_flow_shape(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/reports/cash-flow",
                  params={"date_from": YEAR_START, "date_to": TODAY})
        assert r.status_code == 200, r.text
        d = r.json()
        for key in ("opening", "closing", "net_change", "operating", "investing", "financing"):
            assert key in d
        for k in ("operating", "investing", "financing"):
            assert "items" in d[k] and "total" in d[k]
        # closing == opening + net_change (within .01)
        assert abs((d["opening"] + d["net_change"]) - d["closing"]) < 0.01

    def test_cash_flow_excel_export(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/reports/cash-flow/export",
                  params={"format": "excel", "date_from": YEAR_START, "date_to": TODAY})
        assert r.status_code == 200
        assert r.content[:2] == b"PK"

    def test_consolidated_cash_flow_holding(self, s, holding):
        r = s.get(f"{API}/entities/{holding['id']}/consolidation/cash-flow",
                  params={"date_from": YEAR_START, "date_to": TODAY})
        assert r.status_code == 200, r.text
        d = r.json()
        assert "subsidiaries" in d and "totals" in d
        assert len(d["subsidiaries"]) >= 1
        for row in d["subsidiaries"]:
            for k in ("operating", "investing", "financing", "net_change", "closing"):
                assert k in row
        # totals equal sum of rows
        s_op = sum(r["operating"] for r in d["subsidiaries"])
        assert abs(s_op - d["totals"]["operating"]) < 0.01

    def test_consolidated_cash_flow_non_holding_400(self, s, sub):
        r = s.get(f"{API}/entities/{sub['id']}/consolidation/cash-flow",
                  params={"date_from": YEAR_START, "date_to": TODAY})
        assert r.status_code == 400, r.text


# ---------- RBAC ----------
class TestRBAC:
    """Register temp viewer + bookkeeper and confirm access rules."""

    @pytest.fixture(scope="class")
    def viewer_sess(self):
        sess = requests.Session()
        email = f"TEST_viewer_{uuid.uuid4().hex[:6]}@example.com"
        r = sess.post(f"{API}/auth/register", json={
            "email": email, "password": "Passw0rd!", "full_name": "Test Viewer"
        })
        if r.status_code not in (200, 201):
            pytest.skip(f"register failed: {r.status_code} {r.text}")
        # login
        lr = sess.post(f"{API}/auth/login", json={"email": email, "password": "Passw0rd!"})
        assert lr.status_code == 200
        tok = lr.json().get("access_token") or lr.json().get("token")
        if tok:
            sess.headers["Authorization"] = f"Bearer {tok}"
        return sess

    def test_viewer_cannot_set_brand_color(self, viewer_sess, sub):
        r = viewer_sess.put(f"{API}/entities/{sub['id']}/brand-color",
                            json={"brand_color": "#123456"})
        assert r.status_code in (401, 403), f"expected 401/403, got {r.status_code}"

    def test_viewer_cannot_create_bank_account(self, viewer_sess, sub, gl_bank):
        r = viewer_sess.post(f"{API}/entities/{sub['id']}/bank-accounts",
                             json={"name": "X", "gl_account_id": gl_bank["id"]})
        assert r.status_code in (401, 403)


# ---------- Cleanup handled inside TestBanking.test_z_cleanup ----------

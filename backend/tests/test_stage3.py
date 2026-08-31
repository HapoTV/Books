"""Backend tests for Hapo Group Accounting Stage 3:
Bills & Payables, P&L / Balance Sheet reports, Aged Reports, Group Consolidation, RBAC."""
import os
import uuid
import pytest
import requests


def _load_backend_url():
    v = os.environ.get("REACT_APP_BACKEND_URL")
    if v:
        return v
    p = "/app/frontend/.env"
    for line in open(p):
        if line.startswith("REACT_APP_BACKEND_URL="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("REACT_APP_BACKEND_URL not set")


BASE_URL = _load_backend_url().rstrip("/")
OWNER_EMAIL = "dumile@hapogroup.co.za"
OWNER_PW = "Hapo@2026"


# ---------------- fixtures ----------------
@pytest.fixture(scope="session")
def owner_headers():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": OWNER_EMAIL, "password": OWNER_PW}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def viewer_headers():
    email = f"viewer3_{uuid.uuid4().hex[:8]}@test.com"
    r = requests.post(f"{BASE_URL}/api/auth/register",
                      json={"email": email, "password": "Viewer@2026",
                            "full_name": "Test Viewer 3"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def entities(owner_headers):
    r = requests.get(f"{BASE_URL}/api/entities", headers=owner_headers, timeout=30)
    assert r.status_code == 200
    return r.json()


@pytest.fixture(scope="session")
def subsidiary_id(entities):
    for e in entities:
        if e.get("entity_type") == "subsidiary" and "Electronics" in e["name"]:
            return e["id"]
    for e in entities:
        if e.get("entity_type") == "subsidiary":
            return e["id"]
    pytest.skip("no subsidiary")


@pytest.fixture(scope="session")
def group_id(entities):
    for e in entities:
        if e.get("entity_type") == "holding":
            return e["id"]
    pytest.skip("no holding")


@pytest.fixture(scope="session")
def accounts(owner_headers, subsidiary_id):
    r = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/accounts",
                     headers=owner_headers, timeout=30)
    assert r.status_code == 200
    return {a["code"]: a for a in r.json()}


@pytest.fixture(scope="session")
def vat_rate_id(owner_headers, subsidiary_id):
    r = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/tax-rates",
                     headers=owner_headers, timeout=30)
    for rate in r.json():
        if abs(rate["rate_percent"] - 15) < 0.01:
            return rate["id"]
    pytest.skip("no 15% VAT")


@pytest.fixture(scope="session")
def supplier_id(owner_headers, subsidiary_id):
    r = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/contacts",
                      json={"name": f"TEST_Supplier_{uuid.uuid4().hex[:5]}",
                            "type": "supplier", "email": "sup@test.com"},
                      headers=owner_headers, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _bill_payload(supplier_id, expense_acc_id, vat_rate_id, status="draft", qty=1, price=8000):
    return {
        "contact_id": supplier_id,
        "issue_date": "2026-01-10",
        "due_date": "2026-02-10",
        "status": status,
        "lines": [{"description": "TEST bill line", "quantity": qty, "unit_price": price,
                   "account_id": expense_acc_id, "tax_rate_id": vat_rate_id}],
    }


@pytest.fixture(scope="session")
def expense_acc(accounts):
    for a in accounts.values():
        if a["account_type"] == "expense":
            return a
    pytest.skip("no expense account")


# ---------------- Bills ----------------
class TestBills:
    def test_create_draft_no_je(self, owner_headers, subsidiary_id, supplier_id, expense_acc, vat_rate_id):
        payload = _bill_payload(supplier_id, expense_acc["id"], vat_rate_id, "draft")
        r = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["subtotal"] == 8000
        assert b["tax_total"] == 1200
        assert b["total"] == 9200
        assert b["status"] == "draft"
        assert b["journal_entry_id"] is None

    def test_approve_and_post_creates_balanced_je(self, owner_headers, subsidiary_id, supplier_id, expense_acc, vat_rate_id):
        payload = _bill_payload(supplier_id, expense_acc["id"], vat_rate_id, "awaiting")
        r = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["status"] == "awaiting"
        assert b["journal_entry_id"]
        # fetch JE
        rj = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/journal-entries/{b['journal_entry_id']}",
                          headers=owner_headers, timeout=30)
        je = rj.json()
        assert je["source_type"] == "bill"
        assert je["total_debit"] == je["total_credit"] == 9200
        # lines: Dr expense 8000, Dr VAT Input 1400 = 1200, Cr AP 2000 = 9200
        ap = next(l for l in je["lines"] if l["account_code"] == "2000")
        vat = next(l for l in je["lines"] if l["account_code"] == "1400")
        exp = next(l for l in je["lines"] if l["account_code"] == expense_acc["code"])
        assert ap["credit"] == 9200
        assert vat["debit"] == 1200
        assert exp["debit"] == 8000

    def test_approve_action_on_draft(self, owner_headers, subsidiary_id, supplier_id, expense_acc, vat_rate_id):
        r = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills",
                          json=_bill_payload(supplier_id, expense_acc["id"], vat_rate_id, "draft", price=500),
                          headers=owner_headers, timeout=30)
        bid = r.json()["id"]
        ra = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}/approve",
                           headers=owner_headers, timeout=30)
        assert ra.status_code == 200
        # second approve → 400
        ra2 = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}/approve",
                            headers=owner_headers, timeout=30)
        assert ra2.status_code == 400
        # edit sent bill → 400
        upd = _bill_payload(supplier_id, expense_acc["id"], vat_rate_id, "awaiting", price=600)
        re = requests.put(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}",
                          json=upd, headers=owner_headers, timeout=30)
        assert re.status_code == 400

    def test_payment_flow_and_overpayment(self, owner_headers, subsidiary_id, supplier_id, expense_acc, vat_rate_id, accounts):
        r = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills",
                          json=_bill_payload(supplier_id, expense_acc["id"], vat_rate_id, "awaiting", price=1000),
                          headers=owner_headers, timeout=30)
        b = r.json()
        assert b["total"] == 1150
        bid = b["id"]
        bank = accounts["1000"]
        # partial
        rp = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}/payment",
                           json={"date": "2026-01-11", "amount": 500, "bank_account_id": bank["id"], "method": "eft"},
                           headers=owner_headers, timeout=30)
        assert rp.status_code == 200, rp.text
        assert rp.json()["status"] == "partial"
        # overpayment
        rp2 = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}/payment",
                            json={"date": "2026-01-11", "amount": 5000, "bank_account_id": bank["id"], "method": "eft"},
                            headers=owner_headers, timeout=30)
        assert rp2.status_code == 400
        # pay remainder
        rp3 = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}/payment",
                            json={"date": "2026-01-11", "amount": 650, "bank_account_id": bank["id"], "method": "eft"},
                            headers=owner_headers, timeout=30)
        assert rp3.status_code == 200
        assert rp3.json()["status"] == "paid"
        # void blocked when amount_paid>0
        rv = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}/void",
                           headers=owner_headers, timeout=30)
        assert rv.status_code == 400
        # payment JEs balanced (Dr AP / Cr Bank)
        jes = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/journal-entries",
                           headers=owner_headers, timeout=30).json()
        pmt = [j for j in jes if j.get("source_type") == "payment" and j.get("source_id") == bid]
        assert len(pmt) == 2
        for j in pmt:
            assert j["total_debit"] == j["total_credit"]
            ap_line = next(l for l in j["lines"] if l["account_code"] == "2000")
            bank_line = next(l for l in j["lines"] if l["account_code"] == "1000")
            assert ap_line["debit"] > 0 and bank_line["credit"] > 0

    def test_only_draft_editable(self, owner_headers, subsidiary_id, supplier_id, expense_acc, vat_rate_id):
        r = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills",
                          json=_bill_payload(supplier_id, expense_acc["id"], vat_rate_id, "draft", price=300),
                          headers=owner_headers, timeout=30)
        bid = r.json()["id"]
        # edit draft OK
        upd = _bill_payload(supplier_id, expense_acc["id"], vat_rate_id, "draft", price=400)
        r2 = requests.put(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}",
                          json=upd, headers=owner_headers, timeout=30)
        assert r2.status_code == 200
        assert r2.json()["subtotal"] == 400
        # approve then edit → 400
        requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}/approve",
                      headers=owner_headers, timeout=30)
        r3 = requests.put(f"{BASE_URL}/api/entities/{subsidiary_id}/bills/{bid}",
                          json=upd, headers=owner_headers, timeout=30)
        assert r3.status_code == 400

    def test_viewer_cannot_create_bill(self, viewer_headers, subsidiary_id, supplier_id, expense_acc, vat_rate_id):
        r = requests.post(f"{BASE_URL}/api/entities/{subsidiary_id}/bills",
                          json=_bill_payload(supplier_id, expense_acc["id"], vat_rate_id),
                          headers=viewer_headers, timeout=30)
        assert r.status_code == 403


# ---------------- P&L and Balance Sheet ----------------
class TestFinancialReports:
    def test_pl_returns_sections(self, owner_headers, subsidiary_id):
        r = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/profit-loss?date_from=2026-01-01&date_to=2026-12-31",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "revenue" in d and "expense" in d
        assert "total_revenue" in d and "total_expense" in d and "net_income" in d
        assert d["net_income"] == round(d["total_revenue"] - d["total_expense"], 2)

    def test_pl_export_pdf_excel(self, owner_headers, subsidiary_id):
        rp = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/profit-loss/export?format=pdf&date_from=2026-01-01&date_to=2026-12-31",
                          headers=owner_headers, timeout=60)
        assert rp.status_code == 200
        assert rp.content[:4] == b"%PDF"
        re = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/profit-loss/export?format=excel&date_from=2026-01-01&date_to=2026-12-31",
                          headers=owner_headers, timeout=60)
        assert re.status_code == 200
        assert re.content[:2] == b"PK"

    def test_bs_balanced(self, owner_headers, subsidiary_id):
        r = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/balance-sheet?as_of=2026-12-31",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "assets" in d and "liabilities" in d and "equity" in d
        assert "total_assets" in d and "total_liabilities" in d and "total_equity" in d
        assert d["balanced"] is True, f"A={d['total_assets']} L+E={d['total_liabilities']+d['total_equity']}"

    def test_bs_export(self, owner_headers, subsidiary_id):
        rp = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/balance-sheet/export?format=pdf&as_of=2026-12-31",
                          headers=owner_headers, timeout=60)
        assert rp.status_code == 200 and rp.content[:4] == b"%PDF"
        re = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/balance-sheet/export?format=excel&as_of=2026-12-31",
                          headers=owner_headers, timeout=60)
        assert re.status_code == 200 and re.content[:2] == b"PK"


# ---------------- Aged Reports ----------------
class TestAgedReports:
    def test_aged_receivables(self, owner_headers, subsidiary_id):
        r = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/aged-receivables?as_of=2026-12-31",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "rows" in d and "totals" in d
        for k in ["current", "d30", "d60", "d90", "d90plus", "total"]:
            assert k in d["totals"]

    def test_aged_payables(self, owner_headers, subsidiary_id):
        r = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/aged-payables?as_of=2026-12-31",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "rows" in d and "totals" in d
        # After bills tests there should be at least one supplier row
        # (not strictly required but a good sanity check)
        assert isinstance(d["rows"], list)

    def test_aged_exports(self, owner_headers, subsidiary_id):
        for kind in ["aged-receivables", "aged-payables"]:
            rp = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/{kind}/export?format=pdf&as_of=2026-12-31",
                              headers=owner_headers, timeout=60)
            assert rp.status_code == 200 and rp.content[:4] == b"%PDF", kind
            re = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/reports/{kind}/export?format=excel&as_of=2026-12-31",
                              headers=owner_headers, timeout=60)
            assert re.status_code == 200 and re.content[:2] == b"PK", kind


# ---------------- Consolidation ----------------
class TestConsolidation:
    def test_summary_on_group(self, owner_headers, group_id):
        r = requests.get(f"{BASE_URL}/api/entities/{group_id}/consolidation/summary?as_of=2026-12-31&date_from=2026-01-01",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "subsidiaries" in d and "totals" in d
        assert len(d["subsidiaries"]) == 6, f"expected 6 subsidiaries, got {len(d['subsidiaries'])}"
        # totals keys
        for k in ["total_assets", "total_liabilities", "total_equity", "total_revenue", "total_expense", "net_income"]:
            assert k in d["totals"]

    def test_consolidated_pl(self, owner_headers, group_id):
        r = requests.get(f"{BASE_URL}/api/entities/{group_id}/consolidation/profit-loss?date_from=2026-01-01&as_of=2026-12-31",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "subsidiaries" in d and len(d["subsidiaries"]) == 6
        assert "revenue" in d and "expense" in d
        assert "revenue_totals" in d and "expense_totals" in d

    def test_consolidated_bs(self, owner_headers, group_id):
        r = requests.get(f"{BASE_URL}/api/entities/{group_id}/consolidation/balance-sheet?as_of=2026-12-31",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert len(d["subsidiaries"]) == 6
        for k in ("assets", "liabilities", "equity", "asset_totals", "liability_totals", "equity_totals"):
            assert k in d

    def test_consolidation_400_on_non_holding(self, owner_headers, subsidiary_id):
        for path in ["summary", "profit-loss", "balance-sheet"]:
            r = requests.get(f"{BASE_URL}/api/entities/{subsidiary_id}/consolidation/{path}",
                             headers=owner_headers, timeout=30)
            assert r.status_code == 400, f"{path} returned {r.status_code}"

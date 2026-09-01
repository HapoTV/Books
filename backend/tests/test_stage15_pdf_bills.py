"""Stage-15 tests: invoice/quote PDF filename via Content-Disposition, bill order_number+notes persistence, bill PDF."""
import os
import re
import pytest
import requests

def _read_frontend_env():
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("REACT_APP_BACKEND_URL not set")

BASE = (os.environ.get("REACT_APP_BACKEND_URL") or _read_frontend_env()).rstrip("/")
CREDS = {"email": "dumile@hapogroup.co.za", "password": "Hapo@2026"}


@pytest.fixture(scope="session")
def sess():
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/login", json=CREDS)
    assert r.status_code == 200, r.text
    return s


@pytest.fixture(scope="session")
def entity_id(sess):
    r = sess.get(f"{BASE}/api/entities")
    assert r.status_code == 200
    for e in r.json():
        if e["name"] == "Hapo Electronics":
            return e["id"]
    pytest.skip("Hapo Electronics not seeded")


@pytest.fixture(scope="session")
def contact_id(sess, entity_id):
    r = sess.get(f"{BASE}/api/entities/{entity_id}/contacts")
    assert r.status_code == 200
    for c in r.json():
        if c.get("kind") in ("supplier", "both"):
            return c["id"]
    # create one
    r = sess.post(f"{BASE}/api/entities/{entity_id}/contacts", json={"name": "TEST_Supplier15", "kind": "supplier"})
    return r.json()["id"]


@pytest.fixture(scope="session")
def customer_id(sess, entity_id):
    r = sess.get(f"{BASE}/api/entities/{entity_id}/contacts")
    for c in r.json():
        if c.get("kind") in ("customer", "both"):
            return c["id"]
    r = sess.post(f"{BASE}/api/entities/{entity_id}/contacts", json={"name": "TEST_Customer15", "kind": "customer"})
    return r.json()["id"]


@pytest.fixture(scope="session")
def account_id(sess, entity_id):
    r = sess.get(f"{BASE}/api/entities/{entity_id}/accounts")
    for a in r.json():
        if a.get("account_type") == "expense":
            return a["id"]
    pytest.skip("no expense account")


def _extract_filename(cd):
    m = re.search(r'filename="([^"]+)"', cd or "")
    return m.group(1) if m else None


# ---- Invoice PDF filename ----
def test_invoice_pdf_filename_matches_number(sess, entity_id, customer_id):
    # find a draft/any invoice, else create
    r = sess.get(f"{BASE}/api/entities/{entity_id}/invoices")
    assert r.status_code == 200
    invs = r.json()
    if not invs:
        # create one
        r = sess.get(f"{BASE}/api/entities/{entity_id}/accounts")
        rev = next((a["id"] for a in r.json() if a.get("account_type") == "revenue"), None)
        assert rev
        r = sess.post(f"{BASE}/api/entities/{entity_id}/invoices", json={
            "contact_id": customer_id, "invoice_date": "2026-01-15", "due_date": "2026-02-15",
            "lines": [{"description": "TEST", "quantity": 1, "unit_price": 100, "account_id": rev, "tax_rate_id": ""}],
        })
        assert r.status_code == 200, r.text
        invs = [r.json()]
    inv = invs[0]
    r = sess.get(f"{BASE}/api/entities/{entity_id}/invoices/{inv['id']}/pdf")
    assert r.status_code == 200
    fn = _extract_filename(r.headers.get("content-disposition"))
    assert fn == f"{inv['invoice_number']}.pdf", f"Got {fn}"
    assert r.content[:4] == b"%PDF"


# ---- Quote PDF filename ----
def test_quote_pdf_filename_matches_number(sess, entity_id, customer_id):
    r = sess.get(f"{BASE}/api/entities/{entity_id}/quotes")
    assert r.status_code == 200
    qs = r.json()
    if not qs:
        r = sess.get(f"{BASE}/api/entities/{entity_id}/accounts")
        rev = next((a["id"] for a in r.json() if a.get("account_type") == "revenue"), None)
        r = sess.post(f"{BASE}/api/entities/{entity_id}/quotes", json={
            "contact_id": customer_id, "quote_date": "2026-01-15", "expiry_date": "2026-02-15",
            "lines": [{"description": "TEST", "quantity": 1, "unit_price": 100, "account_id": rev, "tax_rate_id": ""}],
        })
        assert r.status_code == 200, r.text
        qs = [r.json()]
    q = qs[0]
    r = sess.get(f"{BASE}/api/entities/{entity_id}/quotes/{q['id']}/pdf")
    assert r.status_code == 200
    fn = _extract_filename(r.headers.get("content-disposition"))
    assert fn == f"{q['quote_number']}.pdf", f"Got {fn}"


# ---- Bill order_number+notes create/persist + PDF filename ----
def test_bill_order_number_notes_persist_and_pdf(sess, entity_id, contact_id, account_id):
    payload = {
        "contact_id": contact_id, "issue_date": "2026-01-15", "bill_date": "2026-01-15", "due_date": "2026-02-15",
        "reference": "TEST_REF_15", "order_number": "TEST_PO_15", "notes": "TEST_NOTES_line1\nline2",
        "lines": [{"description": "TEST item", "quantity": 2, "unit_price": 50, "account_id": account_id, "tax_rate_id": ""}],
    }
    r = sess.post(f"{BASE}/api/entities/{entity_id}/bills", json=payload)
    assert r.status_code == 200, r.text
    bill = r.json()
    bid = bill["id"]
    number = bill["bill_number"]

    # GET to verify persistence
    r = sess.get(f"{BASE}/api/entities/{entity_id}/bills/{bid}")
    assert r.status_code == 200
    got = r.json()
    assert got["order_number"] == "TEST_PO_15"
    assert got["notes"] == "TEST_NOTES_line1\nline2"
    assert got["reference"] == "TEST_REF_15"

    # Update fields and verify
    upd = {**payload, "order_number": "TEST_PO_15_UPD", "notes": "UPD_NOTES"}
    r = sess.put(f"{BASE}/api/entities/{entity_id}/bills/{bid}", json=upd)
    assert r.status_code == 200, r.text
    r = sess.get(f"{BASE}/api/entities/{entity_id}/bills/{bid}")
    assert r.json()["order_number"] == "TEST_PO_15_UPD"
    assert r.json()["notes"] == "UPD_NOTES"

    # PDF
    r = sess.get(f"{BASE}/api/entities/{entity_id}/bills/{bid}/pdf")
    assert r.status_code == 200
    fn = _extract_filename(r.headers.get("content-disposition"))
    assert fn == f"{number}.pdf", f"Got {fn}"
    assert r.content[:4] == b"%PDF"
    assert len(r.content) > 1000

    # cleanup
    sess.delete(f"{BASE}/api/entities/{entity_id}/bills/{bid}")


# ---- Reset-data guard ----
def test_reset_data_rejects_wrong_confirm(sess, entity_id):
    r = sess.post(f"{BASE}/api/entities/{entity_id}/reset-data",
                  json={"categories": ["audit"], "confirm_name": "WRONG NAME"})
    assert r.status_code == 400

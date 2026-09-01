"""Stage-12 backend tests: email invoice/quote/reminder and import-as-draft + manual invoice number."""
import os
import uuid
import pytest
import requests

BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or "").rstrip("/")
OWNER_EMAIL = "dumile@hapogroup.co.za"
OWNER_PW = "Hapo@2026"
TEST_TO = "delivered@resend.dev"


@pytest.fixture(scope="module")
def headers():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": OWNER_EMAIL, "password": OWNER_PW}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def entity_id(headers):
    r = requests.get(f"{BASE_URL}/api/entities", headers=headers, timeout=30)
    assert r.status_code == 200
    ents = r.json()
    ent = next((e for e in ents if e["name"] == "Hapo Cloud Solutions"), None)
    assert ent, "Hapo Cloud Solutions not found"
    return ent["id"]


@pytest.fixture(scope="module")
def contact_id(headers, entity_id):
    # find or create a TEST contact with email
    r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/contacts", headers=headers, timeout=30)
    for c in r.json():
        if c.get("name", "").startswith("TEST_Stage12"):
            return c["id"]
    payload = {"name": f"TEST_Stage12_{uuid.uuid4().hex[:6]}", "type": "customer",
               "email": TEST_TO, "phone": "", "billing_address": "", "tax_number": "",
               "default_currency": "ZAR"}
    r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts", headers=headers, json=payload, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def sales_account_id(headers, entity_id):
    r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/accounts", headers=headers, timeout=30)
    for a in r.json():
        if a["code"] == "4000":
            return a["id"]
    pytest.skip("No 4000 sales account")


def _create_invoice(headers, entity_id, contact_id, sales_id, invoice_number=None, issue_date="2024-06-15"):
    payload = {
        "contact_id": contact_id, "issue_date": issue_date, "due_date": "2024-07-15",
        "currency": "ZAR", "exchange_rate": 1.0, "reference": "TEST",
        "lines": [{"description": "Test line", "quantity": 1, "unit_price": 100.0,
                   "account_id": sales_id, "tax_rate_id": None}],
    }
    if invoice_number:
        payload["invoice_number"] = invoice_number
    r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices", headers=headers, json=payload, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


class TestManualInvoiceNumber:
    def test_create_invoice_with_custom_number_and_backdate(self, headers, entity_id, contact_id, sales_account_id):
        custom = f"TEST-{uuid.uuid4().hex[:6].upper()}"
        inv = _create_invoice(headers, entity_id, contact_id, sales_account_id,
                              invoice_number=custom, issue_date="2023-01-15")
        assert inv["invoice_number"] == custom
        assert inv["issue_date"] == "2023-01-15"
        assert inv["status"] == "draft"

        # verify persistence via list
        r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/invoices", headers=headers, timeout=30)
        nums = [i["invoice_number"] for i in r.json()]
        assert custom in nums

    def test_auto_number_when_blank(self, headers, entity_id, contact_id, sales_account_id):
        inv = _create_invoice(headers, entity_id, contact_id, sales_account_id, invoice_number="")
        assert inv["invoice_number"] and inv["invoice_number"].startswith("INV")


class TestEmailInvoice:
    def test_email_invoice_success(self, headers, entity_id, contact_id, sales_account_id):
        inv = _create_invoice(headers, entity_id, contact_id, sales_account_id)
        # send it first so it's a real sent invoice
        requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv['id']}/send", headers=headers, timeout=30)
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv['id']}/email",
                          headers=headers, json={"to": TEST_TO, "message": "Test email"}, timeout=60)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["ok"] is True
        assert data["to"] == TEST_TO
        assert data.get("email_id")

    def test_email_invoice_fallback_to_contact_email(self, headers, entity_id, contact_id, sales_account_id):
        inv = _create_invoice(headers, entity_id, contact_id, sales_account_id)
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv['id']}/email",
                          headers=headers, json={"to": None, "message": "fallback"}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["to"] == TEST_TO  # from contact


class TestReminder:
    def test_reminder_requires_sent_or_partial(self, headers, entity_id, contact_id, sales_account_id):
        inv = _create_invoice(headers, entity_id, contact_id, sales_account_id)
        # draft — should 400
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv['id']}/reminder",
                          headers=headers, json={"to": TEST_TO}, timeout=60)
        assert r.status_code == 400

        # send it → sent status
        requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv['id']}/send", headers=headers, timeout=30)
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv['id']}/reminder",
                          headers=headers, json={"to": TEST_TO, "message": "Please pay"}, timeout=60)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["ok"] is True and data["to"] == TEST_TO and data.get("email_id")


class TestEmailQuote:
    def test_email_quote_success(self, headers, entity_id, contact_id, sales_account_id):
        # create quote
        payload = {"contact_id": contact_id, "issue_date": "2024-06-15", "expiry_date": "2024-07-15",
                   "currency": "ZAR", "exchange_rate": 1.0, "reference": "TEST-Q",
                   "lines": [{"description": "Q line", "quantity": 1, "unit_price": 500.0,
                              "account_id": sales_account_id, "tax_rate_id": None}]}
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/quotes", headers=headers, json=payload, timeout=30)
        assert r.status_code == 200, r.text
        q = r.json()
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/quotes/{q['id']}/email",
                         headers=headers, json={"to": TEST_TO, "message": "Please review"}, timeout=60)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["ok"] and data["to"] == TEST_TO and data.get("email_id")


class TestImportAsDraft:
    def test_import_invoices_creates_drafts(self, headers, entity_id):
        num1 = f"IMP-{uuid.uuid4().hex[:6].upper()}"
        num2 = f"IMP-{uuid.uuid4().hex[:6].upper()}"
        rows = [
            {"invoice_number": num1, "customer": "TEST_Import_Cust1", "issue_date": "2023-05-01",
             "due_date": "2023-06-01", "description": "Imported item", "quantity": 1, "unit_price": 100.0,
             "account_code": "4000", "tax_percent": 0, "status": "draft"},
            {"invoice_number": num2, "customer": "TEST_Import_Cust2", "issue_date": "2023-05-15",
             "due_date": "2023-06-15", "description": "Imported item 2", "quantity": 2, "unit_price": 250.0,
             "account_code": "4000", "tax_percent": 0, "status": "draft"},
        ]
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/import",
                          headers=headers, json={"rows": rows}, timeout=60)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["imported"] == 2, data

        # verify status is draft
        r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/invoices", headers=headers, timeout=30)
        invs = r.json()
        for num in (num1, num2):
            i = next((x for x in invs if x["invoice_number"] == num), None)
            assert i is not None, f"{num} missing"
            assert i["status"] == "draft", f"{num} should be draft, got {i['status']}"
            assert i.get("journal_entry_id") in (None, ""), f"{num} should not be posted yet"

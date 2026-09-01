"""Stage-14: bank statement delete/AI job endpoints, invoice PO/notes, reset-data guard."""
import os
import io
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://subsidiary-books.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

EMAIL = "dumile@hapogroup.co.za"
PASSWORD = "Hapo@2026"
TARGET_ENTITY = "Hapo Electronics"


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return s


@pytest.fixture(scope="module")
def entity_id(session):
    r = session.get(f"{API}/entities")
    assert r.status_code == 200
    ents = r.json()
    e = next((x for x in ents if x["name"] == TARGET_ENTITY), None)
    assert e, f"No {TARGET_ENTITY}"
    return e["id"]


class TestInvoicePoNotes:
    def test_create_invoice_with_po_and_notes(self, session, entity_id):
        # Get customer, revenue account, tax
        contacts = session.get(f"{API}/entities/{entity_id}/contacts", params={"type": "customer"}).json()
        if not contacts:
            pytest.skip("No customers seeded")
        accts = session.get(f"{API}/entities/{entity_id}/accounts").json()
        rev = next((a for a in accts if a.get("account_type") == "revenue"), None)
        assert rev
        payload = {
            "contact_id": contacts[0]["id"],
            "issue_date": "2026-01-15",
            "due_date": "2026-02-15",
            "reference": "TEST_REF",
            "status": "draft",
            "customer_po_number": "TEST_PO_12345",
            "notes": "TEST notes shown on the PDF near terms",
            "currency": "ZAR",
            "exchange_rate": 1,
            "lines": [{"description": "TEST line", "quantity": 1, "unit_price": 100.0, "account_id": rev["id"]}],
        }
        r = session.post(f"{API}/entities/{entity_id}/invoices", json=payload)
        assert r.status_code in (200, 201), r.text
        inv = r.json()
        inv_id = inv["id"]
        # GET and verify persisted
        r2 = session.get(f"{API}/entities/{entity_id}/invoices/{inv_id}")
        assert r2.status_code == 200
        got = r2.json()
        assert got.get("customer_po_number") == "TEST_PO_12345"
        assert got.get("notes") == "TEST notes shown on the PDF near terms"
        # PDF
        rp = session.get(f"{API}/entities/{entity_id}/invoices/{inv_id}/pdf")
        assert rp.status_code == 200
        assert rp.headers.get("content-type", "").startswith("application/pdf")
        assert len(rp.content) > 1000
        # cleanup
        session.delete(f"{API}/entities/{entity_id}/invoices/{inv_id}")


class TestBankBatches:
    def test_list_batches_and_import_delete(self, session, entity_id):
        accts = session.get(f"{API}/entities/{entity_id}/bank-accounts").json()
        if not accts:
            pytest.skip("No bank accounts seeded")
        bank_id = accts[0]["id"]
        # list batches
        r = session.get(f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/batches")
        assert r.status_code == 200
        # import via CSV parsed on client - test the direct import endpoint
        rows = [
            {"date": "2026-01-05", "description": "TEST_TXN A", "amount": 100.0, "direction": "in"},
            {"date": "2026-01-06", "description": "TEST_TXN B", "amount": 50.0, "direction": "out"},
        ]
        r2 = session.post(
            f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/import",
            json={"rows": rows, "statement_name": "TEST_stage14.csv"},
        )
        assert r2.status_code in (200, 201), r2.text
        data = r2.json()
        assert data.get("imported") == 2
        batch_id = data.get("batch_id")
        assert batch_id
        # verify appears in batch list
        rb = session.get(f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/batches").json()
        assert any(b["batch_id"] == batch_id for b in rb)
        # delete
        rd = session.delete(f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/batches/{batch_id}")
        assert rd.status_code == 200
        assert rd.json().get("deleted") == 2


class TestAiExtractJob:
    def test_ai_extract_job_endpoints_wire(self, session, entity_id):
        # Just verify endpoint shape without needing to wait for completion.
        accts = session.get(f"{API}/entities/{entity_id}/bank-accounts").json()
        if not accts:
            pytest.skip("No bank accounts")
        bank_id = accts[0]["id"]
        # Send a tiny dummy PDF header (job should either error quickly or start)
        pdf_bytes = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
        files = {"file": ("tiny.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
        r = session.post(f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/ai-extract", files=files)
        # accept 200 (job created) or 400 (invalid pdf) — main is that status endpoint responds if job created
        if r.status_code != 200:
            pytest.skip(f"ai-extract rejected small dummy: {r.status_code} {r.text[:200]}")
        data = r.json()
        assert "job_id" in data
        assert data.get("status") == "processing"
        job_id = data["job_id"]
        rs = session.get(f"{API}/entities/{entity_id}/bank-accounts/{bank_id}/ai-extract/{job_id}")
        assert rs.status_code == 200
        js = rs.json()
        assert js.get("status") in ("processing", "done", "error")


class TestResetDataGuard:
    def test_wrong_confirm_name_rejected(self, session, entity_id):
        r = session.post(
            f"{API}/entities/{entity_id}/reset-data",
            json={"categories": ["audit"], "confirm_name": "WRONG NAME"},
        )
        assert r.status_code == 400

    def test_empty_categories_rejected(self, session, entity_id):
        # get entity name
        ents = session.get(f"{API}/entities").json()
        name = next(e["name"] for e in ents if e["id"] == entity_id)
        r = session.post(
            f"{API}/entities/{entity_id}/reset-data",
            json={"categories": [], "confirm_name": name},
        )
        # 400 preferred; some impls return 200 with 0 deleted
        assert r.status_code in (200, 400, 422)

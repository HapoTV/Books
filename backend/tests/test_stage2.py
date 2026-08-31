"""Backend tests for Hapo Group Accounting Stage 2:
Contacts, Invoices, Auto-posting, Payments, Void, PDF,
Trial Balance, COA CSV Import, Team & RBAC."""
import os
import uuid
import pytest
import requests

def _load_backend_url():
    for var in ("REACT_APP_BACKEND_URL", "BACKEND_URL"):
        v = os.environ.get(var)
        if v:
            return v
    # fallback: read from frontend/.env
    p = "/app/frontend/.env"
    if os.path.exists(p):
        for line in open(p):
            if line.startswith("REACT_APP_BACKEND_URL="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("REACT_APP_BACKEND_URL not set")


BASE_URL = _load_backend_url().rstrip("/")

OWNER_EMAIL = "dumile@hapogroup.co.za"
OWNER_PW = "Hapo@2026"


# ---------- fixtures ----------
@pytest.fixture(scope="session")
def owner_headers():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": OWNER_EMAIL, "password": OWNER_PW}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def viewer_headers():
    email = f"viewer_{uuid.uuid4().hex[:8]}@test.com"
    r = requests.post(f"{BASE_URL}/api/auth/register",
                      json={"email": email, "password": "Viewer@2026", "full_name": "Test Viewer"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def entity_id(owner_headers):
    r = requests.get(f"{BASE_URL}/api/entities", headers=owner_headers, timeout=30)
    assert r.status_code == 200
    return r.json()[0]["id"]  # Hapo Electronics


@pytest.fixture(scope="session")
def accounts_by_code(owner_headers, entity_id):
    r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/accounts",
                     headers=owner_headers, timeout=30)
    return {a["code"]: a for a in r.json()}


@pytest.fixture(scope="session")
def vat_rate_id(owner_headers, entity_id):
    r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/tax-rates",
                     headers=owner_headers, timeout=30)
    assert r.status_code == 200
    rates = r.json()
    # find 15%
    for rate in rates:
        if abs(rate["rate_percent"] - 15) < 0.01:
            return rate["id"]
    pytest.skip("No 15% VAT rate seeded")


# ---------- Tax rates ----------
class TestTaxRates:
    def test_tax_rates_seeded(self, owner_headers, entity_id):
        r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/tax-rates",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        rates = r.json()
        pcts = sorted([x["rate_percent"] for x in rates])
        assert 0 in pcts and 15 in pcts, f"Expected 0 & 15%, got {pcts}"


# ---------- Contacts ----------
class TestContacts:
    def test_contact_crud(self, owner_headers, entity_id):
        payload = {"name": f"TEST_Acme_{uuid.uuid4().hex[:5]}", "type": "customer",
                   "email": "acme@test.com", "phone": "0111234567"}
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        contact = r.json()
        assert contact["name"] == payload["name"]
        assert contact["type"] == "customer"
        cid = contact["id"]

        # list & filter by customer
        r2 = requests.get(f"{BASE_URL}/api/entities/{entity_id}/contacts?type=customer",
                          headers=owner_headers, timeout=30)
        assert r2.status_code == 200
        assert any(c["id"] == cid for c in r2.json())

        # filter supplier — should not include this customer
        r3 = requests.get(f"{BASE_URL}/api/entities/{entity_id}/contacts?type=supplier",
                          headers=owner_headers, timeout=30)
        assert r3.status_code == 200
        assert not any(c["id"] == cid for c in r3.json())

        # update
        upd = {**payload, "phone": "0987654321"}
        r4 = requests.put(f"{BASE_URL}/api/entities/{entity_id}/contacts/{cid}",
                          json=upd, headers=owner_headers, timeout=30)
        assert r4.status_code == 200, r4.text
        assert r4.json()["phone"] == "0987654321"

        # delete
        r5 = requests.delete(f"{BASE_URL}/api/entities/{entity_id}/contacts/{cid}",
                             headers=owner_headers, timeout=30)
        assert r5.status_code == 200

        # verify gone
        r6 = requests.get(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          headers=owner_headers, timeout=30)
        assert not any(c["id"] == cid for c in r6.json())

    def test_delete_contact_with_invoices_rejected(self, owner_headers, entity_id,
                                                    accounts_by_code, vat_rate_id):
        # create contact
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json={"name": f"TEST_HasInv_{uuid.uuid4().hex[:5]}", "type": "customer"},
                          headers=owner_headers, timeout=30)
        cid = r.json()["id"]

        # find revenue account
        rev_acc = next(a for a in accounts_by_code.values() if a["account_type"] == "revenue")

        inv_payload = {
            "contact_id": cid, "issue_date": "2026-01-15", "due_date": "2026-02-15",
            "status": "draft",
            "lines": [{"description": "TEST", "quantity": 1, "unit_price": 100,
                       "account_id": rev_acc["id"], "tax_rate_id": vat_rate_id}]
        }
        ri = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices",
                           json=inv_payload, headers=owner_headers, timeout=30)
        assert ri.status_code == 200, ri.text
        inv_id = ri.json()["id"]

        # try delete contact → 400
        rd = requests.delete(f"{BASE_URL}/api/entities/{entity_id}/contacts/{cid}",
                             headers=owner_headers, timeout=30)
        assert rd.status_code == 400
        # cleanup: void invoice, but draft can't be voided per code; leave as is (TEST prefixed)


# ---------- Invoices ----------
class TestInvoices:
    def test_create_draft_no_journal(self, owner_headers, entity_id, accounts_by_code, vat_rate_id):
        # Contact
        c = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json={"name": f"TEST_DraftCust_{uuid.uuid4().hex[:5]}", "type": "customer"},
                          headers=owner_headers, timeout=30).json()
        rev = next(a for a in accounts_by_code.values() if a["account_type"] == "revenue")
        payload = {
            "contact_id": c["id"], "issue_date": "2026-01-15", "due_date": "2026-02-15",
            "status": "draft",
            "lines": [{"description": "TEST line", "quantity": 10, "unit_price": 1000,
                       "account_id": rev["id"], "tax_rate_id": vat_rate_id}]
        }
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        inv = r.json()
        assert inv["subtotal"] == 10000
        assert inv["tax_total"] == 1500
        assert inv["total"] == 11500
        assert inv["status"] == "draft"
        assert inv["journal_entry_id"] is None

    def test_create_and_send_autoposts_journal(self, owner_headers, entity_id,
                                                accounts_by_code, vat_rate_id):
        c = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json={"name": f"TEST_SendCust_{uuid.uuid4().hex[:5]}", "type": "customer"},
                          headers=owner_headers, timeout=30).json()
        rev = next(a for a in accounts_by_code.values() if a["account_type"] == "revenue")
        payload = {
            "contact_id": c["id"], "issue_date": "2026-01-15", "due_date": "2026-02-15",
            "status": "sent",
            "lines": [{"description": "TEST line", "quantity": 10, "unit_price": 1000,
                       "account_id": rev["id"], "tax_rate_id": vat_rate_id}]
        }
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        inv = r.json()
        assert inv["status"] == "sent"
        assert inv["journal_entry_id"] is not None
        assert inv["total"] == 11500

        # Fetch the journal entry
        je_id = inv["journal_entry_id"]
        rj = requests.get(f"{BASE_URL}/api/entities/{entity_id}/journal-entries/{je_id}",
                          headers=owner_headers, timeout=30)
        assert rj.status_code == 200
        je = rj.json()
        assert je["source_type"] == "invoice"
        assert je["total_debit"] == je["total_credit"] == 11500

        # Verify lines: Dr AR 11500; Cr revenue 10000; Cr VAT 1500
        ar_line = next(l for l in je["lines"] if l["account_code"] == "1100")
        vat_line = next(l for l in je["lines"] if l["account_code"] == "2100")
        rev_line = next(l for l in je["lines"] if l["account_code"] == rev["code"])
        assert ar_line["debit"] == 11500
        assert rev_line["credit"] == 10000
        assert vat_line["credit"] == 1500

        return inv  # not used

    def test_send_action_on_draft(self, owner_headers, entity_id, accounts_by_code, vat_rate_id):
        c = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json={"name": f"TEST_SendAction_{uuid.uuid4().hex[:5]}", "type": "customer"},
                          headers=owner_headers, timeout=30).json()
        rev = next(a for a in accounts_by_code.values() if a["account_type"] == "revenue")
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices",
                          json={"contact_id": c["id"], "issue_date": "2026-01-15", "due_date": "2026-02-15",
                                "status": "draft",
                                "lines": [{"description": "TEST", "quantity": 2, "unit_price": 500,
                                           "account_id": rev["id"], "tax_rate_id": vat_rate_id}]},
                          headers=owner_headers, timeout=30)
        inv_id = r.json()["id"]

        rs = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}/send",
                           headers=owner_headers, timeout=30)
        assert rs.status_code == 200

        # second send should fail
        rs2 = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}/send",
                            headers=owner_headers, timeout=30)
        assert rs2.status_code == 400

        # cannot edit sent
        upd = {"contact_id": c["id"], "issue_date": "2026-01-15", "due_date": "2026-02-15",
               "status": "sent",
               "lines": [{"description": "TEST", "quantity": 2, "unit_price": 500,
                          "account_id": rev["id"], "tax_rate_id": vat_rate_id}]}
        re = requests.put(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}",
                          json=upd, headers=owner_headers, timeout=30)
        assert re.status_code == 400

    def test_pdf_download(self, owner_headers, entity_id, accounts_by_code, vat_rate_id):
        # create sent invoice
        c = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json={"name": f"TEST_PdfCust_{uuid.uuid4().hex[:5]}", "type": "customer"},
                          headers=owner_headers, timeout=30).json()
        rev = next(a for a in accounts_by_code.values() if a["account_type"] == "revenue")
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices",
                          json={"contact_id": c["id"], "issue_date": "2026-01-15", "due_date": "2026-02-15",
                                "status": "sent",
                                "lines": [{"description": "TEST pdf", "quantity": 1, "unit_price": 100,
                                           "account_id": rev["id"], "tax_rate_id": vat_rate_id}]},
                          headers=owner_headers, timeout=30).json()
        rp = requests.get(f"{BASE_URL}/api/entities/{entity_id}/invoices/{r['id']}/pdf",
                          headers=owner_headers, timeout=60)
        assert rp.status_code == 200
        assert rp.content[:4] == b"%PDF"

    def test_payment_and_overpayment(self, owner_headers, entity_id, accounts_by_code, vat_rate_id):
        c = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json={"name": f"TEST_PayCust_{uuid.uuid4().hex[:5]}", "type": "customer"},
                          headers=owner_headers, timeout=30).json()
        rev = next(a for a in accounts_by_code.values() if a["account_type"] == "revenue")
        bank = accounts_by_code["1000"]  # Bank
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices",
                          json={"contact_id": c["id"], "issue_date": "2026-01-15", "due_date": "2026-02-15",
                                "status": "sent",
                                "lines": [{"description": "TEST pay", "quantity": 1, "unit_price": 1000,
                                           "account_id": rev["id"], "tax_rate_id": vat_rate_id}]},
                          headers=owner_headers, timeout=30).json()
        assert r["total"] == 1150
        inv_id = r["id"]

        # part payment
        rp1 = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}/payment",
                            json={"date": "2026-01-16", "amount": 500,
                                  "bank_account_id": bank["id"], "method": "eft"},
                            headers=owner_headers, timeout=30)
        assert rp1.status_code == 200, rp1.text
        assert rp1.json()["status"] == "partial"
        assert rp1.json()["amount_paid"] == 500

        # overpayment rejected
        rp2 = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}/payment",
                            json={"date": "2026-01-16", "amount": 5000,
                                  "bank_account_id": bank["id"], "method": "eft"},
                            headers=owner_headers, timeout=30)
        assert rp2.status_code == 400

        # remainder → paid
        rp3 = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}/payment",
                            json={"date": "2026-01-16", "amount": 650,
                                  "bank_account_id": bank["id"], "method": "eft"},
                            headers=owner_headers, timeout=30)
        assert rp3.status_code == 200
        assert rp3.json()["status"] == "paid"

        # payment journal entries exist (Dr Bank, Cr AR)
        rjes = requests.get(f"{BASE_URL}/api/entities/{entity_id}/journal-entries",
                            headers=owner_headers, timeout=30).json()
        pmt_jes = [j for j in rjes if j.get("source_type") == "payment" and j.get("source_id") == inv_id]
        assert len(pmt_jes) == 2
        for je in pmt_jes:
            assert je["total_debit"] == je["total_credit"]

    def test_void_invoice(self, owner_headers, entity_id, accounts_by_code, vat_rate_id):
        c = requests.post(f"{BASE_URL}/api/entities/{entity_id}/contacts",
                          json={"name": f"TEST_VoidCust_{uuid.uuid4().hex[:5]}", "type": "customer"},
                          headers=owner_headers, timeout=30).json()
        rev = next(a for a in accounts_by_code.values() if a["account_type"] == "revenue")
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices",
                          json={"contact_id": c["id"], "issue_date": "2026-01-15", "due_date": "2026-02-15",
                                "status": "sent",
                                "lines": [{"description": "TEST void", "quantity": 1, "unit_price": 200,
                                           "account_id": rev["id"], "tax_rate_id": vat_rate_id}]},
                          headers=owner_headers, timeout=30).json()
        inv_id, je_id = r["id"], r["journal_entry_id"]
        rv = requests.post(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}/void",
                           headers=owner_headers, timeout=30)
        assert rv.status_code == 200

        # verify invoice status = void
        rg = requests.get(f"{BASE_URL}/api/entities/{entity_id}/invoices/{inv_id}",
                          headers=owner_headers, timeout=30)
        assert rg.json()["status"] == "void"

        # verify JE status = void
        rje = requests.get(f"{BASE_URL}/api/entities/{entity_id}/journal-entries/{je_id}",
                           headers=owner_headers, timeout=30)
        assert rje.json()["status"] == "void"


# ---------- Trial Balance ----------
class TestTrialBalance:
    def test_trial_balance_balanced(self, owner_headers, entity_id):
        r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/reports/trial-balance?as_of=2026-12-31",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert "rows" in data
        assert data["total_debit"] == data["total_credit"]
        assert data["balanced"] is True

    def test_export_pdf(self, owner_headers, entity_id):
        r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/reports/trial-balance/export?format=pdf&as_of=2026-12-31",
                         headers=owner_headers, timeout=60)
        assert r.status_code == 200
        assert r.content[:4] == b"%PDF"

    def test_export_excel(self, owner_headers, entity_id):
        r = requests.get(f"{BASE_URL}/api/entities/{entity_id}/reports/trial-balance/export?format=excel&as_of=2026-12-31",
                         headers=owner_headers, timeout=60)
        assert r.status_code == 200
        assert r.content[:2] == b"PK"


# ---------- COA Import ----------
class TestCoaImport:
    def test_import_and_skip_invalid(self, owner_headers, entity_id):
        code_ok = f"9{uuid.uuid4().hex[:3]}"
        payload = {"rows": [
            {"code": code_ok, "name": "TEST_Imported", "account_type": "expense", "account_subtype": "operating"},
            {"code": f"9{uuid.uuid4().hex[:3]}", "name": "TEST_Bad", "account_type": "not-a-type", "account_subtype": ""},
        ]}
        r = requests.post(f"{BASE_URL}/api/entities/{entity_id}/accounts/import",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        res = r.json()
        assert res["created"] == 1
        assert len(res["errors"]) == 1

        # cleanup: find the imported account and delete
        accs = requests.get(f"{BASE_URL}/api/entities/{entity_id}/accounts",
                            headers=owner_headers, timeout=30).json()
        target = next((a for a in accs if a["code"] == code_ok), None)
        if target:
            requests.delete(f"{BASE_URL}/api/entities/{entity_id}/accounts/{target['id']}",
                            headers=owner_headers, timeout=30)


# ---------- Team & RBAC ----------
class TestTeam:
    def test_team_users_as_owner(self, owner_headers):
        r = requests.get(f"{BASE_URL}/api/team/users", headers=owner_headers, timeout=30)
        assert r.status_code == 200
        users = r.json()
        assert any(u["email"] == OWNER_EMAIL for u in users)

    def test_team_users_403_for_viewer(self, viewer_headers):
        r = requests.get(f"{BASE_URL}/api/team/users", headers=viewer_headers, timeout=30)
        assert r.status_code == 403

    def test_invite_and_role_change(self, owner_headers, entity_id):
        email = f"invitee_{uuid.uuid4().hex[:6]}@test.com"
        r = requests.post(f"{BASE_URL}/api/team/invite",
                          json={"email": email, "full_name": "TEST Invitee",
                                "password": "Invitee@2026",
                                "roles": [{"entity_id": entity_id, "role": "bookkeeper"}]},
                          headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        uid = r.json()["id"]

        # user shows up in team
        r2 = requests.get(f"{BASE_URL}/api/team/users", headers=owner_headers, timeout=30)
        assert any(u["id"] == uid and u["roles"].get(entity_id) == "bookkeeper" for u in r2.json())

        # change role
        r3 = requests.put(f"{BASE_URL}/api/team/roles",
                          json={"user_id": uid, "entity_id": entity_id, "role": "accountant"},
                          headers=owner_headers, timeout=30)
        assert r3.status_code == 200

        r4 = requests.get(f"{BASE_URL}/api/team/users", headers=owner_headers, timeout=30)
        assert next(u for u in r4.json() if u["id"] == uid)["roles"][entity_id] == "accountant"

        # remove role
        r5 = requests.delete(f"{BASE_URL}/api/team/roles?user_id={uid}&entity_id={entity_id}",
                             headers=owner_headers, timeout=30)
        assert r5.status_code == 200

    def test_viewer_cannot_change_role(self, viewer_headers, entity_id, owner_headers):
        # find some user id
        users = requests.get(f"{BASE_URL}/api/team/users", headers=owner_headers, timeout=30).json()
        uid = users[0]["id"]
        r = requests.put(f"{BASE_URL}/api/team/roles",
                         json={"user_id": uid, "entity_id": entity_id, "role": "accountant"},
                         headers=viewer_headers, timeout=30)
        assert r.status_code == 403

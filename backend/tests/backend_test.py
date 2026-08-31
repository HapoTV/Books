"""Backend tests for Hapo Group Accounting Stage 1."""
import os
import time
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or os.environ["BACKEND_URL"]
BASE_URL = BASE_URL.rstrip("/")

OWNER_EMAIL = "dumile@hapogroup.co.za"
OWNER_PW = "Hapo@2026"


# ---------- fixtures ----------
@pytest.fixture(scope="session")
def owner_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": OWNER_EMAIL, "password": OWNER_PW}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def owner_headers(owner_token):
    return {"Authorization": f"Bearer {owner_token}"}


@pytest.fixture(scope="session")
def viewer_token():
    email = f"viewer_{uuid.uuid4().hex[:8]}@test.com"
    r = requests.post(f"{BASE_URL}/api/auth/register",
                      json={"email": email, "password": "Viewer@2026", "full_name": "Test Viewer"}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def entities(owner_headers):
    r = requests.get(f"{BASE_URL}/api/entities", headers=owner_headers, timeout=30)
    assert r.status_code == 200
    return r.json()


# ---------- Auth ----------
class TestAuth:
    def test_login_ok(self, owner_token):
        assert owner_token and isinstance(owner_token, str)

    def test_login_bad(self):
        r = requests.post(f"{BASE_URL}/api/auth/login",
                          json={"email": OWNER_EMAIL, "password": "wrong"}, timeout=30)
        assert r.status_code == 401

    def test_me(self, owner_headers):
        r = requests.get(f"{BASE_URL}/api/auth/me", headers=owner_headers, timeout=30)
        assert r.status_code == 200
        assert r.json()["email"] == OWNER_EMAIL

    def test_register_viewer(self, viewer_token):
        assert viewer_token


# ---------- Entities ----------
class TestEntities:
    def test_seven_entities(self, entities):
        assert len(entities) == 7, f"Expected 7 entities, got {len(entities)}"
        for e in entities:
            assert e["base_currency"] == "ZAR"
            assert e["role"] == "owner"
        names = {e["name"] for e in entities}
        assert "Hapo Group" in names

    def test_viewer_sees_entities(self, viewer_token):
        r = requests.get(f"{BASE_URL}/api/entities",
                         headers={"Authorization": f"Bearer {viewer_token}"}, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 7
        assert all(e["role"] == "viewer" for e in data)


# ---------- COA ----------
class TestCOA:
    def test_34_accounts(self, entities, owner_headers):
        eid = entities[0]["id"]
        r = requests.get(f"{BASE_URL}/api/entities/{eid}/accounts", headers=owner_headers, timeout=30)
        assert r.status_code == 200
        accounts = r.json()
        assert len(accounts) == 34, f"Expected 34 accounts, got {len(accounts)}"

    def test_create_edit_delete_and_dup(self, entities, owner_headers):
        eid = entities[0]["id"]
        code = f"9{uuid.uuid4().hex[:3]}"
        payload = {"code": code, "name": "TEST_Account", "account_type": "asset"}
        r = requests.post(f"{BASE_URL}/api/entities/{eid}/accounts",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        acc = r.json()
        assert acc["code"] == code

        # dup rejected
        r2 = requests.post(f"{BASE_URL}/api/entities/{eid}/accounts",
                           json=payload, headers=owner_headers, timeout=30)
        assert r2.status_code == 400

        # update
        upd = {**payload, "name": "TEST_Account_Renamed"}
        r3 = requests.put(f"{BASE_URL}/api/entities/{eid}/accounts/{acc['id']}",
                          json=upd, headers=owner_headers, timeout=30)
        assert r3.status_code == 200
        assert r3.json()["name"] == "TEST_Account_Renamed"

        # delete
        r4 = requests.delete(f"{BASE_URL}/api/entities/{eid}/accounts/{acc['id']}",
                             headers=owner_headers, timeout=30)
        assert r4.status_code == 200

    def test_viewer_cannot_create_account(self, entities, viewer_token):
        eid = entities[0]["id"]
        r = requests.post(f"{BASE_URL}/api/entities/{eid}/accounts",
                          json={"code": "TEST999", "name": "TEST_X", "account_type": "asset"},
                          headers={"Authorization": f"Bearer {viewer_token}"}, timeout=30)
        assert r.status_code == 403


# ---------- Journal Entries ----------
class TestJournals:
    def test_unbalanced_rejected(self, entities, owner_headers):
        eid = entities[0]["id"]
        accs = requests.get(f"{BASE_URL}/api/entities/{eid}/accounts",
                            headers=owner_headers, timeout=30).json()
        payload = {
            "date": "2026-01-15", "narration": "TEST unbalanced",
            "status": "posted",
            "lines": [
                {"account_id": accs[0]["id"], "debit": 100, "credit": 0},
                {"account_id": accs[1]["id"], "debit": 0, "credit": 50},
            ],
        }
        r = requests.post(f"{BASE_URL}/api/entities/{eid}/journal-entries",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 400

    def test_balanced_ok_and_list(self, entities, owner_headers):
        eid = entities[0]["id"]
        accs = requests.get(f"{BASE_URL}/api/entities/{eid}/accounts",
                            headers=owner_headers, timeout=30).json()
        payload = {
            "date": "2026-01-15", "narration": "TEST balanced",
            "status": "posted",
            "lines": [
                {"account_id": accs[0]["id"], "debit": 500, "credit": 0},
                {"account_id": accs[1]["id"], "debit": 0, "credit": 500},
            ],
        }
        r = requests.post(f"{BASE_URL}/api/entities/{eid}/journal-entries",
                          json=payload, headers=owner_headers, timeout=30)
        assert r.status_code == 200, r.text
        entry = r.json()
        assert entry["total_debit"] == 500
        assert entry["reference"].startswith("JE-")

        # list
        r2 = requests.get(f"{BASE_URL}/api/entities/{eid}/journal-entries",
                          headers=owner_headers, timeout=30)
        assert r2.status_code == 200
        refs = [e["reference"] for e in r2.json()]
        assert entry["reference"] in refs


# ---------- Summary & Exports ----------
class TestSummaryExports:
    def test_summary(self, entities, owner_headers):
        eid = entities[0]["id"]
        r = requests.get(f"{BASE_URL}/api/entities/{eid}/summary",
                         headers=owner_headers, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "accounts_count" in d and "net_income" in d

    def test_export_accounts_pdf(self, entities, owner_headers):
        eid = entities[0]["id"]
        r = requests.get(f"{BASE_URL}/api/entities/{eid}/export/accounts?format=pdf",
                         headers=owner_headers, timeout=60)
        assert r.status_code == 200
        assert r.content[:4] == b"%PDF"

    def test_export_accounts_excel(self, entities, owner_headers):
        eid = entities[0]["id"]
        r = requests.get(f"{BASE_URL}/api/entities/{eid}/export/accounts?format=excel",
                         headers=owner_headers, timeout=60)
        assert r.status_code == 200
        assert r.content[:2] == b"PK"

    def test_export_journal_pdf(self, entities, owner_headers):
        eid = entities[0]["id"]
        r = requests.get(f"{BASE_URL}/api/entities/{eid}/export/journal-entries?format=pdf",
                         headers=owner_headers, timeout=60)
        assert r.status_code == 200
        assert r.content[:4] == b"%PDF"

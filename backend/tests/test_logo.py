"""Backend tests for company logo / branding feature (Stage: Logos)."""
import io
import os
import struct
import zlib

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://subsidiary-books.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

OWNER_EMAIL = "dumile@hapogroup.co.za"
OWNER_PASSWORD = "Hapo@2026"


def _tiny_png():
    # 1x1 red PNG
    sig = b"\x89PNG\r\n\x1a\n"
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = b"\x00\xff\x00\x00"  # filter byte + RGB
    idat = zlib.compress(raw)
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


# ---------- Fixtures ----------
@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def owner_token(s):
    r = s.post(f"{API}/auth/login", json={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def owner_headers(owner_token):
    return {"Authorization": f"Bearer {owner_token}"}


@pytest.fixture(scope="module")
def entities(owner_headers):
    r = requests.get(f"{API}/entities", headers=owner_headers)
    assert r.status_code == 200
    return r.json()


@pytest.fixture(scope="module")
def holding(entities):
    hs = [e for e in entities if e.get("entity_type") == "holding"]
    assert hs, "No holding entity"
    return hs[0]


@pytest.fixture(scope="module")
def subsidiary(entities):
    subs = [e for e in entities if e.get("entity_type") != "holding"]
    assert subs
    return subs[0]


# ---------- Public branding ----------
class TestPublicBranding:
    def test_branding_no_auth(self):
        r = requests.get(f"{API}/branding")
        assert r.status_code == 200
        data = r.json()
        assert "name" in data and "has_logo" in data and "logo_version" in data
        assert isinstance(data["has_logo"], bool)

    def test_branding_logo_public(self):
        r = requests.get(f"{API}/branding/logo")
        # Currently a logo is set per problem statement
        assert r.status_code == 200
        assert r.headers.get("Content-Type", "").startswith("image/")
        assert len(r.content) > 0


# ---------- Auth on entity logo ----------
class TestEntityLogoAuth:
    def test_get_logo_without_auth(self, holding):
        r = requests.get(f"{API}/entities/{holding['id']}/logo")
        assert r.status_code in (401, 403)

    def test_get_logo_with_query_auth(self, holding, owner_token):
        r = requests.get(f"{API}/entities/{holding['id']}/logo", params={"auth": owner_token})
        assert r.status_code == 200
        assert r.headers.get("Content-Type", "").startswith("image/")

    def test_get_logo_invalid_query_auth(self, holding):
        r = requests.get(f"{API}/entities/{holding['id']}/logo", params={"auth": "not-a-jwt"})
        assert r.status_code == 401


# ---------- Upload / Replace / Delete as owner ----------
class TestOwnerLogoCRUD:
    def test_upload_replace_delete(self, subsidiary, owner_headers, owner_token):
        eid = subsidiary["id"]

        # Upload PNG
        files = {"file": ("TEST_logo.png", _tiny_png(), "image/png")}
        r = requests.post(f"{API}/entities/{eid}/logo", headers=owner_headers, files=files)
        assert r.status_code == 200, r.text
        assert r.json()["has_logo"] is True

        # Verify entity list flips has_logo
        r = requests.get(f"{API}/entities", headers=owner_headers)
        assert r.status_code == 200
        me = next(e for e in r.json() if e["id"] == eid)
        assert me["has_logo"] is True
        assert me["logo_version"]

        # Fetch via query-param auth
        r = requests.get(f"{API}/entities/{eid}/logo", params={"auth": owner_token})
        assert r.status_code == 200
        assert r.headers.get("Content-Type", "").startswith("image/")
        assert len(r.content) > 0

        # Replace with a new PNG
        files = {"file": ("TEST_logo2.png", _tiny_png(), "image/png")}
        r = requests.post(f"{API}/entities/{eid}/logo", headers=owner_headers, files=files)
        assert r.status_code == 200

        # Delete
        r = requests.delete(f"{API}/entities/{eid}/logo", headers=owner_headers)
        assert r.status_code == 200
        assert r.json()["has_logo"] is False

        # has_logo flips false
        r = requests.get(f"{API}/entities", headers=owner_headers)
        me = next(e for e in r.json() if e["id"] == eid)
        assert me["has_logo"] is False

        # GET now 404
        r = requests.get(f"{API}/entities/{eid}/logo", params={"auth": owner_token})
        assert r.status_code == 404

    def test_reject_non_image(self, subsidiary, owner_headers):
        files = {"file": ("TEST_bad.txt", b"not an image", "text/plain")}
        r = requests.post(f"{API}/entities/{subsidiary['id']}/logo", headers=owner_headers, files=files)
        assert r.status_code == 400

    def test_reject_too_large(self, subsidiary, owner_headers):
        big = b"\x00" * (2 * 1024 * 1024 + 10)
        files = {"file": ("TEST_big.png", big, "image/png")}
        r = requests.post(f"{API}/entities/{subsidiary['id']}/logo", headers=owner_headers, files=files)
        assert r.status_code == 400


# ---------- RBAC: bookkeeper/viewer cannot upload ----------
class TestLogoRBAC:
    @pytest.fixture(scope="class")
    def viewer(self, owner_headers, subsidiary):
        # register a fresh user (viewer role by default on all entities)
        email = f"TEST_viewer_{os.urandom(3).hex()}@example.com"
        pw = "Viewer@2026"
        r = requests.post(f"{API}/auth/register", json={"email": email, "password": pw, "full_name": "Test Viewer"})
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        return {"email": email, "token": token, "headers": {"Authorization": f"Bearer {token}"}}

    def test_viewer_cannot_upload(self, viewer, subsidiary):
        files = {"file": ("TEST_v.png", _tiny_png(), "image/png")}
        r = requests.post(f"{API}/entities/{subsidiary['id']}/logo", headers=viewer["headers"], files=files)
        assert r.status_code == 403

    def test_viewer_cannot_delete(self, viewer, subsidiary):
        r = requests.delete(f"{API}/entities/{subsidiary['id']}/logo", headers=viewer["headers"])
        assert r.status_code == 403

    def test_bookkeeper_cannot_upload(self, owner_headers, subsidiary, viewer):
        # promote our test user to bookkeeper on the subsidiary
        # need user id
        r = requests.get(f"{API}/team/users", headers=owner_headers)
        assert r.status_code == 200
        uid = next(u["id"] for u in r.json() if u["email"].lower() == viewer["email"].lower())
        r = requests.put(
            f"{API}/team/roles",
            headers=owner_headers,
            json={"user_id": uid, "entity_id": subsidiary["id"], "role": "bookkeeper"},
        )
        assert r.status_code == 200
        files = {"file": ("TEST_bk.png", _tiny_png(), "image/png")}
        r = requests.post(f"{API}/entities/{subsidiary['id']}/logo", headers=viewer["headers"], files=files)
        assert r.status_code == 403


# ---------- Group access to subsidiary logo ----------
class TestGroupReadAccess:
    def test_group_role_reads_subsidiary_logo(self, owner_headers, owner_token, subsidiary, holding):
        # Ensure subsidiary has a logo
        files = {"file": ("TEST_sub.png", _tiny_png(), "image/png")}
        r = requests.post(f"{API}/entities/{subsidiary['id']}/logo", headers=owner_headers, files=files)
        assert r.status_code == 200

        # Register a user, then remove their subsidiary role but keep holding role
        email = f"TEST_group_{os.urandom(3).hex()}@example.com"
        pw = "Grp@2026"
        r = requests.post(f"{API}/auth/register", json={"email": email, "password": pw, "full_name": "Group User"})
        assert r.status_code == 200
        gtoken = r.json()["access_token"]

        # Get user id, promote to admin on holding, remove role on subsidiary
        r = requests.get(f"{API}/team/users", headers=owner_headers)
        uid = next(u["id"] for u in r.json() if u["email"].lower() == email.lower())
        requests.put(f"{API}/team/roles", headers=owner_headers,
                     json={"user_id": uid, "entity_id": holding["id"], "role": "admin"})
        # Remove subsidiary role
        requests.delete(f"{API}/team/roles", headers=owner_headers,
                        params={"user_id": uid, "entity_id": subsidiary["id"]})

        # Now access subsidiary logo with group user's token
        r = requests.get(f"{API}/entities/{subsidiary['id']}/logo", params={"auth": gtoken})
        assert r.status_code == 200
        assert r.headers.get("Content-Type", "").startswith("image/")

        # Cleanup: remove the subsidiary logo we set for this test
        requests.delete(f"{API}/entities/{subsidiary['id']}/logo", headers=owner_headers)

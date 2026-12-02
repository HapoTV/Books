import asyncio
from types import SimpleNamespace

import pytest
from bson import ObjectId
from fastapi import HTTPException

import server


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    async def to_list(self, _length=None):
        return self.documents


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = documents or []

    def find(self, query=None, _projection=None):
        query = query or {}
        return FakeCursor([
            document for document in self.documents
            if all(str(document.get(key)) == str(value) for key, value in query.items())
        ])

    async def find_one(self, query, _projection=None):
        return next(iter(self.find(query).documents), None)

    async def count_documents(self, query):
        return len(self.find(query).documents)

    async def update_one(self, query, changes, upsert=False):
        document = await self.find_one(query)
        if document:
            document.update(changes.get("$set", {}))
            return SimpleNamespace(matched_count=1)
        if upsert:
            document = dict(query)
            document.update(changes.get("$set", {}))
            self.documents.append(document)
        return SimpleNamespace(matched_count=0)

    async def insert_one(self, document):
        self.documents.append(document)
        return SimpleNamespace(inserted_id=document.get("id"))


def test_super_admin_bypasses_entity_membership(monkeypatch):
    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(user_entity_roles=FakeCollection()),
    )

    role = asyncio.run(server.require_entity_access(
        {"id": "global-admin", "is_super_admin": True},
        "entity-without-membership",
    ))

    assert role == "owner"


def test_super_admin_sees_all_entities_as_owner(monkeypatch):
    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(
            entities=FakeCollection([
                {"id": "entity-1", "name": "Company One"},
                {"id": "entity-2", "name": "Company Two"},
            ]),
            user_entity_roles=FakeCollection(),
        ),
    )

    entities = asyncio.run(server.list_entities(
        user={"id": "global-admin", "is_super_admin": True}
    ))

    assert {entity["id"] for entity in entities} == {"entity-1", "entity-2"}
    assert all(entity["role"] == "owner" for entity in entities)


def test_super_admin_grant_is_restricted_and_audited(monkeypatch):
    primary_id = ObjectId()
    target_id = ObjectId()
    users = FakeCollection([
        {"_id": primary_id, "email": "primary@example.com", "is_super_admin": True},
        {"_id": target_id, "email": "phelokazi@hapogroup.co.za"},
    ])
    audit_log = FakeCollection()
    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(users=users, audit_log=audit_log),
    )
    monkeypatch.setenv("ADMIN_EMAIL", " primary@example.com ")

    result = asyncio.run(server.set_super_admin(
        server.SuperAdminInput(user_id=str(target_id), is_super_admin=True),
        user={"id": str(primary_id), "full_name": "Primary", "is_super_admin": True},
    ))

    assert result == {"ok": True, "is_super_admin": True}
    assert users.documents[1]["is_super_admin"] is True
    assert audit_log.documents[0]["action"] == "grant_super_admin"
    assert audit_log.documents[0]["record_id"] == str(target_id)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.set_super_admin(
            server.SuperAdminInput(user_id=str(target_id), is_super_admin=False),
            user={"id": str(target_id), "is_super_admin": False},
        ))
    assert exc.value.status_code == 403


def test_primary_admin_cannot_be_demoted(monkeypatch):
    primary_id = ObjectId()
    users = FakeCollection([
        {"_id": primary_id, "email": "primary@example.com", "is_super_admin": True},
    ])
    monkeypatch.setattr(server, "db", SimpleNamespace(users=users))
    monkeypatch.setenv("ADMIN_EMAIL", "primary@example.com")

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.set_super_admin(
            server.SuperAdminInput(user_id=str(primary_id), is_super_admin=False),
            user={"id": "another-admin", "is_super_admin": True},
        ))

    assert exc.value.status_code == 400
    assert users.documents[0]["is_super_admin"] is True


def test_bootstrap_does_not_reset_existing_admin_password(monkeypatch):
    admin_id = ObjectId()
    existing = {
        "_id": admin_id,
        "email": "primary@example.com",
        "password_hash": "user-managed-password-hash",
    }

    class Users:
        async def find_one(self, query):
            assert query == {"email": "primary@example.com"}
            return existing

        async def insert_one(self, _document):
            raise AssertionError("Existing admin must not be re-created")

    monkeypatch.setattr(server, "db", SimpleNamespace(users=Users()))
    monkeypatch.setenv("ADMIN_EMAIL", " primary@example.com ")
    monkeypatch.setenv("ADMIN_PASSWORD", "old-bootstrap-password")

    result = asyncio.run(server._ensure_bootstrap_admin())

    assert result == str(admin_id)
    assert existing["password_hash"] == "user-managed-password-hash"


def test_bootstrap_creates_admin_when_missing(monkeypatch):
    admin_id = ObjectId()
    inserted = {}

    class Users:
        async def find_one(self, _query):
            return None

        async def insert_one(self, document):
            inserted.update(document)
            return SimpleNamespace(inserted_id=admin_id)

    monkeypatch.setattr(server, "db", SimpleNamespace(users=Users()))
    monkeypatch.setattr(server, "hash_password", lambda password: f"hashed:{password}")
    monkeypatch.setenv("ADMIN_EMAIL", "  PRIMARY@example.com  ")
    monkeypatch.setenv("ADMIN_PASSWORD", "initial-bootstrap-password")
    monkeypatch.setenv("ADMIN_NAME", "Primary Admin")

    result = asyncio.run(server._ensure_bootstrap_admin())

    assert result == str(admin_id)
    assert inserted["email"] == "primary@example.com"
    assert inserted["full_name"] == "Primary Admin"
    assert inserted["password_hash"] == "hashed:initial-bootstrap-password"


def test_bootstrap_rejects_template_password_when_admin_is_missing(monkeypatch):
    class Users:
        async def find_one(self, _query):
            return None

        async def insert_one(self, _document):
            raise AssertionError("A placeholder bootstrap password must not be used")

    monkeypatch.setattr(server, "db", SimpleNamespace(users=Users()))
    monkeypatch.setenv("ADMIN_EMAIL", "admin@hapogroup.co.za")
    monkeypatch.setenv("ADMIN_PASSWORD", "replace-with-a-unique-bootstrap-password")

    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        asyncio.run(server._ensure_bootstrap_admin())


def test_company_owner_cannot_manage_user_access():
    with pytest.raises(HTTPException) as exc:
        server._assert_super_admin({"id": "company-owner", "is_super_admin": False})

    assert exc.value.status_code == 403


def test_super_admin_can_save_entity_role_changes(monkeypatch):
    roles = FakeCollection()
    monkeypatch.setattr(
        server,
        "db",
        SimpleNamespace(
            user_entity_roles=roles,
            entities=FakeCollection([{"id": "entity-1"}]),
        ),
    )

    result = asyncio.run(server.set_role(
        server.RoleInput(user_id="member-1", entity_id="entity-1", role="admin"),
        user={"id": "global-admin", "is_super_admin": True},
    ))

    assert result == {"ok": True}
    assert roles.documents == [{
        "user_id": "member-1",
        "entity_id": "entity-1",
        "role": "admin",
    }]

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError
from bson import ObjectId

import email_util
import server


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = documents or []

    async def find_one(self, query):
        return next((
            document for document in self.documents
            if all(document.get(key) == value for key, value in query.items())
        ), None)

    async def insert_one(self, document):
        document["_id"] = ObjectId()
        self.documents.append(document)
        return SimpleNamespace(inserted_id=document["_id"])

    async def update_one(self, query, changes, upsert=False):
        document = await self.find_one(query)
        if not document and upsert:
            document = dict(query)
            self.documents.append(document)
        if document:
            document.update(changes.get("$set", {}))
            for key, amount in changes.get("$inc", {}).items():
                document[key] = document.get(key, 0) + amount
            for key in changes.get("$unset", {}):
                document.pop(key, None)
            return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)

    async def count_documents(self, query):
        return sum(
            1 for document in self.documents
            if all(document.get(key) == value for key, value in query.items())
        )

    async def delete_one(self, query):
        document = await self.find_one(query)
        if not document:
            return SimpleNamespace(deleted_count=0)
        self.documents.remove(document)
        return SimpleNamespace(deleted_count=1)

    async def delete_many(self, query):
        matching = [
            document for document in self.documents
            if all(document.get(key) == value for key, value in query.items())
        ]
        self.documents = [document for document in self.documents if document not in matching]
        return SimpleNamespace(deleted_count=len(matching))


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    async def to_list(self, _length=None):
        return self.documents


class FakeUsers:
    def __init__(self, user):
        self.user = user

    async def find_one(self, _query):
        return self.user

    async def update_one(self, _query, changes, upsert=False):
        self.user.update(changes.get("$set", {}))
        for key, amount in changes.get("$inc", {}).items():
            self.user[key] = self.user.get(key, 0) + amount
        for key in changes.get("$unset", {}):
            self.user.pop(key, None)
        return SimpleNamespace(matched_count=1)


@pytest.mark.parametrize("twofa_enabled", [None, False, True])
def test_login_always_requires_email_otp(monkeypatch, twofa_enabled):
    user = {"_id": "user-1", "email": "invitee@example.com", "password_hash": "hashed"}
    if twofa_enabled is not None:
        user["twofa_enabled"] = twofa_enabled
    monkeypatch.setattr(server, "db", SimpleNamespace(users=FakeUsers(user)))
    monkeypatch.setattr(server, "verify_password", lambda _password, _hashed: True)
    issued = []

    async def issue_otp(email):
        issued.append(email)

    monkeypatch.setattr(server, "_issue_login_otp", issue_otp)

    result = asyncio.run(server.login(
        server.LoginInput(email=user["email"], password="password"),
        Response(),
    ))

    assert result == {"twofa_required": True, "email": user["email"]}
    assert issued == [user["email"]]


def test_resend_login_otp_replaces_expired_code_and_new_code_can_be_used(monkeypatch):
    email = "member@example.com"
    now = server.datetime.now(server.timezone.utc)
    old_code = "111111"
    users = FakeUsers({"_id": "user-1", "email": email, "password_hash": "hashed"})
    otp_codes = FakeCollection([{
        "email": email,
        "code_hash": server.hashlib.sha256(old_code.encode()).hexdigest(),
        "expires_at": (now - server.timedelta(minutes=1)).isoformat(),
        "created_at": (now - server.timedelta(minutes=11)).isoformat(),
        "attempts": 0,
        "purpose": "login",
        "resend_count": 0,
    }])
    sent = []

    async def send_email(**kwargs):
        sent.append(kwargs)

    monkeypatch.setattr(server, "db", SimpleNamespace(users=users, otp_codes=otp_codes))
    monkeypatch.setattr(server, "send_email", send_email)
    monkeypatch.setattr(server.secrets, "randbelow", lambda _limit: 123456)

    with pytest.raises(HTTPException) as expired:
        asyncio.run(server.verify_2fa(
            server.TwoFAVerifyInput(email=email, code=old_code),
            Response(),
        ))
    assert expired.value.status_code == 400
    assert "code_hash" not in otp_codes.documents[0]

    result = asyncio.run(server.resend_login_otp(server.LoginOTPResendInput(email=email)))

    assert result["ok"] is True
    assert sent[0]["to"] == email
    assert len(otp_codes.documents) == 1
    assert otp_codes.documents[0]["code_hash"] == server.hashlib.sha256(b"123456").hexdigest()
    assert otp_codes.documents[0]["code_hash"] != server.hashlib.sha256(old_code.encode()).hexdigest()
    assert otp_codes.documents[0]["resend_count"] == 1
    login_expiry = server.datetime.fromisoformat(otp_codes.documents[0]["expires_at"])
    remaining = login_expiry - server.datetime.now(server.timezone.utc)
    assert server.timedelta(minutes=4) < remaining <= server.timedelta(minutes=5)
    assert "5 minutes" in sent[0]["html"]

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.resend_login_otp(server.LoginOTPResendInput(email=email)))
    assert exc.value.status_code == 429
    assert len(sent) == 1

    monkeypatch.setattr(server, "create_access_token", lambda *_args, **_kwargs: "access")
    monkeypatch.setattr(server, "create_refresh_token", lambda *_args, **_kwargs: "refresh")
    monkeypatch.setattr(server, "set_auth_cookies", lambda *_args, **_kwargs: None)
    result = asyncio.run(server.verify_2fa(
        server.TwoFAVerifyInput(email=email, code="123456"),
        Response(),
    ))

    assert result["email"] == email
    assert otp_codes.documents == []


def test_resend_login_otp_requires_a_pending_login_code(monkeypatch):
    email = "member@example.com"
    monkeypatch.setattr(server, "db", SimpleNamespace(
        users=FakeUsers({"_id": "user-1", "email": email, "password_hash": "hashed"}),
        otp_codes=FakeCollection(),
    ))

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.resend_login_otp(server.LoginOTPResendInput(email=email)))

    assert exc.value.status_code == 400


def test_login_locks_account_after_five_failed_passwords(monkeypatch):
    user = {
        "_id": "user-1",
        "email": "member@example.com",
        "password_hash": "hashed",
        "failed_login_attempts": 4,
    }
    users = FakeCollection([user])
    monkeypatch.setattr(server, "db", SimpleNamespace(users=users))
    monkeypatch.setattr(server, "verify_password", lambda _password, _hashed: False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.login(
            server.LoginInput(email=user["email"], password="wrong"),
            Response(),
        ))

    assert exc.value.status_code == 423
    assert "locked" in exc.value.detail.lower()
    assert user["failed_login_attempts"] == 5
    assert user["account_locked"] is True
    assert "account_locked_at" in user


def test_login_warns_when_three_attempts_remain(monkeypatch):
    user = {
        "_id": "user-1",
        "email": "member@example.com",
        "password_hash": "hashed",
        "failed_login_attempts": 1,
    }
    monkeypatch.setattr(server, "db", SimpleNamespace(users=FakeUsers(user)))
    monkeypatch.setattr(server, "verify_password", lambda _password, _hashed: False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.login(
            server.LoginInput(email=user["email"], password="wrong"),
            Response(),
        ))

    assert exc.value.status_code == 401
    assert "3 attempts remaining" in exc.value.detail
    assert "Super Admin must unlock it" in exc.value.detail
    assert user["failed_login_attempts"] == 2
    assert "account_locked" not in user


def test_legacy_expired_lockout_remains_locked_until_admin_unlock(monkeypatch):
    user = {
        "_id": "user-1",
        "email": "member@example.com",
        "password_hash": "hashed",
        "failed_login_attempts": 5,
        "locked_until": (server.datetime.now(server.timezone.utc) - server.timedelta(seconds=1)).isoformat(),
    }
    monkeypatch.setattr(server, "db", SimpleNamespace(users=FakeUsers(user)))
    monkeypatch.setattr(server, "verify_password", lambda _password, _hashed: False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.login(
            server.LoginInput(email=user["email"], password="wrong"),
            Response(),
        ))

    assert exc.value.status_code == 423
    assert "Super Admin to unlock" in exc.value.detail
    assert user["failed_login_attempts"] == 5
    assert user["account_locked"] is True
    assert "locked_until" not in user


def test_team_list_shows_legacy_lock_even_when_old_timer_expired(monkeypatch):
    user = {
        "_id": ObjectId(),
        "email": "member@example.com",
        "failed_login_attempts": 5,
        "locked_until": (server.datetime.now(server.timezone.utc) - server.timedelta(seconds=1)).isoformat(),
    }

    class TeamUsers(FakeCollection):
        def find(self, _query=None, _projection=None):
            return FakeCursor(self.documents)

    monkeypatch.setattr(server, "db", SimpleNamespace(
        users=TeamUsers([user]),
        user_entity_roles=TeamUsers(),
    ))

    members = asyncio.run(server.team_users(
        user={"id": "admin-1", "is_super_admin": True},
    ))

    assert members[0]["is_locked"] is True
    assert members[0]["failed_login_attempts"] == 5


def test_locked_account_is_rejected_until_admin_unlock(monkeypatch):
    user = {
        "_id": "user-1",
        "email": "member@example.com",
        "password_hash": "hashed",
        "failed_login_attempts": 5,
        "account_locked": True,
    }
    monkeypatch.setattr(server, "db", SimpleNamespace(users=FakeCollection([user])))

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.login(
            server.LoginInput(email=user["email"], password="correct"),
            Response(),
        ))

    assert exc.value.status_code == 423
    assert "Super Admin to unlock" in exc.value.detail


def test_super_admin_unlock_clears_attempts_and_lockout(monkeypatch):
    member_id = ObjectId()
    users = FakeCollection([{
        "_id": member_id,
        "email": "member@example.com",
        "failed_login_attempts": 5,
        "account_locked": True,
        "account_locked_at": server.datetime.now(server.timezone.utc).isoformat(),
    }])
    audit_log = FakeCollection()
    monkeypatch.setattr(server, "db", SimpleNamespace(users=users, audit_log=audit_log))

    result = asyncio.run(server.unlock_team_user(
        server.UnlockAccountInput(user_id=str(member_id)),
        user={"id": "admin-1", "full_name": "Admin", "is_super_admin": True},
    ))

    assert result == {"ok": True}
    assert users.documents[0]["failed_login_attempts"] == 0
    assert "account_locked" not in users.documents[0]
    assert "account_locked_at" not in users.documents[0]
    assert "locked_until" not in users.documents[0]
    assert audit_log.documents[0]["action"] == "unlock_account"


def test_users_cannot_disable_email_otp():
    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.toggle_2fa(
            server.TwoFAToggleInput(enabled=False),
            user={"id": "user-1"},
        ))

    assert exc.value.status_code == 400


def test_invitation_request_does_not_require_a_full_name():
    invitation = server.InviteInput(
        email="invitee@example.com",
        roles=[{"entity_id": "entity-1", "role": "viewer"}],
    )

    assert invitation.full_name is None


def test_invitation_password_requires_at_least_eight_characters():
    with pytest.raises(ValidationError):
        server.AcceptInvitationInput(
            token="a" * 32,
            password="Aa1!",
            confirm_password="Aa1!",
        )


@pytest.mark.parametrize("password", ["lowercase1!", "Uppercase!", "Uppercase1"])
def test_invitation_password_requires_uppercase_number_and_special_character(password):
    body = server.AcceptInvitationInput(
        token="a" * 32,
        password=password,
        confirm_password=password,
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.accept_invitation(body))

    assert exc.value.status_code == 400
    assert "uppercase letter, one number, and one special character" in exc.value.detail


def test_forgot_password_request_does_not_disclose_unknown_accounts(monkeypatch):
    user = {"_id": "user-1", "email": "known@example.com", "password_hash": "hashed"}
    users = FakeCollection([user])
    otp_codes = FakeCollection()
    sent = []

    async def send_email(**kwargs):
        sent.append(kwargs)

    monkeypatch.setattr(server, "db", SimpleNamespace(users=users, otp_codes=otp_codes))
    monkeypatch.setattr(server, "send_email", send_email)
    known = asyncio.run(server.request_password_reset(
        server.PasswordResetRequestInput(email="known@example.com")
    ))
    unknown = asyncio.run(server.request_password_reset(
        server.PasswordResetRequestInput(email="missing@example.com")
    ))

    assert known == unknown
    assert "If an account exists" in known["message"]
    assert len(sent) == 1
    assert sent[0]["to"] == "known@example.com"
    assert sent[0]["subject"] == "Reset your Hapo Books password"
    assert otp_codes.documents[0]["purpose"] == "password_reset"
    assert otp_codes.documents[0]["attempts"] == 0
    reset_expiry = server.datetime.fromisoformat(otp_codes.documents[0]["expires_at"])
    reset_created = server.datetime.fromisoformat(otp_codes.documents[0]["created_at"])
    assert reset_expiry - reset_created == server.timedelta(minutes=5)
    assert "5 minutes" in sent[0]["html"]


def test_password_reset_changes_password_consumes_code_and_revokes_sessions(monkeypatch):
    email = "member@example.com"
    user = {
        "_id": "user-1",
        "email": email,
        "full_name": "Member",
        "password_hash": "old-hash",
        "token_version": 2,
    }
    users = FakeCollection([user])
    otp_codes = FakeCollection([{
        "email": email,
        "code_hash": server.hashlib.sha256(b"123456").hexdigest(),
        "expires_at": (server.datetime.now(server.timezone.utc) + server.timedelta(minutes=5)).isoformat(),
        "attempts": 0,
        "purpose": "password_reset",
    }])
    audit_log = FakeCollection()
    monkeypatch.setattr(server, "db", SimpleNamespace(users=users, otp_codes=otp_codes, audit_log=audit_log))
    monkeypatch.setattr(server, "hash_password", lambda password: f"hashed:{password}")
    response = Response()

    result = asyncio.run(server.reset_password(
        server.PasswordResetInput(
            email=email,
            code="123456",
            password="Strong-pass1",
            confirm_password="Strong-pass1",
        ),
        response,
    ))

    assert result["ok"] is True
    assert user["password_hash"] == "hashed:Strong-pass1"
    assert user["token_version"] == 3
    assert otp_codes.documents == []
    assert audit_log.documents[0]["action"] == "password_reset"
    assert "access_token" in response.headers.get("set-cookie", "")
    assert "Max-Age=0" in response.headers.get("set-cookie", "")


def test_password_reset_rejects_login_codes(monkeypatch):
    email = "member@example.com"
    user = {"_id": "user-1", "email": email, "password_hash": "old-hash"}
    users = FakeCollection([user])
    otp_codes = FakeCollection([{
        "email": email,
        "code_hash": server.hashlib.sha256(b"123456").hexdigest(),
        "expires_at": (server.datetime.now(server.timezone.utc) + server.timedelta(minutes=5)).isoformat(),
        "attempts": 0,
        "purpose": "login",
    }])
    monkeypatch.setattr(server, "db", SimpleNamespace(users=users, otp_codes=otp_codes))

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server.reset_password(
            server.PasswordResetInput(
                email=email,
                code="123456",
                password="Strong-pass1",
                confirm_password="Strong-pass1",
            ),
            Response(),
        ))

    assert exc.value.status_code == 400
    assert user["password_hash"] == "old-hash"
    assert otp_codes.documents[0]["purpose"] == "login"


def test_expired_invitation_is_rejected_and_invalidated(monkeypatch):
    token = "expired-invitation-token"
    user = {
        "_id": ObjectId(),
        "email": "invitee@example.com",
        "invitation_status": "pending",
        "invitation_token_hash": server.hashlib.sha256(token.encode()).hexdigest(),
        "invitation_expires_at": (
            server.datetime.now(server.timezone.utc) - server.timedelta(seconds=1)
        ).isoformat(),
    }
    users = FakeCollection([user])
    monkeypatch.setattr(server, "db", SimpleNamespace(users=users))

    with pytest.raises(HTTPException) as exc:
        asyncio.run(server._pending_invitation(token))

    assert exc.value.status_code == 410
    assert user["invitation_status"] == "expired"
    assert "invitation_token_hash" not in user
    assert "invitation_expires_at" not in user


@pytest.mark.parametrize(
    ("public_base", "origin", "expected_base", "local_http_allowed", "existing_invitation_status"),
    [
        ("https://books.example.com", "http://localhost:3000", "https://books.example.com", False, None),
        ("", "http://localhost:3000", "http://localhost:3000", True, None),
        ("", "http://localhost:3000", "http://localhost:3000", True, "pending"),
        ("", "http://localhost:3000", "http://localhost:3000", True, "expired"),
    ],
)
def test_super_admin_invite_sends_email_and_saves_selected_roles(
    monkeypatch, public_base, origin, expected_base, local_http_allowed, existing_invitation_status,
):
    existing_id = ObjectId() if existing_invitation_status else None
    existing_user = {
        "_id": existing_id,
        "email": "newuser@example.com",
        "invitation_status": existing_invitation_status,
        "invitation_token_hash": "old-token-hash",
        "invitation_expires_at": "old-expiry",
    } if existing_invitation_status else None
    users = FakeCollection([existing_user] if existing_user else [])
    roles = FakeCollection()
    sent = []

    async def send_email(**kwargs):
        sent.append(kwargs)

    async def audit(*_args):
        return None

    monkeypatch.setattr(server, "db", SimpleNamespace(
        users=users,
        entities=FakeCollection([{"id": "entity-1"}]),
        user_entity_roles=roles,
    ))
    monkeypatch.setattr(server, "PUBLIC_BASE", public_base)
    monkeypatch.setattr(server, "send_email", send_email)
    monkeypatch.setattr(server, "_audit", audit)

    result = asyncio.run(server.team_invite(
        server.InviteInput(
            email="NewUser@example.com",
            roles=[{"entity_id": "entity-1", "role": "bookkeeper"}],
        ),
        request=SimpleNamespace(headers={"origin": origin}),
        user={"id": "admin-1", "is_super_admin": True},
    ))

    assert result["email"] == "newuser@example.com"
    assert result["full_name"] == "newuser"
    assert result["invitation_status"] == "pending"
    assert users.documents[0]["invitation_status"] == "pending"
    if existing_invitation_status:
        assert result["id"] == str(existing_id)
        assert users.documents[0]["invitation_token_hash"] != "old-token-hash"
        assert "invitation_expires_at" in users.documents[0]
    expires_at = server.datetime.fromisoformat(users.documents[0]["invitation_expires_at"])
    invited_at = server.datetime.fromisoformat(users.documents[0]["invited_at"])
    assert expires_at - invited_at == server.timedelta(days=server.INVITATION_EXPIRY_DAYS)
    assert roles.documents == [{
        "user_id": result["id"],
        "entity_id": "entity-1",
        "role": "bookkeeper",
    }]
    assert sent[0]["to"] == "newuser@example.com"
    assert "Accept invitation" in sent[0]["html"]
    assert f'href="{expected_base}/#invite=' in sent[0]["html"]
    assert sent[0]["allow_local_http_links"] is local_http_allowed


def test_team_users_marks_elapsed_invitation_expired(monkeypatch):
    expired_at = (
        server.datetime.now(server.timezone.utc) - server.timedelta(seconds=1)
    ).isoformat()
    user = {
        "_id": ObjectId(),
        "email": "invitee@example.com",
        "invitation_status": "pending",
        "invitation_token_hash": "expired-token-hash",
        "invitation_expires_at": expired_at,
    }

    class TeamCollection(FakeCollection):
        def find(self, _query, _projection=None):
            return FakeCursor(self.documents)

    users = TeamCollection([user])
    monkeypatch.setattr(server, "db", SimpleNamespace(
        users=users,
        user_entity_roles=TeamCollection(),
    ))

    result = asyncio.run(server.team_users(user={"id": "admin-1", "is_super_admin": True}))

    assert result[0]["invitation_status"] == "expired"
    assert user["invitation_status"] == "expired"
    assert "invitation_token_hash" not in user
    assert "invitation_expires_at" not in user


def test_invitation_links_only_use_local_http_origins_without_public_base(monkeypatch):
    monkeypatch.setattr(server, "PUBLIC_BASE", "")

    assert server._invitation_link("token", "http://localhost:3000") == (
        "http://localhost:3000/#invite=token"
    )
    with pytest.raises(HTTPException) as exc:
        server._invitation_link("token", "http://example.com:3000")
    assert exc.value.status_code == 503


def test_email_safety_allows_http_only_for_explicit_local_invite(monkeypatch):
    local_invite = '<a href="http://localhost:3000/login#invite=token">Accept invitation</a>'
    email_util._assert_safe_email(
        "Invitation",
        local_invite,
        allow_local_http_links=True,
    )

    with pytest.raises(ValueError):
        email_util._assert_safe_email(
            "Invitation",
            '<a href="http://example.com/login#invite=token">Accept invitation</a>',
            allow_local_http_links=True,
        )
    with pytest.raises(ValueError):
        email_util._assert_safe_email("Invitation", local_invite)


def test_delete_member_removes_account_access_and_otp_but_keeps_history(monkeypatch):
    admin_id = ObjectId()
    member_id = ObjectId()
    users = FakeCollection([
        {"_id": admin_id, "email": "admin@example.com", "is_super_admin": True},
        {"_id": member_id, "email": "member@example.com", "is_super_admin": False},
    ])
    roles = FakeCollection([{"user_id": str(member_id), "entity_id": "entity-1", "role": "viewer"}])
    otp_codes = FakeCollection([{"email": "member@example.com", "code_hash": "hashed"}])
    journal_entries = FakeCollection([{"created_by": str(member_id), "id": "entry-1"}])
    audit_log = FakeCollection()
    monkeypatch.setattr(server, "db", SimpleNamespace(
        users=users,
        user_entity_roles=roles,
        otp_codes=otp_codes,
        journal_entries=journal_entries,
        audit_log=audit_log,
    ))

    result = asyncio.run(server.delete_team_user(
        str(member_id),
        user={"id": str(admin_id), "is_super_admin": True, "full_name": "Admin"},
    ))

    assert result == {"ok": True}
    assert asyncio.run(users.find_one({"_id": member_id})) is None
    assert roles.documents == []
    assert otp_codes.documents == []
    assert journal_entries.documents == [{"created_by": str(member_id), "id": "entry-1"}]
    assert audit_log.documents[0]["action"] == "delete_member"


def test_delete_member_protects_self_and_primary_admin(monkeypatch):
    admin_id = ObjectId()
    primary_id = ObjectId()
    users = FakeCollection([
        {"_id": admin_id, "email": "admin@example.com", "is_super_admin": True},
        {"_id": primary_id, "email": "primary@example.com", "is_super_admin": True},
    ])
    monkeypatch.setattr(server, "db", SimpleNamespace(users=users))
    monkeypatch.setenv("ADMIN_EMAIL", "primary@example.com")
    admin = {"id": str(admin_id), "is_super_admin": True}

    with pytest.raises(HTTPException) as self_error:
        asyncio.run(server.delete_team_user(str(admin_id), user=admin))
    assert self_error.value.status_code == 400

    with pytest.raises(HTTPException) as primary_error:
        asyncio.run(server.delete_team_user(str(primary_id), user=admin))
    assert primary_error.value.status_code == 400
    assert len(users.documents) == 2

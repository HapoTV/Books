import asyncio
from types import SimpleNamespace

import server


def test_application_lifespan_preserves_startup_and_shutdown(monkeypatch):
    calls = []
    monkeypatch.setenv("JWT_SECRET", "test-secret-with-at-least-thirty-two-characters")

    async def connect():
        calls.append("connect")

    async def close():
        calls.append("close")

    async def seed():
        calls.append("seed")

    def init_storage():
        calls.append("storage")

    monkeypatch.setattr(server, "db", SimpleNamespace(connect=connect, close=close))
    monkeypatch.setattr(server, "seed", seed)
    monkeypatch.setattr(server, "init_storage", init_storage)

    fastapi_app = server.app.app

    async def run_lifespan():
        async with fastapi_app.router.lifespan_context(fastapi_app):
            assert calls == ["connect", "seed", "storage"]
            assert server._storage_ready is True

    asyncio.run(run_lifespan())
    assert calls == ["connect", "seed", "storage", "close"]
    assert server._storage_ready is False


def test_application_lifespan_rejects_missing_jwt_secret_before_connect(monkeypatch):
    calls = []

    async def connect():
        calls.append("connect")

    async def close():
        calls.append("close")

    monkeypatch.setattr(server, "db", SimpleNamespace(connect=connect, close=close))
    monkeypatch.delenv("JWT_SECRET", raising=False)

    fastapi_app = server.app.app

    async def run_lifespan():
        async with fastapi_app.router.lifespan_context(fastapi_app):
            pass

    try:
        asyncio.run(run_lifespan())
    except RuntimeError as exc:
        assert "JWT_SECRET" in str(exc)
    else:
        raise AssertionError("Startup should reject a missing JWT_SECRET")

    assert calls == []


def test_application_lifespan_rejects_template_jwt_secret_before_connect(monkeypatch):
    calls = []

    async def connect():
        calls.append("connect")

    async def close():
        calls.append("close")

    monkeypatch.setattr(server, "db", SimpleNamespace(connect=connect, close=close))
    monkeypatch.setenv("JWT_SECRET", "replace-with-a-long-random-secret")

    fastapi_app = server.app.app

    async def run_lifespan():
        async with fastapi_app.router.lifespan_context(fastapi_app):
            pass

    try:
        asyncio.run(run_lifespan())
    except RuntimeError as exc:
        assert "JWT_SECRET" in str(exc)
    else:
        raise AssertionError("Startup should reject a template JWT_SECRET")

    assert calls == []


def test_cloud_run_config_requires_email_and_public_frontend(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "hapo-books")
    for name in (
        "ADMIN_EMAIL",
        "RESEND_API_KEY",
        "EMAIL_FROM_EMAIL",
        "FRONTEND_URL",
        "BACKEND_PUBLIC_URL",
    ):
        monkeypatch.delenv(name, raising=False)

    try:
        server.validate_cloud_run_config()
    except RuntimeError as exc:
        assert "ADMIN_EMAIL" in str(exc)
        assert "RESEND_API_KEY" in str(exc)
        assert "FRONTEND_URL" in str(exc)
        assert "BACKEND_PUBLIC_URL" in str(exc)
    else:
        raise AssertionError("Cloud Run should reject missing required configuration")


def test_cloud_run_config_rejects_template_resend_key(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "hapo-books")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@hapogroup.co.za")
    monkeypatch.setenv("RESEND_API_KEY", "replace-with-resend-api-key")
    monkeypatch.setenv("EMAIL_FROM_EMAIL", "books@hapogroup.co.za")
    monkeypatch.setenv("FRONTEND_URL", "https://books.hapogroup.co.za")
    monkeypatch.setenv("BACKEND_PUBLIC_URL", "https://api.hapogroup.co.za")

    try:
        server.validate_cloud_run_config()
    except RuntimeError as exc:
        assert "RESEND_API_KEY" in str(exc)
    else:
        raise AssertionError("Cloud Run should reject a template Resend key")


def test_cloud_run_config_requires_https_origins(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "hapo-books")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@hapogroup.co.za")
    monkeypatch.setenv("RESEND_API_KEY", "resend-placeholder")
    monkeypatch.setenv("EMAIL_FROM_EMAIL", "books@hapogroup.co.za")
    monkeypatch.setenv("FRONTEND_URL", "http://books.hapogroup.co.za")
    monkeypatch.setenv("BACKEND_PUBLIC_URL", "https://api.hapogroup.co.za")
    monkeypatch.setenv("CORS_ORIGINS", "http://books.hapogroup.co.za")

    try:
        server.validate_cloud_run_config()
    except RuntimeError as exc:
        assert "FRONTEND_URL" in str(exc)
    else:
        raise AssertionError("Cloud Run should reject non-HTTPS frontend origins")


def test_cloud_run_config_rejects_non_https_cors_origin(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "hapo-books")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@hapogroup.co.za")
    monkeypatch.setenv("RESEND_API_KEY", "resend-placeholder")
    monkeypatch.setenv("EMAIL_FROM_EMAIL", "books@hapogroup.co.za")
    monkeypatch.setenv("FRONTEND_URL", "https://books.hapogroup.co.za")
    monkeypatch.setenv("BACKEND_PUBLIC_URL", "https://api.hapogroup.co.za")
    monkeypatch.setenv("CORS_ORIGINS", "http://preview.hapogroup.co.za")

    try:
        server.validate_cloud_run_config()
    except RuntimeError as exc:
        assert "CORS_ORIGINS" in str(exc)
    else:
        raise AssertionError("Cloud Run should reject non-HTTPS CORS origins")


def test_cloud_run_config_accepts_https_origins(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "hapo-books")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@hapogroup.co.za")
    monkeypatch.setenv("RESEND_API_KEY", "resend-placeholder")
    monkeypatch.setenv("EMAIL_FROM_EMAIL", "books@hapogroup.co.za")
    monkeypatch.setenv("FRONTEND_URL", "https://books.hapogroup.co.za")
    monkeypatch.setenv("BACKEND_PUBLIC_URL", "https://api.hapogroup.co.za")
    monkeypatch.setenv(
        "CORS_ORIGINS",
        "https://books.hapogroup.co.za, https://preview.hapogroup.co.za",
    )

    assert server.validate_cloud_run_config() is None


def test_cloud_run_config_rejects_non_https_backend_public_url(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "hapo-books")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@hapogroup.co.za")
    monkeypatch.setenv("RESEND_API_KEY", "resend-placeholder")
    monkeypatch.setenv("EMAIL_FROM_EMAIL", "books@hapogroup.co.za")
    monkeypatch.setenv("FRONTEND_URL", "https://books.hapogroup.co.za")
    monkeypatch.setenv("BACKEND_PUBLIC_URL", "http://api.hapogroup.co.za")

    try:
        server.validate_cloud_run_config()
    except RuntimeError as exc:
        assert "BACKEND_PUBLIC_URL" in str(exc)
    else:
        raise AssertionError("Cloud Run should reject a non-HTTPS backend public URL")


def test_document_download_links_use_the_backend_origin(monkeypatch):
    inserted = []

    class DocumentTokens:
        async def insert_one(self, document):
            inserted.append(document)

    monkeypatch.setattr(server, "db", SimpleNamespace(document_tokens=DocumentTokens()))
    monkeypatch.setattr(
        server,
        "BACKEND_PUBLIC_URL",
        "https://hapo-books-staging-65163883318.europe-west2.run.app",
    )

    url = asyncio.run(server._make_doc_link("entity-id", "invoice", "invoice-id", "invoice"))

    assert url.startswith(
        "https://hapo-books-staging-65163883318.europe-west2.run.app/api/public/documents/"
    )
    assert inserted[0]["token"] == url.rsplit("/", 1)[-1]
    assert inserted[0]["expires_at"]


def test_cloud_run_cors_uses_only_configured_origins(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "hapo-books")
    monkeypatch.setenv("FRONTEND_URL", "https://books.hapogroup.co.za")
    monkeypatch.setenv("CORS_ORIGINS", "https://preview.hapogroup.co.za")

    assert server._configured_cors_origins() == {
        "https://books.hapogroup.co.za",
        "https://preview.hapogroup.co.za",
    }


def test_local_cors_defaults_are_kept_outside_cloud_run(monkeypatch):
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    assert server._configured_cors_origins() == {
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    }


def test_seed_promotes_configured_bootstrap_admin_without_name_error(monkeypatch):
    admin_updates = []
    entities = [{"id": "entity-1", "name": "Hapo Group"}]

    class Cursor:
        async def to_list(self, _limit):
            return entities

    class Collection:
        def __init__(self, count=0, documents=None):
            self.count = count
            self.documents = documents or []

        async def create_index(self, *_args, **_kwargs):
            return None

        async def count_documents(self, _query):
            return self.count

        def find(self, *_args, **_kwargs):
            return Cursor()

        async def find_one(self, _query):
            return {"role": "owner"}

        async def update_one(self, query, changes):
            admin_updates.append((query, changes))

    database = SimpleNamespace(
        users=Collection(),
        entities=Collection(count=1, documents=entities),
        chart_of_accounts=Collection(),
        journal_entries=Collection(),
        user_entity_roles=Collection(),
        invoices=Collection(),
        bills=Collection(),
        contacts=Collection(),
        tax_rates=Collection(count=1),
    )

    async def bootstrap_admin():
        return "admin-id"

    monkeypatch.setattr(server, "db", database)
    monkeypatch.setattr(server, "_ensure_bootstrap_admin", bootstrap_admin)
    monkeypatch.setenv("ADMIN_EMAIL", "ADMIN@HAPOGROUP.CO.ZA")

    asyncio.run(server.seed())

    assert admin_updates == [
        ({"email": "admin@hapogroup.co.za"}, {"$set": {"is_super_admin": True}})
    ]

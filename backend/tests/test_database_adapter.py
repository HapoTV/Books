from sqlalchemy.dialects import postgresql

from database import (
    COLLECTIONS,
    _QueryBuilder,
    _apply_update,
    _projection,
    normalize_database_url,
    _database_pool_options,
    PostgresDatabase,
    tables,
)
from tests.postgres_test_store import PostgresTestDatabase


def test_query_builder_covers_used_mongo_operators():
    query = {
        "entity_id": "entity-1",
        "status": {"$in": ["sent", "partial"]},
        "due_date": {"$gte": "2026-01-01", "$lte": "2026-12-31"},
        "contact_name": {"$regex": "^Acme$", "$options": "i"},
        "$or": [{"archived": {"$ne": True}}, {"archived": {"$exists": False}}],
    }

    statement = _QueryBuilder().build(tables["invoices"], query)
    compiled = statement.compile(dialect=postgresql.dialect())

    assert "jsonb_extract_path" in str(compiled)
    assert "@>" in str(compiled)
    assert "~*" in str(compiled)
    assert "q_1" in compiled.params
    assert len(COLLECTIONS) == 34


def test_query_builder_matches_fields_inside_line_item_arrays():
    statement = _QueryBuilder().build(
        tables["journal_entries"], {"lines.account_id": "account-1"}
    )
    compiled = statement.compile(dialect=postgresql.dialect())

    assert "@>" in str(compiled)
    assert {"lines": [{"account_id": "account-1"}]} in compiled.params.values()


def test_projection_supports_inclusion_and_exclusion():
    document = {
        "_id": "mongo-id",
        "id": "business-id",
        "name": "Acme",
        "address": {"city": "Johannesburg", "country": "ZA"},
    }

    assert _projection(document, {"_id": 0}) == {
        "id": "business-id",
        "name": "Acme",
        "address": {"city": "Johannesburg", "country": "ZA"},
    }
    assert _projection(document, {"name": 1, "address.city": 1}) == {
        "name": "Acme",
        "address": {"city": "Johannesburg"},
    }


def test_update_operators_preserve_and_modify_document_fields():
    document = {"_id": "id-1", "attempts": 2, "settings": {"enabled": True}}

    _apply_update(
        document,
        {
            "$inc": {"attempts": 1},
            "$set": {"settings.enabled": False, "name": "Hapo"},
            "$unset": {"obsolete": ""},
        },
    )

    assert document == {
        "_id": "id-1",
        "attempts": 3,
        "settings": {"enabled": False},
        "name": "Hapo",
    }


def test_supabase_url_uses_async_driver_and_asyncpg_ssl_parameter():
    assert normalize_database_url(
        "postgresql://user:pass@db.example.com:5432/postgres?sslmode=require"
    ) == "postgresql+asyncpg://user:pass@db.example.com:5432/postgres?ssl=require"
    assert normalize_database_url(
        "postgresql://user:pass@db.example.com:5432/postgres?sslmode=require",
        driver="psycopg",
    ) == "postgresql+psycopg://user:pass@db.example.com:5432/postgres?sslmode=require"


def test_database_connection_pool_is_bounded_and_configurable(monkeypatch):
    monkeypatch.delenv("DB_POOL_SIZE", raising=False)
    monkeypatch.delenv("DB_MAX_OVERFLOW", raising=False)
    assert _database_pool_options() == {"pool_size": 5, "max_overflow": 0}

    monkeypatch.setenv("DB_POOL_SIZE", "3")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "2")
    assert _database_pool_options() == {"pool_size": 3, "max_overflow": 2}


def test_database_connection_pool_rejects_invalid_values(monkeypatch):
    monkeypatch.setenv("DB_POOL_SIZE", "not-an-integer")
    try:
        _database_pool_options()
    except RuntimeError as exc:
        assert "DB_POOL_SIZE" in str(exc)
    else:
        raise AssertionError("Invalid database pool settings should fail explicitly")


def test_dynamic_collection_access_used_by_company_data_reset():
    database = PostgresDatabase()

    assert database["purchase_orders"].name == "purchase_orders"


def test_integration_test_database_uses_sync_postgres_driver():
    database = PostgresTestDatabase(
        "postgresql://user:pass@db.example.com:5432/postgres?sslmode=require"
    )
    try:
        assert database.engine.url.drivername == "postgresql+psycopg"
        assert database.engine.url.query["sslmode"] == "require"
    finally:
        database.engine.dispose()

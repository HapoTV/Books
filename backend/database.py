"""PostgreSQL-backed compatibility layer for the application's document operations."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import (
    JSON,
    Column,
    Index,
    MetaData,
    String,
    Table,
    and_,
    bindparam,
    cast,
    delete,
    false,
    func,
    insert,
    not_,
    or_,
    select,
    text,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

logger = logging.getLogger("hapo.database")

COLLECTIONS = (
    "audit_log",
    "bank_accounts",
    "bank_rules",
    "bank_transactions",
    "bills",
    "budgets",
    "category_memory",
    "chart_of_accounts",
    "contacts",
    "cron_runs",
    "document_tokens",
    "entities",
    "extract_jobs",
    "fixed_assets",
    "inventory_items",
    "invoices",
    "journal_entries",
    "online_payments",
    "otp_codes",
    "pay_tokens",
    "payments",
    "products",
    "project_costs",
    "projects",
    "purchase_orders",
    "quotes",
    "recurring_bills",
    "recurring_invoices",
    "sales_orders",
    "stock_movements",
    "tax_rates",
    "time_entries",
    "user_entity_roles",
    "users",
)

metadata = MetaData()
tables = {
    name: Table(
        name,
        metadata,
        Column("doc_id", String, primary_key=True),
        Column("data", JSONB, nullable=False),
    )
    for name in COLLECTIONS
}
for name, table in tables.items():
    Index(
        f"ix_{name}_data_gin",
        table.c.data,
        postgresql_using="gin",
        postgresql_ops={"data": "jsonb_path_ops"},
    )


@dataclass
class InsertOneResult:
    inserted_id: str


@dataclass
class InsertManyResult:
    inserted_ids: list[str]


@dataclass
class UpdateResult:
    matched_count: int
    modified_count: int


@dataclass
class DeleteResult:
    deleted_count: int


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if value.__class__.__name__ == "ObjectId":
        return str(value)
    if hasattr(value, "model_dump"):
        return _plain(value.model_dump())
    return value


def _doc_id(document: dict) -> str:
    value = document.get("_id") or document.get("id")
    if value is None:
        value = uuid.uuid4().hex
    return str(value)


def _new_object_id() -> str:
    try:
        from bson import ObjectId
    except ImportError as exc:
        raise RuntimeError("The bson package is required to create user IDs.") from exc
    return str(ObjectId())


def _contains(table: Table, path: str, value: Any):
    nested = _plain(value)
    parts = path.split(".")
    for part in reversed(parts[1:] if parts[0] == "lines" else parts):
        nested = {part: nested}
    if parts[0] == "lines":
        nested = {"lines": [nested]}
    return table.c.data.contains(nested)


def normalize_database_url(url: str, driver="asyncpg") -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    parts = urlsplit(url)
    scheme = parts.scheme
    if scheme == "postgresql":
        scheme = f"postgresql+{driver}"
    elif scheme.startswith("postgresql+"):
        scheme = f"postgresql+{driver}"
    query = [
        (
            "ssl" if driver == "asyncpg" and key == "sslmode"
            else "sslmode" if driver == "psycopg" and key == "ssl"
            else key,
            value,
        )
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _database_pool_options() -> dict[str, int]:
    settings = (
        ("DB_POOL_SIZE", 5, 1),
        ("DB_MAX_OVERFLOW", 0, 0),
    )
    options = {}
    for name, default, minimum in settings:
        raw_value = os.environ.get(name, str(default))
        try:
            value = int(raw_value)
        except ValueError as exc:
            raise RuntimeError(f"{name} must be an integer.") from exc
        if value < minimum:
            raise RuntimeError(f"{name} must be at least {minimum}.")
        options["pool_size" if name == "DB_POOL_SIZE" else "max_overflow"] = value
    return options


def _path_expr(table: Table, path: str):
    parts = path.split(".")
    return func.jsonb_extract_path(table.c.data, *parts)


class _QueryBuilder:
    def __init__(self):
        self.params = 0

    def _value(self, value: Any):
        self.params += 1
        return cast(
            bindparam(f"q_{self.params}", value=_plain(value), type_=JSON()),
            JSONB,
        )

    def build(self, table: Table, query: dict | None):
        if not query:
            return text("true")
        clauses = []
        for key, expected in query.items():
            if key == "$or":
                clauses.append(or_(*(self.build(table, item) for item in expected)))
                continue
            if key == "$and":
                clauses.append(and_(*(self.build(table, item) for item in expected)))
                continue

            actual = _path_expr(table, key)
            if isinstance(expected, dict) and any(str(k).startswith("$") for k in expected):
                for operator, value in expected.items():
                    if operator == "$options":
                        continue
                    if operator == "$in":
                        clauses.append(or_(*(_contains(table, key, item) for item in value)) if value else false())
                    elif operator == "$nin":
                        matches = or_(*(_contains(table, key, item) for item in value)) if value else false()
                        clauses.append(or_(actual.is_(None), not_(matches)) if value else true())
                    elif operator == "$ne":
                        clauses.append(or_(actual.is_(None), actual != self._value(value)))
                    elif operator == "$exists":
                        clauses.append(actual.is_not(None) if value else actual.is_(None))
                    elif operator in ("$gte", "$gt", "$lte", "$lt"):
                        comparison = {
                            "$gte": lambda: actual >= self._value(value),
                            "$gt": lambda: actual > self._value(value),
                            "$lte": lambda: actual <= self._value(value),
                            "$lt": lambda: actual < self._value(value),
                        }[operator]()
                        clauses.append(comparison)
                    elif operator == "$regex":
                        pattern = bindparam(f"q_{self.params + 1}", value=str(value))
                        self.params += 1
                        regex_op = "~*" if "i" in expected.get("$options", "") else "~"
                        clauses.append(cast(_path_expr(table, key), String).op(regex_op)(pattern))
                    else:
                        raise ValueError(f"Unsupported database query operator: {operator}")
            else:
                clauses.append(_contains(table, key, expected))
        return and_(*clauses)


def _projection(document: dict, projection: dict | None):
    if not projection:
        return document
    included = [key for key, value in projection.items() if value and key != "_id"]
    if included:
        result = {}
        if projection.get("_id") and "_id" in document:
            result["_id"] = document["_id"]
        for path in included:
            source = document
            parts = path.split(".")
            for part in parts:
                if not isinstance(source, dict) or part not in source:
                    source = None
                    break
                source = source[part]
            if source is not None:
                target = result
                for part in parts[:-1]:
                    target = target.setdefault(part, {})
                target[parts[-1]] = source
        return result
    result = dict(document)
    for path, enabled in projection.items():
        if enabled:
            continue
        target = result
        parts = path.split(".")
        for part in parts[:-1]:
            target = target.get(part, {})
            if not isinstance(target, dict):
                break
        else:
            target.pop(parts[-1], None)
    return result


def _set_path(document: dict, path: str, value: Any):
    target = document
    parts = path.split(".")
    for part in parts[:-1]:
        target = target.setdefault(part, {})
    target[parts[-1]] = _plain(value)


def _unset_path(document: dict, path: str):
    target = document
    parts = path.split(".")
    for part in parts[:-1]:
        target = target.get(part)
        if not isinstance(target, dict):
            return
    target.pop(parts[-1], None)


def _apply_update(document: dict, changes: dict):
    if not any(str(key).startswith("$") for key in changes):
        identity = document.get("_id")
        document.clear()
        document.update(_plain(changes))
        if identity is not None:
            document["_id"] = identity
        return document

    for path, value in changes.get("$set", {}).items():
        _set_path(document, path, value)
    for path in changes.get("$unset", {}):
        _unset_path(document, path)
    for path, value in changes.get("$inc", {}).items():
        current = document
        for part in path.split("."):
            current = current.get(part, 0) if isinstance(current, dict) else 0
        _set_path(document, path, (current or 0) + value)
    return document


class PostgresCursor:
    def __init__(self, collection, query: dict | None, projection: dict | None):
        self.collection = collection
        self.query = query or {}
        self.projection = projection
        self.order = []

    def sort(self, key, direction=1):
        if isinstance(key, list):
            self.order.extend(key)
        else:
            self.order.append((key, direction))
        return self

    async def to_list(self, length=None):
        table = self.collection.table
        query = _QueryBuilder()
        statement = select(table.c.data).where(query.build(table, self.query))
        for field, direction in self.order:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", field):
                raise ValueError(f"Invalid sort field: {field}")
            order_expr = func.jsonb_extract_path_text(table.c.data, *field.split("."))
            statement = statement.order_by(order_expr.desc() if direction < 0 else order_expr.asc())
        if length is not None:
            statement = statement.limit(length)
        async with self.collection.database.engine.connect() as connection:
            rows = (await connection.execute(statement)).scalars().all()
        return [_projection(dict(row), self.projection) for row in rows]


class PostgresCollection:
    def __init__(self, database: "PostgresDatabase", name: str):
        self.database = database
        self.name = name
        self.table = tables[name]

    def _where(self, query):
        return _QueryBuilder().build(self.table, query)

    async def find_one(self, query=None, projection=None):
        statement = select(self.table.c.data).where(self._where(query)).limit(1)
        async with self.database.engine.connect() as connection:
            document = (await connection.execute(statement)).scalar_one_or_none()
        return _projection(dict(document), projection) if document is not None else None

    def find(self, query=None, projection=None):
        return PostgresCursor(self, query, projection)

    async def insert_one(self, document):
        payload = _plain(dict(document))
        if not payload.get("_id"):
            payload["_id"] = _new_object_id()
        identity = _doc_id(payload)
        async with self.database.engine.begin() as connection:
            await connection.execute(insert(self.table).values(doc_id=identity, data=payload))
        return InsertOneResult(identity)

    async def insert_many(self, documents):
        rows = []
        ids = []
        for document in documents:
            payload = _plain(dict(document))
            if not payload.get("_id"):
                payload["_id"] = _new_object_id()
            identity = _doc_id(payload)
            rows.append({"doc_id": identity, "data": payload})
            ids.append(identity)
        if rows:
            async with self.database.engine.begin() as connection:
                await connection.execute(insert(self.table), rows)
        return InsertManyResult(ids)

    async def update_one(self, query, changes, upsert=False):
        return await self._update(query, changes, many=False, upsert=upsert)

    async def update_many(self, query, changes, upsert=False):
        return await self._update(query, changes, many=True, upsert=upsert)

    async def _update(self, query, changes, many, upsert=False):
        table = self.table
        async with self.database.engine.begin() as connection:
            statement = select(table.c.doc_id, table.c.data).where(self._where(query)).with_for_update()
            if not many:
                statement = statement.limit(1)
            rows = (await connection.execute(statement)).all()
            if not rows and upsert:
                payload = {}
                for key, value in (query or {}).items():
                    if not key.startswith("$") and not isinstance(value, dict):
                        _set_path(payload, key, value)
                _apply_update(payload, changes)
                identity = _doc_id(payload)
                await connection.execute(insert(table).values(doc_id=identity, data=payload))
                return UpdateResult(0, 0)
            for identity, current in rows:
                payload = _apply_update(dict(current), changes)
                await connection.execute(
                    update(table).where(table.c.doc_id == identity).values(data=payload)
                )
        return UpdateResult(len(rows), len(rows))

    async def delete_one(self, query):
        async with self.database.engine.begin() as connection:
            selection = (
                select(self.table.c.doc_id)
                .where(self._where(query))
                .with_for_update()
                .limit(1)
            )
            identity = (await connection.execute(selection)).scalar_one_or_none()
            if identity is None:
                return DeleteResult(0)
            await connection.execute(delete(self.table).where(self.table.c.doc_id == identity))
        return DeleteResult(1)

    async def delete_many(self, query):
        async with self.database.engine.begin() as connection:
            statement = delete(self.table).where(self._where(query)).returning(self.table.c.doc_id)
            deleted = (await connection.execute(statement)).all()
        return DeleteResult(len(deleted))

    async def count_documents(self, query):
        statement = select(func.count()).select_from(self.table).where(self._where(query))
        async with self.database.engine.connect() as connection:
            return (await connection.execute(statement)).scalar_one()

    async def distinct(self, field, query=None):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", field):
            raise ValueError(f"Invalid distinct field: {field}")
        expression = func.jsonb_extract_path_text(self.table.c.data, *field.split("."))
        statement = select(expression).where(self._where(query)).where(expression.is_not(None)).distinct()
        async with self.database.engine.connect() as connection:
            return list((await connection.execute(statement)).scalars().all())

    async def find_one_and_update(self, query, changes, **_kwargs):
        async with self.database.engine.begin() as connection:
            statement = (
                select(self.table.c.doc_id, self.table.c.data)
                .where(self._where(query))
                .with_for_update()
                .limit(1)
            )
            row = (await connection.execute(statement)).first()
            if row is None:
                return None
            identity, current = row
            payload = _apply_update(dict(current), changes)
            await connection.execute(
                update(self.table).where(self.table.c.doc_id == identity).values(data=payload)
            )
            return dict(current)

    async def create_index(self, keys, unique=False):
        if isinstance(keys, str):
            keys = [(keys, 1)]
        fields = [key for key, _direction in keys]
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", field) for field in fields):
            raise ValueError("Invalid database index field")
        expressions = ", ".join(
            f"(data #>> '{{{field.replace('.', ',')}}}')" for field in fields
        )
        digest = hashlib.sha1(f"{self.name}:{','.join(fields)}".encode()).hexdigest()[:12]
        index_name = f"ix_{self.name}_{digest}"
        unique_sql = "UNIQUE " if unique else ""
        async with self.database.engine.begin() as connection:
            await connection.execute(
                text(
                    f"CREATE {unique_sql}INDEX IF NOT EXISTS {index_name} "
                    f"ON {self.name} ({expressions})"
                )
            )


class PostgresDatabase:
    def __init__(self):
        self.engine: AsyncEngine | None = None

    async def check_connection(self):
        if self.engine is None:
            raise RuntimeError("Database is not connected.")
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    def __getitem__(self, name):
        if name in tables:
            return PostgresCollection(self, name)
        raise KeyError(f"Unknown database collection: {name}")

    def __getattr__(self, name):
        if name in tables:
            return PostgresCollection(self, name)
        raise AttributeError(f"Unknown database collection: {name}")

    async def connect(self):
        url = os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")
        if not url:
            raise RuntimeError("Set SUPABASE_DB_URL to the Supabase PostgreSQL connection string.")
        url = normalize_database_url(url)
        self.engine = create_async_engine(
            url,
            pool_pre_ping=True,
            json_serializer=lambda value: json.dumps(value, default=str),
            pool_timeout=30,
            **_database_pool_options(),
        )
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def close(self):
        if self.engine is not None:
            await self.engine.dispose()
            self.engine = None


db = PostgresDatabase()

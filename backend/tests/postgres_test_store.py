from sqlalchemy import create_engine, delete, func, select, update

from database import _QueryBuilder, _apply_update, normalize_database_url, tables


class PostgresTestCollection:
    def __init__(self, engine, name):
        self.engine = engine
        self.table = tables[name]

    def find(self, query=None, projection=None):
        statement = select(self.table.c.data).where(_QueryBuilder().build(self.table, query))
        with self.engine.connect() as connection:
            return list(connection.execute(statement).scalars().all())

    def find_one(self, query=None, projection=None):
        statement = select(self.table.c.data).where(_QueryBuilder().build(self.table, query)).limit(1)
        with self.engine.connect() as connection:
            return connection.execute(statement).scalar_one_or_none()

    def count_documents(self, query=None):
        statement = select(func.count()).select_from(self.table).where(_QueryBuilder().build(self.table, query))
        with self.engine.connect() as connection:
            return connection.execute(statement).scalar_one()

    def update_one(self, query, changes):
        return self._update(query, changes, many=False)

    def update_many(self, query, changes):
        return self._update(query, changes, many=True)

    def _update(self, query, changes, many):
        statement = select(self.table.c.doc_id, self.table.c.data).where(
            _QueryBuilder().build(self.table, query)
        ).with_for_update()
        if not many:
            statement = statement.limit(1)
        with self.engine.begin() as connection:
            rows = connection.execute(statement).all()
            for identity, document in rows:
                connection.execute(
                    update(self.table)
                    .where(self.table.c.doc_id == identity)
                    .values(data=_apply_update(dict(document), changes))
                )
        return len(rows)

    def delete_one(self, query):
        statement = select(self.table.c.doc_id).where(_QueryBuilder().build(self.table, query)).limit(1)
        with self.engine.begin() as connection:
            identity = connection.execute(statement).scalar_one_or_none()
            if identity is None:
                return 0
            connection.execute(delete(self.table).where(self.table.c.doc_id == identity))
        return 1

    def delete_many(self, query):
        statement = delete(self.table).where(_QueryBuilder().build(self.table, query)).returning(self.table.c.doc_id)
        with self.engine.begin() as connection:
            return len(connection.execute(statement).all())


class PostgresTestDatabase:
    def __init__(self, url):
        if not url:
            raise RuntimeError("Set SUPABASE_DB_URL to run database-backed integration tests.")
        normalized = normalize_database_url(url, driver="psycopg")
        self.engine = create_engine(normalized, pool_pre_ping=True)

    def __getattr__(self, name):
        if name in tables:
            return PostgresTestCollection(self.engine, name)
        raise AttributeError(f"Unknown database collection: {name}")

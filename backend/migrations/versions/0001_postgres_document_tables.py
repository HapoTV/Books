"""Create PostgreSQL tables for the Hapo Books collections."""

from alembic import op

from database import metadata

revision = "0001_postgres_document_tables"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    metadata.create_all(bind=op.get_bind(), checkfirst=True)
    for table in metadata.sorted_tables:
        op.execute(f'ALTER TABLE "{table.name}" ENABLE ROW LEVEL SECURITY')


def downgrade():
    metadata.drop_all(bind=op.get_bind(), checkfirst=True)

"""Add the complete EURECAA platform workflows.

Revision ID: 0002_complete_backend
Revises: 0001_initial_schema
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from app.main import Base

revision = "0002_complete_backend"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    # Add the document timestamp to databases created with the earlier MVP migration.
    columns = {column["name"] for column in inspect(bind).get_columns("verification_documents")}
    if "created_at" not in columns:
        op.add_column("verification_documents", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
        op.execute("UPDATE verification_documents SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL")
    # create_all is additive: it creates only tables that do not yet exist.
    Base.metadata.create_all(bind=bind)

def downgrade():
    # Keep the additive tables/data intact during rollback; dropping payment or verification
    # history is unsafe. Rollback is intentionally non-destructive.
    pass

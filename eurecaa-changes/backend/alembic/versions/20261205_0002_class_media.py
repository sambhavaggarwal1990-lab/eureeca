"""class description media

Adds classes.media: the images / PDFs a teacher attaches to a class description.
Existing rows get an empty list.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('classes', sa.Column('media', sa.JSON(), nullable=False, server_default='[]'))


def downgrade() -> None:
    op.drop_column('classes', 'media')

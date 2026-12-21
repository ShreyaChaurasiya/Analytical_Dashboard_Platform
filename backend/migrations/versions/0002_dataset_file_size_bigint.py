"""Allow dataset upload sizes through the full 2 GiB limit.

Revision ID: 0002_file_size_bigint
Revises: 0001_baseline
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_file_size_bigint"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "datasets",
        "file_size",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=True,
        postgresql_using="file_size::bigint",
    )


def downgrade() -> None:
    op.alter_column(
        "datasets",
        "file_size",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=True,
        postgresql_using="file_size::integer",
    )

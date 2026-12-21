"""constrain job status and progress

Revision ID: 8ab98b6c1424
Revises: e4edb0a5be09
Create Date: 2026-11-27 11:39:00.062682
"""

from alembic import op
import sqlalchemy as sa


revision = '8ab98b6c1424'
down_revision = 'e4edb0a5be09'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_jobs_status", "jobs", "status IN ('queued', 'running', 'done', 'failed')"
    )
    op.create_check_constraint("ck_jobs_progress", "jobs", "progress BETWEEN 0 AND 100")


def downgrade() -> None:
    op.drop_constraint("ck_jobs_progress", "jobs", type_="check")
    op.drop_constraint("ck_jobs_status", "jobs", type_="check")

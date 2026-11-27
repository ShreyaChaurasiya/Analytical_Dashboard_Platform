"""add job task lifecycle fields

Revision ID: e4edb0a5be09
Revises: 0004_roles_audit_refresh
Create Date: 2026-11-27 11:26:39.744351
"""

from alembic import op
import sqlalchemy as sa

revision = 'e4edb0a5be09'
down_revision = '0004_roles_audit_refresh'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Preserve existing completion timestamps and Celery task IDs.
    op.alter_column(
        "jobs", "completed_at", new_column_name="finished_at"
    )
    op.add_column("jobs", sa.Column("celery_task_id", sa.String(length=255), nullable=True))
    op.execute("UPDATE jobs SET celery_task_id = id WHERE celery_task_id IS NULL")
    op.alter_column("jobs", "celery_task_id", nullable=False)
    op.create_index("ix_jobs_celery_task_id", "jobs", ["celery_task_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_jobs_celery_task_id", table_name="jobs")
    op.drop_column("jobs", "celery_task_id")
    op.alter_column("jobs", "finished_at", new_column_name="completed_at")

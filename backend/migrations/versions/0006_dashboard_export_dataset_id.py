"""Associate dashboard exports with their source dataset when available."""

from alembic import op
import sqlalchemy as sa


revision = "0006_dashboard_export_dataset_id"
down_revision = "0005_guided_dashboard_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dashboard_exports",
        sa.Column("dataset_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_dashboard_exports_dataset_id_datasets",
        "dashboard_exports",
        "datasets",
        ["dataset_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_dashboard_exports_dataset_id",
        "dashboard_exports",
        ["dataset_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_dashboard_exports_dataset_id", table_name="dashboard_exports")
    op.drop_constraint(
        "fk_dashboard_exports_dataset_id_datasets",
        "dashboard_exports",
        type_="foreignkey",
    )
    op.drop_column("dashboard_exports", "dataset_id")

"""Add the fields used by the guided dashboard and current job API.

Revision ID: 0005_guided_dashboard_schema
Revises: 8ab98b6c1424
"""

from alembic import op
import sqlalchemy as sa


revision = "0005_guided_dashboard_schema"
down_revision = "8ab98b6c1424"
branch_labels = None
depends_on = None


def _columns(table_name: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table_name)}


def _foreign_keys(table_name: str) -> list[dict]:
    return sa.inspect(op.get_bind()).get_foreign_keys(table_name)


def _indexes(table_name: str) -> set[str]:
    return {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table_name)}


def upgrade() -> None:
    # These checks let installations that received the old startup ALTER
    # statements advance to Alembic without attempting to add the same fields.
    additions = {
        "users": [
            ("must_reset_password", sa.Boolean(), sa.text("TRUE")),
            ("temporary_password_expires_at", sa.DateTime(timezone=True), None),
            ("preferences", sa.JSON(), sa.text("'{}'")),
        ],
        "datasets": [
            ("owner_id", sa.Integer(), None),
            ("folder_id", sa.String(length=80), None),
            ("folder_name", sa.String(length=255), None),
            ("column_type_overrides", sa.JSON(), sa.text("'{}'")),
        ],
        "dataset_versions": [("missing_cells", sa.Integer(), None)],
        "jobs": [("analysis_id", sa.Integer(), None)],
    }
    for table_name, fields in additions.items():
        existing = _columns(table_name)
        for column_name, column_type, server_default in fields:
            if column_name not in existing:
                op.add_column(
                    table_name,
                    sa.Column(
                        column_name,
                        column_type,
                        nullable=column_name not in {"must_reset_password", "preferences", "column_type_overrides"},
                        server_default=server_default,
                    ),
                )

    relationships = [
        ("datasets", ["owner_id"], "users", ["id"], "CASCADE", "fk_datasets_owner_id_users"),
        ("jobs", ["analysis_id"], "analyses", ["id"], "SET NULL", "fk_jobs_analysis_id_analyses"),
    ]
    for table, local_columns, referred_table, referred_columns, ondelete, name in relationships:
        already_present = any(
            item.get("constrained_columns") == local_columns
            and item.get("referred_table") == referred_table
            for item in _foreign_keys(table)
        )
        if not already_present:
            op.create_foreign_key(
                name,
                table,
                referred_table,
                local_columns,
                referred_columns,
                ondelete=ondelete,
            )

    for table, column, name in (
        ("datasets", "owner_id", "ix_datasets_owner_id"),
        ("datasets", "folder_id", "ix_datasets_folder_id"),
    ):
        if name not in _indexes(table):
            op.create_index(name, table, [column])


def downgrade() -> None:
    # This revision adopts columns that may predate Alembic in production, so
    # downgrade intentionally preserves them and avoids deleting stored data.
    pass

"""Add token versioning and encrypt stored identity numbers.

Revision ID: 0007_auth_token_version_identity_encryption
Revises: 0006_dashboard_export_dataset_id
"""

from alembic import op
import sqlalchemy as sa

from app.core.identity_encryption import encrypt_identity_number


revision = "0007_auth_token_version_identity_encryption"
down_revision = "0006_dashboard_export_dataset_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "token_version",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.alter_column(
        "users",
        "identity_number",
        existing_type=sa.String(length=80),
        type_=sa.Text(),
        existing_nullable=True,
    )

    connection = op.get_bind()
    last_user_id = None
    while True:
        query = "SELECT id, identity_number FROM users WHERE identity_number IS NOT NULL"
        parameters = {}
        if last_user_id is not None:
            query += " AND id > :last_user_id"
            parameters["last_user_id"] = last_user_id
        query += " ORDER BY id LIMIT 500"
        identity_rows = connection.execute(sa.text(query), parameters).all()
        if not identity_rows:
            break

        updates = []
        for user_id, identity_number in identity_rows:
            updates.append(
                {
                    "id": user_id,
                    "identity_number": encrypt_identity_number(identity_number),
                }
            )
        connection.execute(
            sa.text(
                "UPDATE users SET identity_number = :identity_number WHERE id = :id"
            ),
            updates,
        )
        last_user_id = identity_rows[-1][0]


def downgrade() -> None:
    raise RuntimeError(
        "Identity-number encryption cannot be downgraded without restoring plaintext."
    )

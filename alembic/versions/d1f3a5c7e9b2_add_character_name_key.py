"""add character name key

Revision ID: d1f3a5c7e9b2
Revises: b7d2e8f1a6c4
Create Date: 2026-12-17 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1f3a5c7e9b2"
down_revision: str | Sequence[str] | None = "b7d2e8f1a6c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "Characters",
        sa.Column("name_key", sa.String(length=64), nullable=True),
    )
    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, name FROM Characters")).fetchall()
    for character_id, name in rows:
        connection.execute(
            sa.text("UPDATE Characters SET name_key = :key WHERE id = :id"),
            {"key": str(name).strip().casefold(), "id": character_id},
        )
    with op.batch_alter_table("Characters") as batch:
        batch.alter_column(
            "name_key",
            existing_type=sa.String(length=64),
            nullable=False,
        )
    op.create_index(
        op.f("ix_Characters_name_key"),
        "Characters",
        ["name_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_Characters_name_key"), table_name="Characters")
    with op.batch_alter_table("Characters") as batch:
        batch.drop_column("name_key")

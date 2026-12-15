"""add character position

Revision ID: a3b9c1d2e4f5
Revises: 7c1d2a9f4b3e
Create Date: 2026-12-15 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3b9c1d2e4f5"
down_revision: str | Sequence[str] | None = "7c1d2a9f4b3e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("Characters") as batch:
        batch.add_column(
            sa.Column(
                "position_x",
                sa.Float(),
                nullable=False,
                server_default="0",
            )
        )
        batch.add_column(
            sa.Column(
                "position_y",
                sa.Float(),
                nullable=False,
                server_default="0",
            )
        )
        batch.add_column(
            sa.Column(
                "position_z",
                sa.Float(),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("Characters") as batch:
        batch.drop_column("position_z")
        batch.drop_column("position_y")
        batch.drop_column("position_x")

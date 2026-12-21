from __future__ import annotations

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE lessons ADD COLUMN IF NOT EXISTS semester SMALLINT")


def downgrade() -> None:
    op.drop_column("lessons", "semester")

from __future__ import annotations

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE overrides ADD COLUMN IF NOT EXISTS new_classroom VARCHAR(50)"
    )


def downgrade() -> None:
    op.drop_column("overrides", "new_classroom")

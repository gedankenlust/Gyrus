"""Store a revocable browser sync code digest on the shared folder."""

import sqlalchemy as sa
from alembic import op

revision = "3e5a8e95dc97"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("collections", sa.Column("browser_sync_digest", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("collections", "browser_sync_digest")

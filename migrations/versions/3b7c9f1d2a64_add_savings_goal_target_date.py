"""Add optional target dates to savings goals."""

from alembic import op
import sqlalchemy as sa


revision = "3b7c9f1d2a64"
down_revision = "feb5074805e5"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "savings_goals",
        sa.Column("target_date", sa.Date(), nullable=True)
    )


def downgrade():
    op.drop_column("savings_goals", "target_date")

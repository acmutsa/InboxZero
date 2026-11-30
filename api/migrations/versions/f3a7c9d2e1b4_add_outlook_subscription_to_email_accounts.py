"""add outlook subscription columns to email accounts

Revision ID: f3a7c9d2e1b4
Revises: e5b81c3f7a20
Create Date: 2026-11-29 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a7c9d2e1b4'
down_revision: Union[str, Sequence[str], None] = 'e5b81c3f7a20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('email_accounts', sa.Column('outlook_subscription_id', sa.Text(), nullable=True))
    op.add_column('email_accounts', sa.Column('outlook_subscription_expires_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('email_accounts', 'outlook_subscription_expires_at')
    op.drop_column('email_accounts', 'outlook_subscription_id')

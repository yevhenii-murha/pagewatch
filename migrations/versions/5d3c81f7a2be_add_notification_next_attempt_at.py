"""add notification next_attempt_at

Revision ID: 5d3c81f7a2be
Revises: 927efb95f328
Create Date: 2026-12-19 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5d3c81f7a2be'
down_revision: Union[str, Sequence[str], None] = '927efb95f328'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # The server default also fills existing rows, so old pending ones are due at once
    op.add_column('notifications', sa.Column('next_attempt_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('notifications', 'next_attempt_at')

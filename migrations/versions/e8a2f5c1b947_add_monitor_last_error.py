"""add monitor last_error

Revision ID: e8a2f5c1b947
Revises: c4e7a90b16d3
Create Date: 2026-12-22 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e8a2f5c1b947'
down_revision: Union[str, Sequence[str], None] = 'c4e7a90b16d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('monitors', sa.Column('last_error', sa.String(length=50), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('monitors', 'last_error')

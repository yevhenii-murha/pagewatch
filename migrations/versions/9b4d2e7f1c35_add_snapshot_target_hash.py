"""add snapshot target_hash, replace JSON null ignore_patterns

Revision ID: 9b4d2e7f1c35
Revises: e8a2f5c1b947
Create Date: 2026-12-22 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9b4d2e7f1c35'
down_revision: Union[str, Sequence[str], None] = 'e8a2f5c1b947'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'snapshots', sa.Column('target_hash', sa.String(length=64), nullable=True)
    )
    # PATCH {"ignore_patterns": null} used to store a JSON null (not SQL NULL)
    op.execute(
        "UPDATE monitors SET ignore_patterns = '[]'::jsonb "
        "WHERE jsonb_typeof(ignore_patterns) = 'null'"
    )


def downgrade() -> None:
    """Downgrade schema.

    The JSON null fix is not undone: [] means the same and does not break reads.
    """
    op.drop_column('snapshots', 'target_hash')

"""spend: web searches, for the monthly free allowance

Revision ID: 3f7b2c9d4e11
Revises: 8192f240c36b
Create Date: 2026-12-23 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3f7b2c9d4e11'
down_revision: Union[str, Sequence[str], None] = '8192f240c36b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('spend', sa.Column('web_searches', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('spend', 'web_searches')

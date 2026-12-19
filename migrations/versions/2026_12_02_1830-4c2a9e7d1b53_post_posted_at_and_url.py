"""post posted at and url

Revision ID: 4c2a9e7d1b53
Revises: 8e1fde347106
Create Date: 2026-12-02 18:30:00.000000

Written by hand (Docker wasn't running for --autogenerate). A post can now be marked "posted";
posts.status is a plain string column, so the new status needs no schema change.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '4c2a9e7d1b53'
down_revision: Union[str, Sequence[str], None] = '8e1fde347106'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('posts', sa.Column('posted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('posts', sa.Column('posted_url', sa.String(length=500), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('posts', 'posted_url')
    op.drop_column('posts', 'posted_at')

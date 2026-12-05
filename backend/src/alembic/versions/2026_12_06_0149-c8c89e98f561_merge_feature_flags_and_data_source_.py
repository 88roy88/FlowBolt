"""Merge feature flags and data source migrations

Revision ID: c8c89e98f561
Revises: a1c9e5d27b3f, 3c8d1f6a2e47
Create Date: 2026-12-06 01:49:58.318785

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'c8c89e98f561'
down_revision: Union[str, Sequence[str], None] = ('a1c9e5d27b3f', '3c8d1f6a2e47')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass

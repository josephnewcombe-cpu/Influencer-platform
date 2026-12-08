"""who follows and engages, as group counts from Instagram

Revision ID: f35b9c1d4e76
Revises: e24a8b0c3d65
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'f35b9c1d4e76'
down_revision: Union[str, Sequence[str], None] = 'e24a8b0c3d65'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ig_account', sa.Column('audience', postgresql.JSONB(), server_default='{}', nullable=False))


def downgrade() -> None:
    op.drop_column('ig_account', 'audience')

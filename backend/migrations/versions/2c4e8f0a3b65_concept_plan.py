"""a making plan stored on the idea

Revision ID: 2c4e8f0a3b65
Revises: 1b3d7e9f2a54
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '2c4e8f0a3b65'
down_revision: Union[str, Sequence[str], None] = '1b3d7e9f2a54'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('concept', sa.Column('plan', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('concept', 'plan')

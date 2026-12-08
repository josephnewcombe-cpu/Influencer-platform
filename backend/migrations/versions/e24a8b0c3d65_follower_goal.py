"""the follower number a creator is aiming for

Revision ID: e24a8b0c3d65
Revises: d13f7a9e2b54
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e24a8b0c3d65'
down_revision: Union[str, Sequence[str], None] = 'd13f7a9e2b54'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('creator', sa.Column('follower_goal', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('creator', 'follower_goal')

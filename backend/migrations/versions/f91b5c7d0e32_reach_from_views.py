"""where Instagram reported no reach, let views stand in

Revision ID: f91b5c7d0e32
Revises: e80a4b6c9d21
"""
from typing import Sequence, Union

from alembic import op


revision: str = 'f91b5c7d0e32'
down_revision: Union[str, Sequence[str], None] = 'e80a4b6c9d21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE metric_snapshot SET reach = views WHERE COALESCE(reach, 0) = 0 AND COALESCE(views, 0) > 0")


def downgrade() -> None:
    pass

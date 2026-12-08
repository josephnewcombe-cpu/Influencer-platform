"""frame hashes, to spot the same footage being posted again

Revision ID: b57d1e3f6a98
Revises: a46c0d2e5f87
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b57d1e3f6a98"
down_revision: Union[str, Sequence[str], None] = "a46c0d2e5f87"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("post", sa.Column("fingerprint", postgresql.JSONB(), nullable=True))
    op.add_column("planned_post", sa.Column("fingerprint", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("planned_post", "fingerprint")
    op.drop_column("post", "fingerprint")

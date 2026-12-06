"""series: a project of ideas with its own audience, goal, mode and learnings

Every existing creator gets one series, "My first series", holding all their ideas and
playbook entries and taking over their goal and mode. The mode column leaves the creator.

Revision ID: 7a1c3e9d2b40
Revises: 0503f75c142a
Create Date: 2026-12-06 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7a1c3e9d2b40'
down_revision: Union[str, Sequence[str], None] = '0503f75c142a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'series',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('creator_id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('hypothesis_id', sa.Uuid(), nullable=True),
        sa.Column('goal', sa.Enum('grow', 'sell', 'brand', name='goal', native_enum=False, length=32), nullable=False),
        sa.Column('mode', sa.Enum('explore', 'stretch', name='mode', native_enum=False, length=32), nullable=False),
        sa.Column('status', sa.Enum('active', 'paused', 'wrapped', name='seriesstatus', native_enum=False, length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['creator_id'], ['creator.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['hypothesis_id'], ['audience_hypothesis.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.add_column('concept', sa.Column('series_id', sa.Uuid(), nullable=True))
    op.add_column('concept', sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('playbook_entry', sa.Column('series_id', sa.Uuid(), nullable=True))

    # One series per existing creator, carrying their goal and mode.
    op.execute(
        "INSERT INTO series (id, creator_id, name, goal, mode, status, created_at) "
        "SELECT gen_random_uuid(), id, 'My first series', goal, mode, 'active', created_at FROM creator"
    )
    op.execute("UPDATE concept SET series_id = s.id FROM series s WHERE s.creator_id = concept.creator_id")
    op.execute(
        "UPDATE playbook_entry SET series_id = s.id FROM series s WHERE s.creator_id = playbook_entry.creator_id"
    )

    op.alter_column('concept', 'series_id', nullable=False)
    op.create_index(op.f('ix_concept_series_id'), 'concept', ['series_id'], unique=False)
    op.create_foreign_key('concept_series_id_fkey', 'concept', 'series', ['series_id'], ['id'], ondelete='CASCADE')
    op.create_index(op.f('ix_playbook_entry_series_id'), 'playbook_entry', ['series_id'], unique=False)
    op.create_foreign_key(
        'playbook_entry_series_id_fkey', 'playbook_entry', 'series', ['series_id'], ['id'], ondelete='CASCADE'
    )
    op.drop_constraint('uq_playbook_entry_key', 'playbook_entry', type_='unique')
    op.create_unique_constraint(
        'uq_playbook_entry_key', 'playbook_entry', ['creator_id', 'series_id', 'element_type', 'key', 'outcome']
    )
    op.drop_column('creator', 'mode')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column(
        'creator',
        sa.Column(
            'mode', sa.Enum('explore', 'stretch', name='mode', native_enum=False, length=32),
            server_default='explore', nullable=False,
        ),
    )
    # A creator's mode comes back from their newest series.
    op.execute(
        "UPDATE creator SET mode = s.mode FROM (SELECT DISTINCT ON (creator_id) creator_id, mode FROM series "
        "ORDER BY creator_id, created_at DESC) s WHERE s.creator_id = creator.id"
    )
    op.alter_column('creator', 'mode', server_default=None)
    # Learnings from several series merge back into one playbook; keep the strongest of each.
    op.execute(
        "DELETE FROM playbook_entry p USING playbook_entry q WHERE p.creator_id = q.creator_id "
        "AND p.element_type = q.element_type AND p.key = q.key AND p.outcome = q.outcome "
        "AND (p.strength, p.id::text) < (q.strength, q.id::text)"
    )
    op.drop_constraint('uq_playbook_entry_key', 'playbook_entry', type_='unique')
    op.create_unique_constraint('uq_playbook_entry_key', 'playbook_entry', ['creator_id', 'element_type', 'key', 'outcome'])
    op.drop_constraint('playbook_entry_series_id_fkey', 'playbook_entry', type_='foreignkey')
    op.drop_index(op.f('ix_playbook_entry_series_id'), table_name='playbook_entry')
    op.drop_column('playbook_entry', 'series_id')
    op.drop_constraint('concept_series_id_fkey', 'concept', type_='foreignkey')
    op.drop_index(op.f('ix_concept_series_id'), table_name='concept')
    op.drop_column('concept', 'archived_at')
    op.drop_column('concept', 'series_id')
    op.drop_table('series')

"""team_join_decline, and a grace week for invite codes issued before the deploy

Revision ID: d5e3f9a2b1c4
Revises: c4d2e8f1a9b3
Create Date: 2026-12-18

Tester round 2 (2026-12-18):

* NS8: a declined person could ask to join again at once. A decline is now
  remembered, one row per (team, person), and a new request is refused for
  24 hours after it (JOIN_DECLINE_COOLDOWN_HOURS in app.py).
* Nit: codes expire 7 days after they were issued or last rotated, and the
  expiry arrived with this release, so every code older than 7 days died the
  moment it was deployed. This migration gives every code that exists when it
  runs a fresh 7 days, counted from the deploy: rotated_at is set to the
  migration time. The code itself is unchanged, so links already shared keep
  working for that week. Codes issued after the deploy are not touched.

Downgrade drops the table (any remembered declines are lost) and leaves the
invite dates as they are: putting the old dates back would expire the codes
again, which is the thing this fixes.
"""
from datetime import datetime

from alembic import op
import sqlalchemy as sa

revision = 'd5e3f9a2b1c4'
down_revision = 'c4d2e8f1a9b3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'team_join_decline',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('team_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('declined_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['team_id'], ['team.id']),
        sa.ForeignKeyConstraint(['user_id'], ['user.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('team_id', 'user_id', name='uq_team_join_decline'),
    )
    with op.batch_alter_table('team_join_decline', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_team_join_decline_team_id'), ['team_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_team_join_decline_user_id'), ['user_id'], unique=False)

    invite = sa.table('team_invite_code', sa.column('rotated_at', sa.DateTime()))
    op.execute(invite.update().values(rotated_at=datetime.utcnow()))


def downgrade():
    with op.batch_alter_table('team_join_decline', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_team_join_decline_user_id'))
        batch_op.drop_index(batch_op.f('ix_team_join_decline_team_id'))
    op.drop_table('team_join_decline')

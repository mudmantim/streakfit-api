"""team_join_request: a correct invite code into a team with a teen asks first

Revision ID: c4d2e8f1a9b3
Revises: b8e3f1c5d7a2
Create Date: 2026-12-18

Owner decision of 2026-12-18 (after tester round 1): in a team with any teen
member, or for a teen joining, a correct invite code creates a pending request
that the team's owner approves or declines. One row per (team, person); an
approval turns it into a team_membership row and a decline deletes it.

Additive: a new table, no change to existing rows. Downgrade drops it (any
pending requests are lost; nobody was a member through them yet).
"""
from alembic import op
import sqlalchemy as sa

revision = 'c4d2e8f1a9b3'
down_revision = 'b8e3f1c5d7a2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'team_join_request',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('team_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['team_id'], ['team.id']),
        sa.ForeignKeyConstraint(['user_id'], ['user.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('team_id', 'user_id', name='uq_team_join_request'),
    )
    with op.batch_alter_table('team_join_request', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_team_join_request_team_id'), ['team_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_team_join_request_user_id'), ['user_id'], unique=False)


def downgrade():
    with op.batch_alter_table('team_join_request', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_team_join_request_user_id'))
        batch_op.drop_index(batch_op.f('ix_team_join_request_team_id'))
    op.drop_table('team_join_request')

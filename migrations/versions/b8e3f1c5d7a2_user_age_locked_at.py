"""user.age_locked_at: when an account's recorded band became child

Revision ID: b8e3f1c5d7a2
Revises: a1c4e0f2b7d9
Create Date: 2026-11-17

Child-safety review L-1 (FTC COPPA FAQ H.6). Under Route A an account whose
recorded age band is child is locked (app.py _enforce_child_account_lock), and
owner decision 4 (Tim, 2026-11-17) is that such an account is deleted by the
operator after STREAKFIT_CHILD_LOCK_RETENTION_DAYS (default 30). The clock
needs a start: this column. Written in the same compare-and-set as the band
(POST /api/me/age); nothing else writes it except the locked-account sweep,
which stamps a child-band row that has none (a band written by hand) so its
clock starts instead of never.

Additive and nullable, no default: on PostgreSQL ADD COLUMN is catalog-only
(no rewrite, no scan) but needs ACCESS EXCLUSIVE on "user", so it fails fast
behind a held row lock instead of queueing every request (as d4f1b6e2a9c3).

Backfill: any child-band row that already exists gets the migration's time
(in UTC, like every timestamp the app writes),
so its window starts now rather than never. Production has none today (no
band has ever been recorded there), so this is expected to touch no row.

Downgrade drops the column; the previous code never reads it.
"""
from alembic import op
import sqlalchemy as sa

revision = 'b8e3f1c5d7a2'
down_revision = 'a1c4e0f2b7d9'
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("SET LOCAL lock_timeout = '5s'")
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.add_column(sa.Column('age_locked_at', sa.DateTime(), nullable=True))
    # UTC, as the app writes it (datetime.utcnow()), whatever the session's
    # time zone (review N-6): on PostgreSQL CURRENT_TIMESTAMP is the session's
    # local time once cast to a naive column. SQLite's is already UTC.
    now_utc = ("timezone('utc', now())" if op.get_bind().dialect.name == 'postgresql'
               else "CURRENT_TIMESTAMP")
    op.execute(sa.text(
        "UPDATE \"user\" SET age_locked_at = " + now_utc + " "
        "WHERE lower(trim(age_band)) = 'child' AND age_locked_at IS NULL"))


def downgrade():
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("SET LOCAL lock_timeout = '5s'")
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.drop_column('age_locked_at')

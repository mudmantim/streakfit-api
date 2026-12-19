"""coach break reminder remembered per account; one report per Rickie reply

Revision ID: e6f4a0b3c2d5
Revises: d5e3f9a2b1c4
Create Date: 2026-12-18

Tester round 4 (2026-12-18):

* Nit 2: the break reminder's once-an-hour limit was kept in the browser, so
  a second device (or a cleared browser) showed it again at once. It is now
  one nullable column on the account, user.coach_break_shown_at.
* R4-S4: six parallel reports of the same Rickie reply filed five
  duplicates, past the read-then-insert check. A partial unique index on
  report (reporter_user_id, subject_ref) WHERE subject_type = 'coach_reply'
  makes the database refuse the second one; the route answers it with the
  first report's receipt. Other report types are untouched.

Reports about Rickie replies exist only since 42474f9 (not yet deployed). If
a database already holds duplicates, this migration stops with a message
instead of deleting any: a report is a safety record, and choosing which
copy to drop is the operator's call.
"""
from alembic import op
import sqlalchemy as sa

revision = 'e6f4a0b3c2d5'
down_revision = 'd5e3f9a2b1c4'
branch_labels = None
depends_on = None

_WHERE = sa.text("subject_type = 'coach_reply'")


def upgrade():
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.add_column(sa.Column('coach_break_shown_at', sa.DateTime(), nullable=True))

    dupes = op.get_bind().execute(sa.text(
        "SELECT reporter_user_id, subject_ref, COUNT(*) FROM report "
        "WHERE subject_type = 'coach_reply' AND reporter_user_id IS NOT NULL "
        "GROUP BY reporter_user_id, subject_ref HAVING COUNT(*) > 1")).fetchall()
    if dupes:
        raise RuntimeError(
            f"{len(dupes)} Rickie reply(s) were reported more than once by the same "
            "person. Close or remove the extra reports by hand (they are safety "
            "records, so this migration will not choose), then run it again.")

    op.create_index('uq_report_coach_reply_per_reporter', 'report',
                    ['reporter_user_id', 'subject_ref'], unique=True,
                    postgresql_where=_WHERE, sqlite_where=_WHERE)


def downgrade():
    op.drop_index('uq_report_coach_reply_per_reporter', table_name='report')
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.drop_column('coach_break_shown_at')

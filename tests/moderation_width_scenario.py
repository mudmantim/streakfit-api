"""Operator decisions whose recorded outcome was too long for its column.

report.disposition is VARCHAR(24) on PostgreSQL. Lifting a reporting
restriction stored 28 characters, and releasing one of two holds on a message
stored 34, so both were a 500 and rolled back, every time (DB-01 and DB-02,
2026-12-24). SQLite ignores the length.

Run by tests/test_account_deletion_postgres.py as a script against a database
built by `flask db upgrade`. Prints one JSON object; exit 0 only if every
check held.
"""
import json
import os
import sys
import uuid

ADMIN = 'width-admin-secret'


def main():
    import app as A
    A.limiter.enabled = False
    A.app.config.update(TESTING=False, PROPAGATE_EXCEPTIONS=False)     # a 500 is an answer here
    os.environ['ADMIN_SECRET'] = ADMIN
    db, results = A.db, {}

    def check(name, ok, detail=''):
        results[name] = {'ok': bool(ok), 'detail': str(detail)}

    with A.app.app_context():
        client = A.app.test_client()
        people = [A.User(username=f'width_{n}_{uuid.uuid4().hex[:8]}', password_hash='x')
                  for n in ('owner', 'filer', 'author')]
        db.session.add_all(people)
        db.session.flush()
        owner, filer, author = (u.id for u in people)
        team = A.Team(name='width', created_by_user_id=owner)
        db.session.add(team)
        db.session.flush()
        team_id = team.id
        db.session.commit()

        def report(reporter, **cols):
            r = A.Report(public_id=uuid.uuid4().hex, reporter_user_id=reporter,
                         reported_user_id=author, team_id=team_id, category='child_safety', **cols)
            db.session.add(r)
            db.session.flush()
            if r.subject_ref:
                db.session.add(A.ContentRestriction(report_id=r.id, subject_type=r.subject_type,
                                                    subject_ref=r.subject_ref, reason='auto'))
            public_id = r.public_id
            db.session.commit()
            return public_id

        def act(public_id, action):
            r = client.post(f'/api/admin/reports/{public_id}/action',
                            json={'action': action, 'note': 'width'}, headers={'X-Admin-Secret': ADMIN})
            body = r.get_json(silent=True) or {}
            db.session.remove()
            return r.status_code, body.get('disposition'), body.get('content_restricted')

        for restrict, lift in (('restrict_reporting', 'lift_reporting_restriction'),
                               ('restrict_reporter', 'lift_reporter_restriction')):
            pid = report(filer, subject_type='user')
            got = act(pid, restrict), act(pid, lift)
            left = A.UserRestriction.query.filter(
                A.UserRestriction.user_id.in_([filer, author]),
                A.UserRestriction.lifted_at.is_(None)).count()
            check(f'{lift} works', [g[0] for g in got] == [200, 200] and left == 0, (got, left))

        ref = uuid.uuid4().hex
        a = report(filer, subject_type='message', subject_ref=ref)
        b = report(owner, subject_type='message', subject_ref=ref)
        first, second = act(a, 'unrestrict_content'), act(b, 'unrestrict_content')
        check('one of two holds lifted: 200, still hidden', first[0] == 200 and first[2] is True, first)
        check('both holds lifted: 200, visible', second[0] == 200 and second[2] is False, second)

    print(json.dumps(results, indent=1))
    return 0 if all(v['ok'] for v in results.values()) else 1


if __name__ == '__main__':
    sys.exit(main())

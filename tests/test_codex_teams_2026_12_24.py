# ruff: noqa: F811
"""The second review of the audit branch, 2026-12-24: teams.

Each test names the finding it reproduces and failed before its fix, unless
its docstring says otherwise. SQLite cannot show a lock wait, so the races are
staged here (the other transaction commits at the moment of the wait) and run
for real by tests/concurrency_race.py (Y8a, Y8b) and
tests/account_deletion_race.py (12a-12d), which only the CI postgres job can run.
"""
from datetime import datetime, timedelta

import pytest
import sqlalchemy

import app as appmod
from app import (
    TeamChallenge, TeamJoinRequest, TeamMembership, TeamMessage, TeamMoment, TeamPhoto, db,
)
from conftest import auth_headers
from test_audit_2026_12_22_join_requests import _decide, _is_member, _waiting
from test_audit_2026_12_22_safety import (  # noqa: F401  (fixtures)
    ADMIN, _act, _env, _latest_report, _report, _say, _uid, team,
)
from test_tester_round2_fixes import _join, teen_team  # noqa: F401


# --- DB-03: a request answered long ago could still be approved ---------------

def _answered_request(client, t, asker):
    """What the code live until this branch left behind: they asked, then
    joined directly and left, and the request is still there."""
    asked = datetime.utcnow() - timedelta(days=2)
    db.session.query(TeamJoinRequest).filter_by(user_id=asker.id).update({'created_at': asked})
    db.session.add(TeamMoment(team_id=t.id, moment_type='member_joined', subject_user_id=asker.id,
                              occurred_at=asked + timedelta(hours=1)))
    db.session.commit()


def test_db03_an_answered_request_cannot_be_approved(client, teen_team):
    t, owner = teen_team
    asker, rid = _waiting(client, t)
    _answered_request(client, t, asker)

    assert _decide(client, owner, t, rid).status_code == 404

    assert not _is_member(t, asker)
    assert db.session.query(TeamJoinRequest).count() == 0


def test_db03_asking_again_after_that_works(client, teen_team):
    """Passed before the fix too. It guards the fix: the old row is reused, so
    its date has to move or the new request would read as answered."""
    t, owner = teen_team
    asker, rid = _waiting(client, t)
    _answered_request(client, t, asker)

    assert _join(client, asker, t.id).status_code == 202

    rid = db.session.query(TeamJoinRequest).filter_by(user_id=asker.id).one().id
    assert _decide(client, owner, t, rid).status_code == 200
    assert _is_member(t, asker)


def test_db03_having_been_a_member_before_asking_does_not_matter(client, teen_team):
    """Passed before the fix too: the join must be AFTER the request."""
    t, owner = teen_team
    asker, rid = _waiting(client, t)
    db.session.add(TeamMoment(team_id=t.id, moment_type='member_joined', subject_user_id=asker.id,
                              occurred_at=datetime.utcnow() - timedelta(days=9)))
    db.session.commit()
    assert _decide(client, owner, t, rid).status_code == 200
    assert _is_member(t, asker)


# --- RACE-01: something posted after "removed" was answered --------------------

@pytest.fixture()
def while_waiting_for_the_lock(monkeypatch):
    """Commit `sql` from another connection while the request waits for a
    person's row: what waiting behind somebody else's transaction allows."""
    engines = []

    def arrange(sql, **params):
        other = sqlalchemy.create_engine(str(db.engine.url))
        engines.append(other)
        db.session.rollback()
        for name in ('_lock_user', '_lock_moderation_subjects'):
            real = getattr(appmod, name)

            def lock(*ids, _real=real):
                with other.begin() as c:
                    c.execute(sqlalchemy.text(sql), params)
                return _real(*ids)
            monkeypatch.setattr(appmod, name, lock)
    yield arrange
    for e in engines:
        e.dispose()


REMOVED = 'DELETE FROM team_membership WHERE team_id = :t AND user_id = :u'
SUSPENDED = ("INSERT INTO user_restriction (user_id, kind, created_at) "
             "VALUES (:u, 'social_suspended', CURRENT_TIMESTAMP)")
BLOCKED = 'INSERT INTO user_block (blocker_user_id, blocked_user_id, created_at) VALUES (:u, :v, CURRENT_TIMESTAMP)'


def _challenge(client, tok, tid, target=None):
    body = {'preset_key': appmod.CHALLENGE_PRESETS[0]['key']}
    if target is not None:
        body['target_user_id'] = target
    return client.post(f'/api/teams/{tid}/challenges', json=body, headers=auth_headers(tok))


@pytest.mark.parametrize('sql', [REMOVED, SUSPENDED], ids=['removed', 'suspended'])
@pytest.mark.parametrize('what', ['message', 'photo', 'challenge'])
def test_race01_nothing_lands_after_the_poster_is_out(
        client, team, while_waiting_for_the_lock, what, sql):
    from test_moderation_operations import upload
    owner, kid, adult, t = team
    params = {'u': _uid(client, adult)} | ({'t': t['id']} if sql is REMOVED else {})
    while_waiting_for_the_lock(sql, **params)

    r = {'message': lambda: _say(client, adult, t['id'], 'too late'),
         'photo': lambda: upload(client, adult, t['id'], 'too late'),
         'challenge': lambda: _challenge(client, adult, t['id'])}[what]()

    assert r.status_code == 403
    db.session.expire_all()
    assert TeamMessage.query.filter_by(sender_type='user').count() == 0
    assert (TeamPhoto.query.count(), TeamChallenge.query.count()) == (0, 0)


@pytest.mark.parametrize('sql', [REMOVED, BLOCKED], ids=['removed', 'blocked'])
def test_race01_nobody_is_challenged_after_they_are_out(
        client, team, while_waiting_for_the_lock, sql):
    owner, kid, adult, t = team
    kid_id, adult_id = _uid(client, kid), _uid(client, adult)
    while_waiting_for_the_lock(sql, u=kid_id, **({'t': t['id']} if sql is REMOVED else {'v': adult_id}))

    r = _challenge(client, adult, t['id'], target=kid_id)

    assert (r.status_code, r.get_json()) == (400, {'error': 'not_a_team_member'})
    db.session.expire_all()
    assert TeamChallenge.query.count() == 0


def test_race01_nobody_is_challenged_after_they_are_locked_as_a_child(
        client, team, while_waiting_for_the_lock, monkeypatch):
    owner, kid, adult, t = team
    kid_id = _uid(client, kid)
    db.session.query(appmod.User).update({'age_band': 'adult'})
    db.session.commit()
    monkeypatch.setenv('STREAKFIT_AGE_POLICY', 'enforce')
    while_waiting_for_the_lock("UPDATE user SET age_band = 'child' WHERE id = :u", u=kid_id)

    r = _challenge(client, adult, t['id'], target=kid_id)

    assert (r.status_code, r.get_json()) == (400, {'error': 'not_a_team_member'})
    db.session.expire_all()
    assert TeamChallenge.query.count() == 0


# --- RACE-02: an operator write locked the report before the team ---------------

@pytest.mark.parametrize('path,body', [
    ('legal-hold', {'hold': True, 'reason': 'keep'}), ('action', {'action': 'dismiss'})])
def test_race02_an_operator_write_locks_people_then_team_then_report(
        client, team, monkeypatch, path, body):
    """The order a team's deletion takes, so the two cannot deadlock. SQLite
    has no row locks: this pins the order the locks are asked for. The waits
    themselves are cases 12a-12d of tests/account_deletion_race.py."""
    owner, kid, adult, t = team
    _report(client, kid, category='spam', subject_type='user',
            reported_user_id=_uid(client, adult), team_id=t['id'])
    rep = _latest_report()
    order = []
    for name in ('_lock_moderation_subjects', '_lock_team'):
        real = getattr(appmod, name)

        def lock(*ids, _name=name, _real=real):
            order.append(_name)
            return _real(*ids)
        monkeypatch.setattr(appmod, name, lock)

    def saw(_c, _cur, statement, *_rest):
        if 'WHERE report.id = ' in statement and statement.startswith('SELECT'):
            order.append('report')      # the FOR UPDATE re-read; the first read is by public_id
    sqlalchemy.event.listen(db.engine, 'before_cursor_execute', saw)
    try:
        r = client.post(f'/api/admin/reports/{rep.public_id}/{path}', json=body, headers=ADMIN)
    finally:
        sqlalchemy.event.remove(db.engine, 'before_cursor_execute', saw)

    assert r.status_code == 200
    assert order[:3] == ['_lock_moderation_subjects', '_lock_team', 'report']


# --- PR-04: an owner whom moderation removed kept the owner's powers -----------

def test_pr04_a_removed_owner_has_no_owner_powers(client, team):
    owner, kid, adult, t = team
    tid = t['id']
    owner_id, kid_id = _uid(client, owner), _uid(client, kid)
    _report(client, kid, category='harassment', subject_type='user',
            reported_user_id=owner_id, team_id=tid)
    assert _act(client, _latest_report(), 'remove_from_team').status_code == 200
    db.session.add(TeamJoinRequest(team_id=tid, user_id=owner_id))
    db.session.commit()
    rid = TeamJoinRequest.query.one().id
    code = appmod.TeamInviteCode.query.filter_by(team_id=tid).one().code
    H = auth_headers(owner)

    answers = {
        'see who is waiting': client.get(f'/api/teams/{tid}/join-requests', headers=H),
        'approve themselves': client.post(f'/api/teams/{tid}/join-requests/{rid}',
                                          json={'decision': 'approve'}, headers=H),
        'remove the reporter': client.delete(f'/api/teams/{tid}/members/{kid_id}', headers=H),
        'hand the team over': client.post(f'/api/teams/{tid}/owner',
                                          json={'new_owner_user_id': kid_id}, headers=H),
        'get a new code': client.post(f'/api/teams/{tid}/rotate-invite', headers=H),
    }

    assert {k: (r.status_code, r.get_json()) for k, r in answers.items()} == \
        dict.fromkeys(answers, (403, {'error': 'Forbidden'}))
    db.session.expire_all()
    assert appmod.TeamInviteCode.query.filter_by(team_id=tid).one().code == code
    assert TeamMembership.query.filter_by(team_id=tid, user_id=kid_id).count() == 1
    assert TeamMembership.query.filter_by(team_id=tid, user_id=owner_id).count() == 0
    assert _say(client, owner, tid, 'I am back').status_code == 403


def test_pr04_an_owner_who_is_in_the_team_keeps_them(client, team):
    """Passed before the fix too."""
    owner, kid, adult, t = team
    H = auth_headers(owner)
    assert client.get(f"/api/teams/{t['id']}/join-requests", headers=H).status_code == 200
    assert client.post(f"/api/teams/{t['id']}/rotate-invite", headers=H).status_code == 200
    assert client.delete(f"/api/teams/{t['id']}/members/{_uid(client, adult)}",
                         headers=H).status_code == 200

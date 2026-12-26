# ruff: noqa: F811
"""Prepared, not decided by the owner yet: when moderation removes a team's
owner from the team, the longest-standing member in good standing gets it.

Before this the removed person stayed the owner on record and nobody could run
the team. Good standing is spelled out in _next_owner_after_removal.
"""
import uuid
from datetime import datetime, timedelta

import pytest

import app as appmod
from app import (
    Appeal, ModerationAction, Report, Team, TeamInviteCode, TeamMembership, User,
    UserBlock, UserRestriction, db,
)
from conftest import auth_headers, register_and_login
from test_audit_2026_12_22_safety import (  # noqa: F401  (fixtures)
    ADMIN, _act, _env, _latest_report, _report, _say, _uid,
)


@pytest.fixture()
def crew(client):
    """An owner and three members who joined in this order, all adults."""
    toks = {n: register_and_login(client, 'ho_' + n) for n in ('owner', 'first', 'second', 'third')}
    t = client.post('/api/teams', json={'name': 'Crew'},
                    headers=auth_headers(toks['owner'])).get_json()['team']
    for n in ('first', 'second', 'third'):
        assert client.post(f"/api/teams/{t['id']}/join", json={'code': t['invite_code']},
                           headers=auth_headers(toks[n])).status_code == 200
    ids = {n: _uid(client, tok) for n, tok in toks.items()}
    db.session.query(User).update({'age_band': 'adult'})
    start = datetime.utcnow() - timedelta(days=30)
    for i, n in enumerate(ids):
        db.session.query(TeamMembership).filter_by(user_id=ids[n]).update(
            {'joined_at': start + timedelta(days=i)})
    db.session.commit()
    return t['id'], toks, ids


def _remove(client, crew, who='owner', reporter='third'):
    tid, toks, ids = crew
    assert _report(client, toks[reporter], category='harassment', subject_type='user',
                   reported_user_id=ids[who], team_id=tid).status_code == 201
    r = _act(client, _latest_report(), 'remove_from_team')
    db.session.expire_all()
    return r


def _owner_of(tid):
    return db.session.get(Team, tid).created_by_user_id


def test_the_longest_standing_member_gets_the_team_and_can_run_it(client, crew):
    tid, toks, ids = crew
    old_code = TeamInviteCode.query.filter_by(team_id=tid).one().code

    r = _remove(client, crew)

    assert (r.status_code, r.get_json()['team_owner']) == (200, 'handed_over')
    assert _owner_of(tid) == ids['first']
    assert TeamMembership.query.filter_by(team_id=tid, user_id=ids['owner']).count() == 0
    assert TeamInviteCode.query.filter_by(team_id=tid).one().code != old_code
    H = auth_headers(toks['first'])
    assert client.get(f'/api/teams/{tid}/join-requests', headers=H).status_code == 200
    assert client.post(f'/api/teams/{tid}/rotate-invite', headers=H).status_code == 200
    assert client.get(f'/api/teams/{tid}/join-requests',
                      headers=auth_headers(toks['owner'])).status_code == 403
    assert _say(client, toks['second'], tid, 'still here').status_code == 201


def _suspend(tid, ids):
    db.session.add(UserRestriction(user_id=ids['first'], kind='social_suspended', reason='x'))


def _restrict_reports(tid, ids):
    db.session.add(UserRestriction(user_id=ids['first'], kind='reporting_restricted', reason='x'))


def _blocked_by_a_member(tid, ids):
    db.session.add(UserBlock(blocker_user_id=ids['third'], blocked_user_id=ids['first']))


def _removed_before(tid, ids):
    rep = Report(public_id=uuid.uuid4().hex, reporter_user_id=ids['third'], reported_user_id=ids['first'], team_id=tid,
                 category='harassment', subject_type='user', status='closed',
                 due_at=datetime.utcnow())
    db.session.add(rep)
    db.session.flush()
    db.session.add(ModerationAction(report_id=rep.id, actor='operator', action='remove_from_team',
                                    target_user_id=ids['first'], team_id=tid))


def _child_safety_report_waiting(tid, ids):
    db.session.add(Report(public_id=uuid.uuid4().hex, reporter_user_id=ids['third'], reported_user_id=ids['first'],
                          team_id=tid, category='child_safety', subject_type='user',
                          due_at=datetime.utcnow()))


def _band(value):
    def set_it(tid, ids):
        db.session.query(User).filter_by(id=ids['first']).update({'age_band': value})
    set_it.__name__ = f'age_{value}'
    return set_it


@pytest.mark.parametrize('why', [
    _suspend, _restrict_reports, _blocked_by_a_member, _removed_before,
    _child_safety_report_waiting, _band(None), _band('teen'), _band('child'),
], ids=lambda f: f.__name__)
def test_somebody_not_in_good_standing_is_passed_over(client, crew, why):
    tid, toks, ids = crew
    why(tid, ids)
    db.session.commit()
    assert _remove(client, crew).get_json()['team_owner'] == 'handed_over'
    assert _owner_of(tid) == ids['second']


@pytest.mark.parametrize('case', ['blocked_by_the_removed_owner', 'block_by_a_stranger',
                                  'restriction_lifted', 'removal_overturned', 'removed_elsewhere'])
def test_what_does_not_count_against_somebody(client, crew, case):
    tid, toks, ids = crew
    if case == 'blocked_by_the_removed_owner':
        db.session.add(UserBlock(blocker_user_id=ids['owner'], blocked_user_id=ids['first']))
    elif case == 'block_by_a_stranger':
        stranger = _uid(client, register_and_login(client, 'ho_stranger'))
        db.session.add(UserBlock(blocker_user_id=stranger, blocked_user_id=ids['first']))
    elif case == 'restriction_lifted':
        db.session.add(UserRestriction(user_id=ids['first'], kind='social_suspended', reason='x',
                                       lifted_at=datetime.utcnow()))
    else:
        _removed_before(tid, ids)
        db.session.flush()
        act = ModerationAction.query.filter_by(action='remove_from_team').one()
        if case == 'removed_elsewhere':
            other = Team(name='Other', created_by_user_id=ids['third'])
            db.session.add(other)
            db.session.flush()
            act.team_id = other.id
        else:
            db.session.add(Appeal(public_id=uuid.uuid4().hex, user_id=ids['first'], action_id=act.id, reason='no',
                                  status='closed', outcome='overturned'))
    db.session.commit()
    _remove(client, crew)
    assert _owner_of(tid) == ids['first']


def test_when_nobody_qualifies_the_team_has_no_owner_and_is_read_only(client, crew):
    tid, toks, ids = crew
    db.session.query(User).update({'age_band': None})
    db.session.commit()

    r = _remove(client, crew)

    assert (r.status_code, r.get_json()['team_owner']) == (200, 'none')
    assert _owner_of(tid) is None
    assert client.get(f'/api/teams/{tid}/messages', headers=auth_headers(toks['first'])).status_code == 200
    assert _say(client, toks['first'], tid, 'hello').status_code in (403, 409)
    assert TeamMembership.query.filter_by(team_id=tid).count() == 3


def test_an_owner_alone_in_the_team_leaves_it_ownerless(client, crew):
    tid, toks, ids = crew
    _report(client, toks['third'], category='harassment', subject_type='user',
            reported_user_id=ids['owner'], team_id=tid)
    for n in ('first', 'second', 'third'):
        assert client.post(f'/api/teams/{tid}/leave', json={},
                           headers=auth_headers(toks[n])).status_code == 200
    assert _act(client, _latest_report(), 'remove_from_team').get_json()['team_owner'] == 'none'
    db.session.expire_all()
    assert _owner_of(tid) is None


def test_removing_an_ordinary_member_changes_no_owner(client, crew):
    tid, toks, ids = crew
    assert _remove(client, crew, who='first').get_json()['team_owner'] == 'unchanged'
    assert _owner_of(tid) == ids['owner']


def test_other_actions_against_the_owner_leave_the_team_with_them(client, crew):
    tid, toks, ids = crew
    _report(client, toks['third'], category='harassment', subject_type='user',
            reported_user_id=ids['owner'], team_id=tid)
    r = _act(client, _latest_report(), 'suspend_social')
    assert (r.status_code, r.get_json()['team_owner']) == (200, 'unchanged')
    assert _owner_of(tid) == ids['owner']


def test_a_second_click_changes_nothing_more(client, crew):
    tid, toks, ids = crew
    _remove(client, crew)
    r = _act(client, _latest_report(), 'remove_from_team')
    db.session.expire_all()
    assert (r.status_code, r.get_json()['team_owner']) == (200, 'unchanged')
    assert _owner_of(tid) == ids['first']


def test_an_overturned_appeal_does_not_take_the_team_back(client, crew):
    tid, toks, ids = crew
    _remove(client, crew)
    act = ModerationAction.query.filter_by(action='remove_from_team').one()
    a = Appeal(public_id=uuid.uuid4().hex, user_id=ids['owner'], action_id=act.id, reason='please')
    db.session.add(a)
    db.session.commit()
    r = client.post(f'/api/admin/appeals/{a.public_id}/decide',
                    json={'outcome': 'overturned', 'note': 'ok'}, headers=ADMIN)
    assert r.status_code == 200, r.get_json()
    db.session.expire_all()
    assert _owner_of(tid) == ids['first']


def test_somebody_who_joins_while_it_waits_is_locked_before_getting_the_team(
        client, crew, monkeypatch):
    """The newcomer is the only adult, and was not among the people locked. It
    starts again with them locked, instead of handing them the team unlocked."""
    tid, toks, ids = crew
    new = _uid(client, register_and_login(client, 'ho_new'))
    db.session.query(User).filter(User.id != new).update({'age_band': None})
    db.session.query(User).filter_by(id=new).update({'age_band': 'adult'})
    db.session.commit()
    _report(client, toks['third'], category='harassment', subject_type='user',
            reported_user_id=ids['owner'], team_id=tid)
    locked, real = [], appmod._lock_moderation_subjects

    def lock(*people):
        alive = real(*people)
        locked.append(set(people))
        if len(locked) == 1:
            db.session.add(TeamMembership(team_id=tid, user_id=new))
            db.session.commit()
        return alive
    monkeypatch.setattr(appmod, '_lock_moderation_subjects', lock)

    assert _act(client, _latest_report(), 'remove_from_team').get_json()['team_owner'] == 'handed_over'
    db.session.expire_all()
    assert _owner_of(tid) == new
    assert [new in s for s in locked] == [False, True]

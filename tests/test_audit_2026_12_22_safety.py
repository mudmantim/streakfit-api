"""Independent audit, 2026-12-22: the child-safety findings.

Each test here failed on e012449 (the code in production that day) and names
the finding it reproduces. Nothing here calls a real provider.
"""
from datetime import datetime, timedelta

import pytest

import app as appmod
from app import (
    Appeal, ContentRestriction, ModerationAction, ModerationNotice, PhotoEvidence,
    Report, ReportEvidence, TeamInviteCode, TeamMembership, UserBlock,
    UserRestriction, db,
)
from conftest import auth_headers, register_and_login
from test_tester_round2_fixes import ADULT, TEEN, _h, _person

ADMIN = {'X-Admin-Secret': 's3cret-value'}
pytestmark = pytest.mark.usefixtures('postgres_string_lengths')


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv('ADMIN_SECRET', 's3cret-value')
    monkeypatch.setenv('STREAKFIT_EVIDENCE_KEY', Fernet.generate_key().decode())


def _uid(client, tok):
    return client.get('/api/me', headers=auth_headers(tok)).get_json()['id']


def _say(client, tok, tid, body):
    r = client.post(f'/api/teams/{tid}/messages', json={'body': body},
                    headers=auth_headers(tok))
    return r


def _thread(client, tok, tid):
    return client.get(f'/api/teams/{tid}/messages', headers=auth_headers(tok)).get_json()


def _ref(client, tok, tid, body):
    return [m for m in _thread(client, tok, tid) if m['body'] == body][0]['message_id']


def _report(client, tok, **body):
    return client.post('/api/reports', json=body, headers=auth_headers(tok))


def _block(client, tok, uid):
    return client.put(f'/api/blocks/{uid}', headers=auth_headers(tok))


def _blocks(client, tok):
    return [b['user_id'] for b in client.get('/api/blocks', headers=auth_headers(tok)).get_json()]


def _act(client, report, action, **body):
    return client.post(f'/api/admin/reports/{report.public_id}/action',
                       json={'action': action, **body}, headers=ADMIN)


def _latest_report():
    return db.session.query(Report).order_by(Report.id.desc()).first()


@pytest.fixture()
def team(client):
    """owner + kid (the victim) + adult (the offender), in one team."""
    owner = register_and_login(client, 'aud_owner')
    kid = register_and_login(client, 'aud_kid')
    adult = register_and_login(client, 'aud_adult')
    t = client.post('/api/teams', json={'name': 'Audit Team'},
                    headers=auth_headers(owner)).get_json()['team']
    for tok in (kid, adult):
        assert client.post(f"/api/teams/{t['id']}/join", json={'code': t['invite_code']},
                           headers=auth_headers(tok)).status_code == 200
    return owner, kid, adult, t


def _leave(client, tok, tid):
    r = client.post(f'/api/teams/{tid}/leave', json={}, headers=auth_headers(tok))
    assert r.status_code == 200


# --- app_part11 #1: the offender blocks the victim before they can report -----

def test_a_block_by_the_offender_cannot_stop_a_child_safety_report(client, team):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'something awful')
    ref = _ref(client, kid, t['id'], 'something awful')
    assert _block(client, adult, _uid(client, kid)).status_code == 204

    r = _report(client, kid, category='child_safety', subject_type='message', subject_ref=ref)

    assert r.status_code == 201
    rep = _latest_report()
    assert db.session.query(ReportEvidence).filter_by(
        report_id=rep.id).one().content_text == 'something awful'
    # The automatic hide ran too, so the rest of the team stops seeing it.
    assert db.session.query(ContentRestriction).filter_by(report_id=rep.id).count() == 1
    assert 'something awful' not in [m['body'] for m in _thread(client, owner, t['id'])]


def test_a_photo_can_be_reported_for_child_safety_after_the_sender_blocks(client, team):
    from test_moderation_operations import upload
    owner, kid, adult, t = team
    assert upload(client, adult, t['id'], 'look').status_code == 201
    photo = db.session.query(appmod.TeamPhoto).one().public_id
    _block(client, adult, _uid(client, kid))

    r = _report(client, kid, category='child_safety', subject_type='photo', subject_ref=photo)

    assert r.status_code == 201
    ev = db.session.query(PhotoEvidence).filter_by(report_id=_latest_report().id).one()
    assert ev.ciphertext is not None


def test_after_a_block_the_other_limits_on_reporting_still_hold(client, team):
    """Only the block stops mattering: an outsider still gets the same 404."""
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'team only')
    ref = _ref(client, kid, t['id'], 'team only')
    outsider = register_and_login(client, 'aud_outsider')
    _say(client, adult, t['id'], 'x')
    r = _report(client, outsider, category='child_safety', subject_type='message', subject_ref=ref)
    assert r.status_code == 404


# --- app_part11 #2: the offender leaves the team ------------------------------

def test_someone_who_just_left_can_still_be_blocked(client, team):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'hi')
    adult_id = _uid(client, adult)
    _leave(client, adult, t['id'])

    assert _block(client, kid, adult_id).status_code == 204

    assert _blocks(client, kid) == [adult_id]


def test_someone_who_left_without_a_word_can_still_be_blocked(client, team):
    """They posted nothing; the team's own "left" entry is what names them."""
    owner, kid, adult, t = team
    adult_id = _uid(client, adult)
    _leave(client, adult, t['id'])
    _block(client, kid, adult_id)
    assert _blocks(client, kid) == [adult_id]


def test_the_block_holds_when_they_come_back(client, team):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'before leaving')
    adult_id = _uid(client, adult)
    _leave(client, adult, t['id'])
    assert _block(client, kid, adult_id).status_code == 204
    assert client.post(f"/api/teams/{t['id']}/join", json={'code': t['invite_code']},
                       headers=auth_headers(adult)).status_code == 200
    assert _say(client, adult, t['id'], 'back again').status_code == 201
    assert 'back again' in [m['body'] for m in _thread(client, owner, t['id'])]
    assert 'back again' not in [m['body'] for m in _thread(client, kid, t['id'])]


def test_someone_who_left_can_still_be_reported_as_a_person(client, team):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'evidence please')
    adult_id = _uid(client, adult)
    _leave(client, adult, t['id'])

    r = _report(client, kid, category='child_safety', subject_type='user',
                reported_user_id=adult_id, team_id=t['id'])

    assert r.status_code == 201
    rep = _latest_report()
    assert rep.reported_user_id == adult_id
    texts = [e.content_text for e in db.session.query(ReportEvidence).filter_by(report_id=rep.id)]
    assert any('evidence please' in (x or '') for x in texts)


def test_someone_removed_by_the_owner_can_still_be_reported(client, team):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'seen by kid')
    adult_id = _uid(client, adult)
    assert client.delete(f"/api/teams/{t['id']}/members/{adult_id}",
                         headers=auth_headers(owner)).status_code == 200
    assert _report(client, kid, category='harassment', subject_type='user',
                   reported_user_id=adult_id, team_id=t['id']).status_code == 201


def test_a_stranger_or_someone_gone_before_you_joined_is_still_out_of_reach(client, team):
    """The past-member path must not turn blocks or reports into an oracle:
    it only reaches people this account could already see in the team."""
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'old news')
    adult_id = _uid(client, adult)
    _leave(client, adult, t['id'])
    late = register_and_login(client, 'aud_late')
    client.post(f"/api/teams/{t['id']}/join", json={'code': t['invite_code']},
                headers=auth_headers(late))
    stranger_id = _uid(client, register_and_login(client, 'aud_stranger'))

    for target in (adult_id, stranger_id, 987654):
        assert _block(client, late, target).status_code == 204
        r = _report(client, late, category='child_safety', subject_type='user',
                    reported_user_id=target, team_id=t['id'])
        assert (r.status_code, r.get_json()) == (403, {'error': 'Forbidden'})
    assert _blocks(client, late) == []


def test_removing_a_reported_person_who_already_left_still_changes_the_code(client, team):
    """app_part12 #5: they still know the code, so it has to stop working."""
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'bye')
    _report(client, kid, category='threats', subject_type='user',
            reported_user_id=_uid(client, adult), team_id=t['id'])
    rep = _latest_report()
    _leave(client, adult, t['id'])

    assert _act(client, rep, 'remove_from_team').status_code == 200

    assert db.session.query(TeamInviteCode).filter_by(
        team_id=t['id']).one().code != t['invite_code']
    assert client.post(f"/api/teams/{t['id']}/join", json={'code': t['invite_code']},
                       headers=auth_headers(adult)).status_code != 200
    assert db.session.query(TeamMembership).filter_by(
        team_id=t['id'], user_id=_uid(client, adult)).count() == 0


# --- app_part14 #1: urgent alerts retried late --------------------------------

@pytest.mark.parametrize('attempts', range(0, 12))
def test_an_urgent_alert_never_waits_more_than_15_minutes(client, attempts):
    n = ModerationNotice(kind='urgent_filed', attempts=attempts)
    assert appmod._notice_backoff_minutes(n) <= 15


def test_ordinary_notices_keep_their_schedule(client):
    waits = [appmod._notice_backoff_minutes(ModerationNotice(kind='report_filed', attempts=a))
             for a in range(8)]
    assert waits == [0, 1, 5, 15, 60, 240, 240, 240]


# --- app_part12 #2: a request without `hold` released the hold ----------------

def _held_report(client, team):
    owner, kid, adult, t = team
    _report(client, kid, category='threats', subject_type='user',
            reported_user_id=_uid(client, adult), team_id=t['id'])
    rep = _latest_report()
    assert client.post(f'/api/admin/reports/{rep.public_id}/legal-hold',
                       json={'hold': True, 'reason': 'preserve'}, headers=ADMIN).status_code == 200
    return rep


@pytest.mark.parametrize('kwargs', [
    {'json': {}}, {'json': {'reason': 'x'}}, {'json': {'holdd': True}},
    {'json': {'hold': None}}, {'json': {'hold': 'false'}}, {'json': {'hold': 0}},
    {'data': 'hold=true'}, {'data': '{"hold": tru', 'content_type': 'application/json'},
    {'json': [1]},
])
def test_only_an_explicit_false_releases_a_legal_hold(client, team, kwargs):
    rep = _held_report(client, team)
    r = client.post(f'/api/admin/reports/{rep.public_id}/legal-hold', headers=ADMIN, **kwargs)
    assert r.status_code == 400
    db.session.refresh(rep)
    assert (rep.legal_hold, rep.legal_hold_reason) == (True, 'preserve')
    assert db.session.query(ModerationAction).filter_by(action='legal_hold_released').count() == 0


def test_an_explicit_release_still_works(client, team):
    rep = _held_report(client, team)
    assert client.post(f'/api/admin/reports/{rep.public_id}/legal-hold',
                       json={'hold': False}, headers=ADMIN).status_code == 200
    db.session.refresh(rep)
    assert rep.legal_hold is False


def test_photo_evidence_under_legal_hold_can_be_opened_after_its_date(client, team):
    """app_part12 #6: a hold keeps the photo, so the operator can open it."""
    from test_moderation_operations import upload
    owner, kid, adult, t = team
    upload(client, adult, t['id'], 'x')
    _report(client, kid, category='child_safety', subject_type='photo',
            subject_ref=db.session.query(appmod.TeamPhoto).one().public_id)
    rep = _latest_report()
    ev = db.session.query(PhotoEvidence).one()
    ev.expires_at = datetime.utcnow() - timedelta(days=1)
    db.session.commit()
    url = f'/api/admin/reports/{rep.public_id}/photo-evidence'
    assert client.get(url, headers=ADMIN).status_code == 404   # no hold: refused

    client.post(f'/api/admin/reports/{rep.public_id}/legal-hold',
                json={'hold': True, 'reason': 'preserve'}, headers=ADMIN)

    r = client.get(url, headers=ADMIN)
    assert r.status_code == 200 and r.data[:2] == b'\xff\xd8'


# --- app_part12 #3: overturning an old appeal lifted newer restrictions -------

def _suspend_via_report(client, team):
    owner, kid, adult, t = team
    _report(client, kid, category='threats', subject_type='user',
            reported_user_id=_uid(client, adult), team_id=t['id'])
    rep = _latest_report()
    assert _act(client, rep, 'suspend_social').status_code == 200
    return rep


def _appeal(client, tok, decision_id):
    r = client.post('/api/appeals', json={'decision_id': decision_id}, headers=auth_headers(tok))
    assert r.status_code == 201
    return r.get_json()['appeal_id']


def _overturn(client, appeal_id):
    return client.post(f'/api/admin/appeals/{appeal_id}/decide',
                       json={'outcome': 'overturned'}, headers=ADMIN)


def _suspend_actions():
    return db.session.query(ModerationAction).filter_by(
        action='suspend_social').order_by(ModerationAction.id).all()


def test_overturning_an_old_appeal_leaves_a_newer_suspension(client, team):
    owner, kid, adult, t = team
    first = _suspend_via_report(client, team)
    old_appeal = _appeal(client, adult, _suspend_actions()[0].id)
    _act(client, first, 'lift_suspension')
    # The first incident was days ago; the second suspension is about a new one.
    past = datetime.utcnow() - timedelta(days=3)
    db.session.query(UserRestriction).update({'created_at': past, 'lifted_at': past + timedelta(days=1)})
    _suspend_actions()[0].created_at = past
    db.session.commit()
    _suspend_via_report(client, team)
    assert _say(client, adult, t['id'], 'nope').status_code == 403

    assert _overturn(client, old_appeal).status_code == 200

    assert _say(client, adult, t['id'], 'still nope').status_code == 403


def test_two_standing_decisions_need_both_overturned(client, team):
    owner, kid, adult, t = team
    _suspend_via_report(client, team)
    _suspend_via_report(client, team)
    a1, a2 = _suspend_actions()

    r = _overturn(client, _appeal(client, adult, a1.id))
    assert r.get_json()['still_restricted'] is True
    assert _say(client, adult, t['id'], 'one down').status_code == 403

    r = _overturn(client, _appeal(client, adult, a2.id))
    assert r.get_json()['still_restricted'] is False
    assert _say(client, adult, t['id'], 'both down').status_code == 201
    assert db.session.query(Appeal).filter_by(outcome='overturned').count() == 2


# --- app_part11 #4: a reporting restriction with an end date never ended ------

def test_a_reporting_restriction_ends_on_its_date(client, team):
    owner, kid, adult, t = team
    db.session.add(UserRestriction(user_id=_uid(client, kid), kind='reporting_restricted',
                                   expires_at=datetime.utcnow() - timedelta(minutes=1)))
    db.session.commit()
    assert _report(client, kid, category='spam', subject_type='user',
                   reported_user_id=_uid(client, adult), team_id=t['id']).status_code == 201
    assert db.session.query(UserBlock).count() == 0


# --- TEST-01: children's reports were not tested with the age policy on -------

@pytest.mark.parametrize('band', [TEEN, appmod.AGE_CHILD])
@pytest.mark.parametrize('category,subject', [
    ('child_safety', 'message'), ('child_safety', 'user'), ('threats', 'message')])
def test_test01_a_teen_and_a_locked_child_can_report_and_block(
        client, monkeypatch, band, category, subject):
    """Passed as soon as it was written: nothing tested it. It fails when
    create_report or create_block leaves _CHILD_LOCK_ALLOWED_ENDPOINTS."""
    monkeypatch.setenv('STREAKFIT_AGE_POLICY', 'enforce')
    owner, adult, kid = _person(ADULT, 'k_owner'), _person(ADULT, 'k_adult'), _person(TEEN, 'k_kid')
    tid = client.post('/api/teams', json={'name': 'K'}, headers=_h(owner)).get_json()['team']['id']
    for u in (adult, kid):
        db.session.add(TeamMembership(team_id=tid, user_id=u.id))
    db.session.commit()
    said = client.post(f'/api/teams/{tid}/messages', json={'body': 'awful'}, headers=_h(adult))
    assert said.status_code == 201
    kid.age_band = band                 # a child cannot sign up, only be recorded as one
    db.session.commit()

    about = ({'subject_ref': said.get_json()['message_id']} if subject == 'message'
             else {'reported_user_id': adult.id, 'team_id': tid})
    r = client.post('/api/reports', json={'category': category, 'subject_type': subject, **about},
                    headers=_h(kid))

    assert r.status_code == 201, r.get_json()
    assert Report.query.one().reporter_user_id == kid.id
    assert ContentRestriction.query.count() == (category == 'child_safety' and subject == 'message')
    assert client.put(f'/api/blocks/{adult.id}', headers=_h(kid)).status_code == 204
    assert [b['user_id'] for b in client.get('/api/blocks', headers=_h(kid)).get_json()] == [adult.id]


def test_test01_the_child_lock_leaves_every_safety_route_open():
    assert {'create_report', 'create_block', 'list_blocks', 'delete_block', 'create_appeal',
            'list_my_appeals', 'list_my_moderation_decisions'} \
        <= appmod._CHILD_LOCK_ALLOWED_ENDPOINTS

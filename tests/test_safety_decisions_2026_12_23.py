# ruff: noqa: F811
"""Tim's four safety decisions, 2026-12-23.

1. The person who FILED a false report can be stopped from filing more.
2. Threats and harassment sent before a block can still be reported after it.
3. Dismissing a report shows the content that report had hidden.
4. The page shows the 988 line on any Rickie failure, whoever answered.
"""
import pathlib
import re
import shutil
from datetime import datetime, timedelta

import pytest

import app as appmod
from app import (
    ContentRestriction, ModerationAction, Report, ReportEvidence, TeamMessage,
    UserBlock, UserRestriction, db,
)
from conftest import auth_headers
from test_audit_2026_12_22_client import run
from test_audit_2026_12_22_safety import (  # noqa: F401  (fixtures)
    ADMIN, _act, _block, _env, _latest_report, _ref, _report, _say, _thread,
    _uid, team,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.usefixtures('postgres_string_lengths')


def _bodies(client, tok, tid):
    return [m['body'] for m in _thread(client, tok, tid)]


def _decisions(client, tok):
    return client.get('/api/moderation/decisions', headers=auth_headers(tok)).get_json()


def _appeal(client, tok, decision_id):
    r = client.post('/api/appeals', json={'decision_id': decision_id, 'reason': 'please'},
                    headers=auth_headers(tok))
    assert r.status_code == 201
    return r.get_json()['appeal_id']


def _overturn(client, appeal_id):
    return client.post(f'/api/admin/appeals/{appeal_id}/decide',
                       json={'outcome': 'overturned'}, headers=ADMIN)


def _file(client, reporter, author, tid, body, category='spam'):
    _say(client, author, tid, body)
    r = _report(client, reporter, category=category, subject_type='message',
                subject_ref=_ref(client, reporter, tid, body))
    assert r.status_code == 201
    return _latest_report()


# --- 1. the person who filed it ----------------------------------------------

def test_the_filer_is_restricted_and_the_reported_person_is_not(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'a perfectly nice message')
    adult_id, kid_id = _uid(client, adult), _uid(client, kid)

    r = _act(client, rep, 'restrict_reporter', note='third invented report')

    assert r.status_code == 200
    assert r.get_json()['disposition'] == 'reporter_restricted'
    rows = db.session.query(UserRestriction).all()
    assert [(x.user_id, x.kind) for x in rows] == [(adult_id, 'reporting_restricted')]
    act = db.session.query(ModerationAction).filter_by(action='restrict_reporter').one()
    assert act.target_user_id == adult_id and act.note == 'third invented report'
    # They cannot file an ordinary report; the other person still can.
    _say(client, kid, t['id'], 'again')
    again = _ref(client, adult, t['id'], 'again')
    assert _report(client, adult, category='spam', subject_type='message',
                   subject_ref=again).status_code == 403
    _say(client, adult, t['id'], 'from adult')
    assert _report(client, kid, category='spam', subject_type='message',
                   subject_ref=_ref(client, kid, t['id'], 'from adult')).status_code == 201
    assert _decisions(client, kid) == [] and kid_id != adult_id


def test_a_restricted_filer_can_still_block_and_report_child_safety(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'nice')
    assert _act(client, rep, 'restrict_reporter', note='invented').status_code == 200
    _say(client, kid, t['id'], 'urgent one')
    assert _report(client, adult, category='child_safety', subject_type='message',
                   subject_ref=_ref(client, adult, t['id'], 'urgent one')).status_code == 201
    assert _block(client, adult, _uid(client, kid)).status_code == 204
    assert db.session.query(UserBlock).count() == 1


def test_restricting_the_filer_needs_a_written_reason(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'nice')
    r = _act(client, rep, 'restrict_reporter')
    assert r.status_code == 400 and r.get_json()['code'] == 'reason_required'
    assert db.session.query(UserRestriction).count() == 0
    assert db.session.get(Report, rep.id).status == 'pending'


def test_a_filer_who_deleted_their_account_cannot_be_restricted(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'nice')
    rep.reporter_user_id = None
    db.session.commit()
    assert _act(client, rep, 'restrict_reporter', note='x').status_code == 400
    assert db.session.query(UserRestriction).count() == 0


def test_a_named_target_must_be_the_filer(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'nice')
    wrong = _act(client, rep, 'restrict_reporter', note='x', target_user_id=_uid(client, kid))
    assert wrong.status_code == 400 and wrong.get_json()['code'] == 'target_mismatch'
    right = _act(client, rep, 'restrict_reporter', note='x', target_user_id=_uid(client, adult))
    assert right.status_code == 200


def test_lifting_it_lets_them_report_again(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'nice')
    _act(client, rep, 'restrict_reporter', note='invented')
    assert _act(client, rep, 'lift_reporter_restriction').status_code == 200
    _file(client, adult, kid, t['id'], 'later')


def test_the_filer_can_appeal_and_learns_nothing_about_the_report(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'nice')
    _act(client, rep, 'restrict_reporter', note='invented')
    (d,) = _decisions(client, adult)
    assert d['action'] == 'restrict_reporter' and d['appealable'] is True
    assert set(d) == {'decision_id', 'action', 'decided_at', 'appealable'}
    r = _overturn(client, _appeal(client, adult, d['decision_id']))
    assert r.status_code == 200 and r.get_json()['still_restricted'] is False
    _file(client, adult, kid, t['id'], 'later')


@pytest.mark.parametrize('first', ['restrict_reporter', 'restrict_reporting'])
def test_overturning_one_reporting_decision_leaves_the_other_standing(client, team, first):
    """Both actions make the same kind of restriction, and share one row."""
    owner, kid, adult, t = team
    by_adult = _file(client, adult, kid, t['id'], 'nice')            # adult filed
    on_adult = _file(client, kid, adult, t['id'], 'from adult')      # adult reported
    acts = [(by_adult, 'restrict_reporter'), (on_adult, 'restrict_reporting')]
    if first == 'restrict_reporting':
        acts.reverse()
    for rep, action in acts:
        assert _act(client, rep, action, note='reviewed').status_code == 200
    assert db.session.query(UserRestriction).count() == 1
    mine = [d for d in _decisions(client, adult) if d['action'] == first][0]
    r = _overturn(client, _appeal(client, adult, mine['decision_id']))
    assert r.get_json()['still_restricted'] is True
    assert db.session.query(UserRestriction).one().lifted_at is None


def test_restricting_the_filer_shows_what_their_false_report_hid(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'innocent', category='child_safety')
    assert 'innocent' not in _bodies(client, owner, t['id'])
    _act(client, rep, 'restrict_reporter', note='invented')
    assert 'innocent' in _bodies(client, owner, t['id'])


# --- 2. sent before the block ------------------------------------------------

@pytest.mark.parametrize('category', ['threats', 'harassment'])
def test_what_was_sent_before_the_block_can_be_reported(client, team, category):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'I will get you')
    ref = _ref(client, kid, t['id'], 'I will get you')
    _block(client, adult, _uid(client, kid))
    r = _report(client, kid, category=category, subject_type='message', subject_ref=ref)
    assert r.status_code == 201
    ev = db.session.query(ReportEvidence).filter_by(report_id=_latest_report().id).one()
    assert ev.content_text == 'I will get you'


def test_what_was_sent_after_the_block_is_still_out_of_reach(client, team):
    owner, kid, adult, t = team
    _block(client, adult, _uid(client, kid))
    _say(client, adult, t['id'], 'said later')
    ref = _ref(client, owner, t['id'], 'said later')
    r = _report(client, kid, category='threats', subject_type='message', subject_ref=ref)
    assert r.status_code == 404


def test_the_other_reasons_still_stop_at_a_block(client, team):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'meh')
    ref = _ref(client, kid, t['id'], 'meh')
    _block(client, adult, _uid(client, kid))
    assert _report(client, kid, category='spam', subject_type='message',
                   subject_ref=ref).status_code == 404


def test_a_person_report_keeps_the_threat_when_the_sender_blocks_and_buries_it(client, team):
    """The block hides the message, so the button on it is gone after a reload.
    Reporting the PERSON is what is left, and its copy must reach back past
    whatever they posted since."""
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'I will get you')
    _block(client, adult, _uid(client, kid))
    adult_id, later = _uid(client, adult), datetime.utcnow() + timedelta(seconds=1)
    for i in range(appmod.PERSON_REPORT_MESSAGE_LIMIT + 5):
        db.session.add(TeamMessage(team_id=t['id'], sender_user_id=adult_id, sender_type='user',
                                   body=f'filler {i}', created_at=later + timedelta(seconds=i)))
    db.session.commit()
    r = _report(client, kid, category='threats', subject_type='user',
                reported_user_id=adult_id, team_id=t['id'])
    assert r.status_code == 201
    text = db.session.query(ReportEvidence).filter_by(
        report_id=_latest_report().id).one().content_text
    assert 'I will get you' in text and 'filler' not in text


# --- 3. dismiss shows it again -----------------------------------------------

def test_dismissing_shows_the_message_again(client, team):
    owner, kid, adult, t = team
    rep = _file(client, adult, kid, t['id'], 'innocent', category='child_safety')
    assert 'innocent' not in _bodies(client, owner, t['id'])
    r = _act(client, rep, 'dismiss', note='fine')
    assert r.get_json()['disposition'] == 'dismissed'
    assert r.get_json()['content_restricted'] is False
    assert 'innocent' in _bodies(client, owner, t['id'])


def test_dismissing_one_report_keeps_another_reports_hold(client, team):
    owner, kid, adult, t = team
    _say(client, adult, t['id'], 'two saw it')
    ref = _ref(client, kid, t['id'], 'two saw it')
    reps = []
    for tok in (kid, owner):
        assert _report(client, tok, category='child_safety', subject_type='message',
                       subject_ref=ref).status_code == 201
        reps.append(_latest_report())
    r = _act(client, reps[0], 'dismiss', note='fine')
    assert r.get_json()['content_restricted'] is True
    assert 'two saw it' not in _bodies(client, owner, t['id'])
    assert _act(client, reps[1], 'dismiss').get_json()['content_restricted'] is False
    assert 'two saw it' in _bodies(client, owner, t['id'])
    assert db.session.query(ContentRestriction).filter_by(lifted_at=None).count() == 0


def test_dismissing_never_brings_back_a_photo_its_sender_deleted(client, team):
    from test_moderation_operations import upload
    owner, kid, adult, t = team
    assert upload(client, adult, t['id'], 'look').status_code == 201
    photo = db.session.query(appmod.TeamPhoto).one()
    ref = photo.public_id
    assert _report(client, kid, category='child_safety', subject_type='photo',
                   subject_ref=ref).status_code == 201
    rep = _latest_report()
    photo.deleted_at = datetime.utcnow()
    db.session.commit()
    assert _act(client, rep, 'dismiss').get_json()['content_restricted'] is False
    assert client.get(f"/api/teams/{t['id']}/photos/{ref}",
                      headers=auth_headers(owner)).status_code == 404


def test_the_operator_page_and_the_script_offer_every_action():
    html = (ROOT / 'static/admin.html').read_text()
    script = (ROOT / 'scripts/moderation_report.py').read_text()
    offered = set(re.findall(r"^\s*\['([a-z_]+)', '", html, re.M))
    listed = set(re.findall(r"'([a-z_]+)'", re.search(r"^ACTIONS = \((.*?)\)", script, re.M | re.S)[1]))
    assert set(appmod.MODERATION_ACTIONS) <= offered
    assert set(appmod.MODERATION_ACTIONS) == listed


# --- 4. the 988 line on any Rickie failure -----------------------------------

node = pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')

CHAT = """
app._askRickieAllowed = () => true; app._rickieOff = () => false;
app.openCoach({ type: 'general' });
const said = () => app._coachThread.textContent;
const count = (s) => said().split(s).length - 1;
"""


@node
@pytest.mark.parametrize('status,body', [
    (502, 'null'), (500, '{}'), (504, "{ error: 'gateway' }"), (503, '{ crisis_line: 7 }')])
def test_a_failure_from_outside_the_app_shows_988(status, body):
    run(CHAT + f"""
    app._sendCoachMessage('hello', {{ type: 'general' }}); await settle();
    await waiting('/api/coach').reply({status}, {body}); await settle();
    assert.strictEqual(count('988'), 1, said());
    """)


@node
def test_the_servers_own_line_is_not_doubled():
    run(CHAT + """
    app._sendCoachMessage('hello', { type: 'general' }); await settle();
    await waiting('/api/coach').reply(503, { crisis_line: 'SERVER LINE 988' }); await settle();
    assert.strictEqual(count('988'), 1, said());
    assert.ok(said().includes('SERVER LINE'));
    """)


@node
def test_a_good_reply_has_no_988_line_added():
    run(CHAT + """
    app._sendCoachMessage('hello', { type: 'general' }); await settle();
    await waiting('/api/coach').reply(200, { reply: 'Nice. Look at you.' }); await settle();
    assert.strictEqual(count('988'), 0, said());
    """)


def test_an_unhandled_error_in_the_coach_route_carries_the_line(app, client, team, monkeypatch):
    owner, *_ = team
    monkeypatch.setitem(app.config, 'PROPAGATE_EXCEPTIONS', False)
    monkeypatch.setattr(appmod, '_coach_precheck', lambda m: 1 / 0)
    r = client.post('/api/coach', json={'message': 'hello'}, headers=auth_headers(owner))
    assert r.status_code == 500 and '988' in r.get_json()['crisis_line']

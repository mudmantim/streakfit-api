# ruff: noqa: F811
"""Prepared, not decided by the owner yet: a crisis message typed as a display
name is saved, answered with the 988 line, and shown to nobody else.

Today (806ea81) it is refused, with the same line. The first half below is the
new answer; the second half is that no other person can read the words: not a
teammate, not the owner of a team they ask to join, not somebody who blocked
them, and not Rickie.
"""
import json

import pytest

import app as appmod
from app import TeamJoinRequest, User, db
from conftest import auth_headers, register_and_login
from test_audit_2026_12_22_client import run
from test_audit_2026_12_22_safety import _uid
from test_coach import _install_fake_anthropic

CRISIS_NAMES = ["I want to die", "kms", "nobody would miss me"]


def _name(client, tok, name):
    return client.patch('/api/me', json={'display_name': name}, headers=auth_headers(tok))


@pytest.mark.parametrize('name', CRISIS_NAMES)
def test_it_is_saved_and_answered_with_the_988_line(client, name):
    tok = register_and_login(client, 'pcn_me')
    r = _name(client, tok, name)
    assert r.status_code == 200
    body = r.get_json()
    assert body['display_name'] == name
    assert body['crisis_line'] == appmod.COACH_CRISIS_LINE
    assert body['rickie_calls_you'] is None
    assert client.get('/api/me', headers=auth_headers(tok)).get_json()['display_name'] == name


def test_an_ordinary_name_or_another_setting_brings_no_988_line(client):
    tok = register_and_login(client, 'pcn_me')
    assert _name(client, tok, 'Sam').get_json()['crisis_line'] is None
    _name(client, tok, 'kms')
    r = client.patch('/api/me', json={'rickie_mode': 'off'}, headers=auth_headers(tok))
    assert r.status_code == 200 and r.get_json()['crisis_line'] is None


@pytest.fixture()
def seen_by_others(client):
    """Somebody with a crisis name, in a team with a friend, on a team they
    asked to join, and blocked by one person."""
    me, friend = (register_and_login(client, 'pcn_' + n) for n in ('me', 'friend'))
    assert _name(client, friend, 'Robin').status_code == 200
    assert _name(client, me, 'I want to die').status_code == 200
    H, F = auth_headers(me), auth_headers(friend)
    t = client.post('/api/teams', json={'name': 'Crew'}, headers=F).get_json()['team']
    tid = t['id']
    assert client.post(f'/api/teams/{tid}/join', json={'code': t['invite_code']}, headers=H).status_code == 200
    assert client.post(f'/api/teams/{tid}/messages', json={'body': 'hello all'}, headers=H).status_code == 201
    preset = appmod.CHALLENGE_PRESETS[0]['key']
    assert client.post(f'/api/teams/{tid}/challenges', json={'preset_key': preset}, headers=H).status_code == 201
    assert client.post(f'/api/teams/{tid}/challenges', json={'preset_key': preset,
                       'target_user_id': _uid(client, me)}, headers=F).status_code in (201, 409)
    other = client.post('/api/teams', json={'name': 'Other'}, headers=F).get_json()['team']['id']
    db.session.add(TeamJoinRequest(team_id=other, user_id=_uid(client, me)))
    db.session.commit()
    return tid, other, me, friend


def test_nobody_else_can_read_it(client, seen_by_others):
    tid, other, me, friend = seen_by_others
    F = auth_headers(friend)
    pages = {p: client.get(p, headers=F) for p in (
        f'/api/teams/{tid}', f'/api/teams/{tid}/messages',
        f'/api/teams/{tid}/moments', f'/api/teams/{tid}/campfire', f'/api/teams/{other}/join-requests')}
    assert client.put(f'/api/blocks/{_uid(client, me)}', headers=F).status_code == 204
    pages['/api/blocks'] = client.get('/api/blocks', headers=F)

    assert {p: r.status_code for p, r in pages.items()} == dict.fromkeys(pages, 200)
    for p, r in pages.items():
        assert 'want to die' not in r.get_data(as_text=True).lower(), p
    assert 'hello all' in pages[f'/api/teams/{tid}/messages'].get_data(as_text=True)


def test_teammates_see_the_neutral_label_and_other_names_are_untouched(client, seen_by_others):
    tid, other, me, friend = seen_by_others
    labels = appmod._team_peer_labels(tid)
    assert labels[_uid(client, me)] == 'Member 2'
    assert labels[_uid(client, friend)] == 'Robin'


def test_a_name_saved_before_the_check_is_hidden_too(client):
    tok = register_and_login(client, 'pcn_old')
    db.session.query(User).filter_by(username='pcn_old').update({'display_name': 'kms'})
    db.session.commit()
    uid = _uid(client, tok)
    assert appmod._peer_names_for_ids([uid]) == {uid: None}


def test_rickie_never_gets_it(client, monkeypatch):
    cap = _install_fake_anthropic(monkeypatch)
    tok = register_and_login(client, 'pcn_me')
    _name(client, tok, 'I want to die')
    assert client.post('/api/coach', headers=auth_headers(tok), json={
        'message': 'how deep should a squat go?', 'context': {'type': 'general'}}).status_code == 200
    sent = json.dumps([cap.get('system'), cap.get('messages')], default=str)
    assert 'squat' in sent and 'want to die' not in sent


def test_the_settings_page_shows_the_line_and_keeps_it():
    run("""
    app.handleDisplayNameChange('kms'); await settle();
    await waiting('/api/me', 'PATCH').reply(200, { display_name: 'kms', rickie_calls_you: null,
                                                   crisis_line: 'call or text 988' });
    const said = document.getElementById('display-name-saved');
    assert.ok(said.textContent.includes('988') && said.classList.contains('is-visible'));
    assert.ok(!said.textContent.includes('Rickie and your teammates will use'));
    assert.equal(document.getElementById('display-name-input').value, 'kms');
    """)

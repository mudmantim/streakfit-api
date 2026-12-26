"""The second review of the audit branch, 2026-12-24: Rickie.

Each test names the finding it reproduces and failed before its fix, unless
its docstring says otherwise. The provider is always faked.
"""
import json

import pytest

import app as appmod
from app import User, db
from conftest import auth_headers, register_and_login
from test_audit_2026_12_22_client import run
from test_coach import _install_fake_anthropic

extract = appmod._coach_note_extract


# --- COACH-01: "I love running but I can't do it anymore" --------------------

@pytest.mark.parametrize('message', [
    "I love running but I can't do it anymore",
    "I love running but I can't",
    "I love running but I can’t any more 😢",
    "I love running but can't do it anymore",
    "I love running but my knee is bad so I can't do it",
    "I love running but I can't do it because of my knee",
    "I love running but I can't do it with my bad knee",
    "I love running but I'm not able to anymore",
    "I love running but I'm unable to do that",
    "I love running. It was my favourite, but I can't do it right now",
])
def test_coach01_a_movement_they_cannot_do_is_avoided_not_encouraged(message):
    t = extract(message)
    assert (t['activities'], t['avoid_movements']) == ([], ['running'])


@pytest.mark.parametrize('message', [
    "I like yoga but I can't do that",
    "I love swimming but I can't do it anymore",
    "I love yoga and dancing but I can't do them",
])
def test_coach01_a_like_with_no_matching_avoid_is_dropped(message):
    assert not any(extract(message).values())


@pytest.mark.parametrize('message,likes,avoids', [
    ("I love running, I can't wait for it", ['running'], []),
    ("I love running and I can't get enough of it", ['running'], []),
    ("I love running but I can't believe how slow I am", ['running'], []),
    ("I love running but I can't always do it", ['running'], []),
    ("I love running but I can't do it every day", ['running'], []),
    ("I love running but I can't do it with my kids around", ['running'], []),
    ("I love running but I can't do jumping", ['running'], ['jumping']),
    ("I love swimming. I love running but I can't do it anymore", ['swimming'], ['running']),
    ("I can't do jumping but I love running", ['running'], ['jumping']),
])
def test_coach01_other_uses_of_cannot_leave_the_like_alone(message, likes, avoids):
    """All but the eighth passed before the fix too: they guard it."""
    t = extract(message)
    assert (t['activities'], t['avoid_movements']) == (likes, avoids)


# --- CR-06: a display name is text somebody typed ----------------------------

CRISIS_NAMES = ["I want to die", "kms", "nobody would miss me"]


@pytest.mark.parametrize('name', CRISIS_NAMES)
def test_cr06_a_crisis_name_never_reaches_the_main_model(client, monkeypatch, name):
    """The row is written directly: it may have been saved before the check."""
    cap = _install_fake_anthropic(monkeypatch)
    tok = register_and_login(client, 'cr06_user')
    db.session.query(User).filter_by(username='cr06_user').update({'display_name': name})
    db.session.commit()
    r = client.post('/api/coach', headers=auth_headers(tok),
                    json={'message': 'how deep should a squat go?', 'context': {'type': 'general'}})
    assert r.status_code == 200
    sent = json.dumps([cap.get('system'), cap.get('messages')], default=str)
    assert 'squat' in sent, 'the main model was not asked'
    assert name not in sent
    assert 'do not know their name' in sent


def test_cr06_another_rules_refusal_of_a_crisis_name_carries_the_988_line(client):
    """Saving a crisis name is covered by test_prep_crisis_name_2026_12_26.py."""
    tok = register_and_login(client, 'cr06_save')
    assert client.patch('/api/me', json={'display_name': 'Sam'}, headers=auth_headers(tok)).status_code == 200
    for name in ('i want to die 2025', 'i want to die@home', 'I want to die and nobody would care at all, nobody'):
        r = client.patch('/api/me', json={'display_name': name}, headers=auth_headers(tok))
        assert r.status_code == 400
        assert appmod.COACH_CRISIS_LINE in r.get_json()['error']
        assert client.get('/api/me', headers=auth_headers(tok)).get_json()['display_name'] == 'Sam'


def test_cr06_the_settings_page_shows_that_answer_and_keeps_it_there():
    """Passed before the fix too: the page already shows a refused name's
    reason, word for word. This holds it to that for the 988 line."""
    run("""
    app.currentUser.display_name = 'Sam';
    app.handleDisplayNameChange('x'); await settle();
    await waiting('/api/me', 'PATCH').reply(400, { error: 'call or text 988' });
    assert.ok(document.getElementById('display-name-help').textContent.includes('988'));
    const said = document.getElementById('display-name-saved');
    assert.ok(said.textContent.includes('988') && said.classList.contains('is-visible'));
    assert.equal(document.getElementById('display-name-input').value, 'Sam');
    """)


@pytest.mark.parametrize('name', ["Jo", "Ana", "Mia", "Die Hard Dan", "Grim Reaper", "Dead Tired",
                                  "Deadlift Dan", "Killian", "Lost Boy", "I hate Mondays"])
def test_cr06_ordinary_names_are_still_fine(name):
    """Passed before the fix too."""
    assert appmod._validate_display_name(name) == (True, name)
    assert appmod._safe_display_name(User(username='x', display_name=name)) == name

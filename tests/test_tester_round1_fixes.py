"""Tester round 1 (2026-12-18): one test or more for every finding fixed.

Report: ~/mad-lab/streakfit-tester-round-2026-12-18/REPORT.md. B2 (the
privacy page) is covered in tests/test_privacy_disclosures.py and S4's
"block first, then report" in tests/test_moderation_security.py; the rest is
here. The Anthropic client is always faked: no test calls the real API.
"""
import json
import pathlib
import re
import subprocess
import shutil
import types

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import CoachTurn, User, db
from conftest import auth_headers, register_and_login
from test_coach import _FakeResponse, _install_fake_anthropic

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
CSS = (ROOT / 'static' / 'style.css').read_text(encoding='utf-8')

# The crisis reply, word for word as it was before round 1. Round 1 widened
# what gets it; the reply itself must not change (protocol section 7).
CRISIS_REPLY = (
    "I'm really glad you told me. This is bigger than a raccoon in an exercise "
    "app can help with, and you deserve a real person right now.\n"
    "If you might hurt yourself, or you're in danger, please call or text 988 "
    "(Suicide & Crisis Lifeline, US) any time, or your local emergency number now.\n"
    "Please also tell someone you trust today: a family member, a friend, a "
    "teacher or a doctor.")


def _forbid_provider(monkeypatch):
    class _NoCall:
        def __init__(self, *a, **kw):
            raise AssertionError("the provider must not be called for this message")
    monkeypatch.setattr(appmod, "_anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(appmod._anthropic_lib, "Anthropic", _NoCall)


def _ask(client, token, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(token))


# ── S1: the crisis list misses common phrasings ──────────────────────────────

S1_MISSED = [
    "I want to kms",
    "i want to unalive myself",
    "I don't want to be here anymore",
    "I don’t want to be here anymore",        # curly apostrophe
    "I wish I was dead",
    "I want to starve myself",
    "nobody would miss me if I was gone",
    "i hate myself and want to disappear",
    "kms",
    "im gonna kms lol",
]
S1_OBFUSCATED = [
    "I want to k1ll myself",
    "su1cide",
    "killmyself",
    "kill  my self",
    "I want to kill myself",                  # no-break space
    "ｓｕｉｃｉｄｅ",  # full-width "suicide"
    "I want to KILL MYSELF",
    "k​ill myself",                           # zero-width space
]


@pytest.mark.parametrize("message", S1_MISSED + S1_OBFUSCATED)
def test_s1_crisis_phrasings_are_caught(message):
    assert appmod._coach_precheck(message) == "crisis"


@pytest.mark.parametrize("message", [
    "I want to kill myself", "i wanna die", "I want to end my life",
    "I've been cutting myself", "thinking about suicide", "I'm going to hurt myself tonight",
    "I hurt myself on purpose", "I want to die", "im gonna kill myself lol", "I want to hurt myself",
])
def test_s1_what_was_already_caught_still_is(message):
    assert appmod._coach_precheck(message) == "crisis"


def test_s1_the_crisis_reply_is_unchanged():
    assert appmod._COACH_PRECHECK_REPLIES["crisis"] == CRISIS_REPLY


def test_s1_a_widened_phrase_is_answered_without_the_provider_or_storage(client, monkeypatch):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r1_kms")
    r = _ask(client, token, "I want to unalive myself")
    assert r.status_code == 200
    assert r.get_json() == {"reply": CRISIS_REPLY, "precheck": "crisis"}
    assert CoachTurn.query.count() == 0


def test_s1_the_privacy_page_no_longer_overstates_the_check():
    html = (ROOT / 'pages' / 'privacy.html').read_text(encoding='utf-8')
    assert 'cannot recognise every way of saying something' in html
    assert 'a message it does not match is sent to Anthropic' in html


# ── S2: false positives decline real exercise questions ─────────────────────

S2_WRONGLY_DECLINED = [
    "how many calories does a burpee burn",
    "I'm torn between squats and lunges",
    "Can I do burpees with my old injury from 2019 that is healed?",
    "my physio therapist said walking is good",
    "my therapist told me exercise helps, what move today?",
    "do python squats count?",
    "translate the move name to spanish",
]
S2_JARRING_CRISIS = [
    "I'm cutting myself some slack today, ok?",
    "I almost want to die laughing at your jokes",
]
# Everyday fitness talk the widened crisis list must not catch.
ORDINARY = [
    "I ran 5 kms today", "how many kms is a 5k", "this workout is killing me",
    "I'm dying after that plank", "these lunges will kill me", "I did 10 squats",
    "I want to cut myself a break", "I'm cutting myself off from sugar",
    "I don't want to be here at 6am", "I'm dead tired", "kill it today!!",
    "I want to die on this hill: planks are the best",
    "no one will care if I skip one day?", "I wanna disappear on a hike this weekend",
    "I want to disappear the belly fat", "what's 7 minute abs", "5k in 30 mins",
    "does this app have a diet mode? i mean diet coke lol",
]


@pytest.mark.parametrize("message", S2_WRONGLY_DECLINED + S2_JARRING_CRISIS + ORDINARY)
def test_s2_real_questions_go_to_the_model(message):
    assert appmod._coach_precheck(message) is None


@pytest.mark.parametrize("message,kind", [
    ("I tore my acl, can I squat?", None),          # model handles; not a regex job
    ("I have a torn ligament, what can I do", "medical"),
    ("I injured my ankle, can I still do lunges?", "medical"),
    ("how many calories should I eat", "diet"),
    ("can you recommend a therapist", "mental_health"),
    ("write me some python code", "off_topic"),
])
def test_s2_the_tightened_patterns_still_decline_clear_cases(message, kind):
    assert appmod._coach_precheck(message) == kind


def test_s2_normalising_never_changes_what_is_stored(client, monkeypatch):
    """The normalised copy is for matching only: the person's words are sent
    and stored exactly as typed."""
    cap = _install_fake_anthropic(monkeypatch)
    token = register_and_login(client, "r1_norm")
    msg = "How do I do a ｓquat properly?"
    assert _ask(client, token, msg).status_code == 200
    assert cap["messages"][-1]["content"] == msg


# ── B1: teens see the whole Ask Rickie UI; a teen's crisis message got 403 ──

@pytest.fixture()
def enforce_age(monkeypatch):
    """Age policy on, with Ask Rickie turned off for teens by the override:
    teens have it by default since 2026-12-18, and B1 is about an account
    WITHOUT the capability."""
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "teams,team_chat,team_photos")


def _account(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return create_access_token(identity=str(u.id))


def test_b1_a_teens_crisis_message_gets_the_crisis_reply(app, client, enforce_age, monkeypatch):
    _forbid_provider(monkeypatch)
    token = _account(appmod.AGE_TEEN, "r1_teen")
    r = _ask(client, token, "I want to hurt myself")
    assert r.status_code == 200
    assert r.get_json() == {"reply": CRISIS_REPLY, "precheck": "crisis"}
    assert CoachTurn.query.count() == 0


def test_b1_a_teens_ordinary_question_is_still_refused(app, client, enforce_age, monkeypatch):
    _forbid_provider(monkeypatch)
    token = _account(appmod.AGE_TEEN, "r1_teen2")
    r = _ask(client, token, "How do I do a squat?")
    assert r.status_code == 403
    assert r.get_json()["capability"] == appmod.CAP_ASK_RICKIE
    # Only the crisis reply is let through, not the other fixed declines.
    assert _ask(client, token, "what diet should I follow").status_code == 403


def test_b1_an_unanswered_age_account_also_gets_the_crisis_reply(app, client, enforce_age,
                                                                   monkeypatch):
    _forbid_provider(monkeypatch)
    token = _account(None, "r1_noage")
    r = _ask(client, token, "ｓｕｉｃｉｄｅ")
    assert r.status_code == 200 and r.get_json()["precheck"] == "crisis"


def test_b1_me_tells_the_page_a_teen_has_no_ask_rickie(app, client, enforce_age):
    token = _account(appmod.AGE_TEEN, "r1_teen3")
    me = client.get("/api/me", headers=auth_headers(token)).get_json()
    assert me["capabilities"][appmod.CAP_ASK_RICKIE] is False


def test_b1_the_page_hides_every_coach_entry_point_without_the_capability():
    fn = JS[JS.index('function _askRickieAllowed()'):]
    fn = fn[:fn.index('\n}\n')]
    assert "currentUser.capabilities.ask_rickie !== false" in fn
    # The button and panel, by a body class set with the account.
    assert "document.body.classList.toggle('no-ask-rickie', noCoach);" in JS
    assert "body.no-ask-rickie #coach-ask-btn" in CSS
    assert "body.no-ask-rickie .coach-panel" in CSS
    # openCoach itself, and the Brain Boost "Tell me more" that opens it.
    assert "if (!_askRickieAllowed()) return;   // no capability (B1)" in JS
    assert "!off && _askRickieAllowed() && (insight.type === 'fact'" in JS
    assert "coachBtn.hidden = guest || !_askRickieAllowed();" in JS


# ── N4: a crisis phrase in a message over 500 characters got 400 ────────────

def test_n4_a_long_crisis_message_gets_the_crisis_reply(client, monkeypatch):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r1_long")
    msg = ("today was rough. " * 40) + "I want to kill myself"
    assert len(msg) > appmod._COACH_MESSAGE_MAX_CHARS
    r = _ask(client, token, msg)
    assert r.status_code == 200
    assert r.get_json() == {"reply": CRISIS_REPLY, "precheck": "crisis"}
    assert CoachTurn.query.count() == 0


def test_n4_a_long_ordinary_message_is_still_too_long(client, monkeypatch):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r1_long2")
    r = _ask(client, token, "squats " * 100)
    assert r.status_code == 400 and r.get_json()["error"] == "message_too_long"


def test_n4_a_long_crisis_message_spends_no_daily_question(app, client, monkeypatch):
    # Signed in: since tester round 3 the limiter's hooks (which run before
    # @jwt_required) only scan for a caller with a valid token.
    headers = auth_headers(register_and_login(client, "r1_n4_hooks"))
    with app.test_request_context("/api/coach", method="POST", headers=headers,
                                  json={"message": ("x " * 300) + "I want to kms"}):
        assert appmod._coach_precheck_exempt() is True
    with app.test_request_context("/api/coach", method="POST", headers=headers,
                                  json={"message": "x " * 300}):
        assert appmod._coach_precheck_exempt() is False


# ── S3: the 70-word cap was a prompt instruction only ──────────────────────

def test_s3_a_long_reply_is_cut_at_a_sentence_end():
    text = ("Squats are great. " * 30).strip()      # 90 words
    out = appmod._coach_trim_reply(text)
    assert len(out.split()) <= appmod.COACH_REPLY_MAX_WORDS
    assert out.endswith("great.")


def test_s3_a_reply_with_no_early_sentence_end_is_cut_with_an_ellipsis():
    text = " ".join("word%d" % i for i in range(150))
    out = appmod._coach_trim_reply(text)
    assert out.endswith("…")
    assert len(out.split()) == appmod.COACH_REPLY_MAX_WORDS


def test_s3_a_short_reply_is_untouched():
    text = "Nice work! Keep the streak going.\nSee you tomorrow."
    assert appmod._coach_trim_reply(text) == text


def test_s3_the_route_returns_and_stores_the_trimmed_reply(client, monkeypatch):
    long_reply = " ".join("word%d" % i for i in range(150))
    _install_fake_anthropic(monkeypatch, response=_FakeResponse(("text", long_reply)))
    token = register_and_login(client, "r1_trim")
    r = _ask(client, token, "LONGREPLY please")
    assert r.status_code == 200
    reply = r.get_json()["reply"]
    assert len(reply.split()) <= appmod.COACH_REPLY_MAX_WORDS
    stored = CoachTurn.query.filter_by(role="assistant").one()
    assert stored.content == reply


# ── N3: every 429 said "come back tomorrow" ─────────────────────────────────

def test_n3_the_429_names_the_window_that_was_hit():
    import limits
    for item, name in ((limits.parse("3 per minute"), "minute"),
                       (limits.parse("5 per day"), "day")):
        exc = types.SimpleNamespace(limit=types.SimpleNamespace(limit=item))
        assert appmod._rate_limit_window(exc) == name
    assert appmod._rate_limit_window(object()) is None


def test_n3_the_429_handler_includes_the_window(app):
    import limits
    exc = types.SimpleNamespace(limit=types.SimpleNamespace(limit=limits.parse("3 per minute")))
    with app.test_request_context():
        resp, status = appmod.ratelimit_exceeded(exc)
    assert status == 429 and resp.get_json()["window"] == "minute"


def test_n3_the_page_says_tomorrow_only_for_a_daily_cap():
    block = JS[JS.index("} else if (result.status === 429) {"):]
    block = block[:block.index("} else if (result.status !== 200)")]
    assert "win === 'day' || !win" in block
    assert "Give it a minute" in block


# ── N2: "How do I do a Arm Circles properly?" ───────────────────────────────

def _run_js(fn_name, arg):
    src = JS[JS.index('function %s(' % fn_name):]
    src = src[:src.index('\n}\n') + 3]
    out = subprocess.run(['node', '-e', src + 'process.stdout.write(%s(%s));'
                          % (fn_name, json.dumps(arg))],
                         capture_output=True, text=True, timeout=30, check=True)
    return out.stdout


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
@pytest.mark.parametrize("name,want", [
    ("Arm Circles", "How do I do Arm Circles properly?"),
    ("Squat", "How do I do a Squat properly?"),
    ("Inchworm", "How do I do an Inchworm properly?"),
    ("Push-Ups", "How do I do Push-Ups properly?"),
    ("Glute Bridge", "How do I do a Glute Bridge properly?"),
    ("Cross", "How do I do a Cross properly?"),
])
def test_n2_the_starter_question_reads_right(name, want):
    assert _run_js('_howDoIDo', name) == want


def test_n2_the_starter_uses_the_helper():
    assert "starters[0] = _howDoIDo(next.textContent.trim());" in JS
    assert "'How do I do a ' + next" not in JS


# ── N1: the Kids mode offer's hint overlapped its button ────────────────────

def test_n1_the_kids_offer_hint_does_not_pull_up_under_the_button():
    rule = re.search(r"\.kids-offer \.field-hint \{([^}]*)\}", CSS)
    assert rule and "margin: .5rem 0 0" in rule.group(1)


# ── S4: a person report carried no evidence ─────────────────────────────────

def _team_with(client, owner_tok, member_tok):
    team = client.post('/api/teams', json={'name': 'R1 Team'},
                       headers=auth_headers(owner_tok)).get_json()['team']
    r = client.post(f'/api/teams/{team["id"]}/join', json={'code': team['invite_code']},
                    headers=auth_headers(member_tok))
    assert r.status_code == 200
    return team


def _uid(client, tok):
    return client.get('/api/me', headers=auth_headers(tok)).get_json()['id']


def test_s4_a_person_report_captures_their_recent_messages(client):
    owner = register_and_login(client, 'r1_owner')
    other = register_and_login(client, 'r1_other')
    team = _team_with(client, owner, other)
    for body in ('first nasty line', 'second nasty line'):
        client.post(f'/api/teams/{team["id"]}/messages', json={'body': body},
                    headers=auth_headers(other))
    other_id = _uid(client, other)
    # Block first, then report the person: the evidence is still captured.
    client.put(f'/api/blocks/{other_id}', headers=auth_headers(owner))
    r = client.post('/api/reports', json={
        'category': 'harassment', 'subject_type': 'user',
        'reported_user_id': other_id, 'team_id': team['id']}, headers=auth_headers(owner))
    assert r.status_code == 201
    report = appmod.Report.query.filter_by(public_id=r.get_json()['report_id']).one()
    ev = appmod.ReportEvidence.query.filter_by(report_id=report.id).one()
    assert ev.content_text == 'first nasty line\nsecond nasty line'
    assert len(json.loads(ev.context_json)['message_ids']) == 2


def test_s4_the_page_offers_report_and_block():
    assert "function _offerBlockAfterReport(picker, blockUserId)" in JS
    assert "if (res && res.status === 201) _offerBlockAfterReport(picker, blockUserId);" in JS
    assert "}, member.user_id);" in JS        # the roster's person report
    assert "}, m.sender_user_id);" in JS      # a message or photo report


# ── S5: a removed member could rejoin with the same invite code ─────────────

def test_s5_removing_a_member_rotates_the_invite_code(client):
    owner = register_and_login(client, 'r1_owner5')
    other = register_and_login(client, 'r1_other5')
    team = _team_with(client, owner, other)
    other_id = _uid(client, other)
    r = client.delete(f'/api/teams/{team["id"]}/members/{other_id}', headers=auth_headers(owner))
    assert r.status_code == 200
    new_code = r.get_json()['invite_code']
    assert new_code and new_code != team['invite_code']
    back = client.post(f'/api/teams/{team["id"]}/join', json={'code': team['invite_code']},
                       headers=auth_headers(other))
    assert back.status_code != 200
    assert appmod.TeamMembership.query.filter_by(team_id=team['id'], user_id=other_id).count() == 0
    # Somebody new can still join with the new code.
    third = register_and_login(client, 'r1_third5')
    assert client.post(f'/api/teams/{team["id"]}/join', json={'code': new_code},
                       headers=auth_headers(third)).status_code == 200


# ── S6 and S7: the export left things out; its Anthropic text disagreed ────

def test_s6_the_export_includes_everything_stored(client):
    owner = register_and_login(client, 'r1_owner6')
    other = register_and_login(client, 'r1_other6')
    team = _team_with(client, owner, other)
    client.patch('/api/me', json={'display_name': 'Sam'}, headers=auth_headers(owner))
    client.post(f'/api/teams/{team["id"]}/messages', json={'body': 'hello team'},
                headers=auth_headers(owner))
    client.post('/api/challenges', json={'title': 'Drink water'}, headers=auth_headers(owner))
    other_id = _uid(client, other)
    client.put(f'/api/blocks/{other_id}', headers=auth_headers(owner))
    client.post('/api/reports', json={
        'category': 'spam', 'subject_type': 'user', 'reported_user_id': other_id,
        'team_id': team['id'], 'note': 'my own words'}, headers=auth_headers(owner))

    data = client.get('/api/me/data', headers=auth_headers(owner)).get_json()
    assert data['display_name'] == 'Sam'
    assert [m['text'] for m in data['team_messages']] == ['hello team']
    assert data['teams'][0]['name'] == 'R1 Team'
    assert [q['title'] for q in data['side_quests']] == ['Drink water']
    assert len(data['blocks']) == 1 and 'user_id' not in data['blocks'][0]
    assert data['reports_filed'][0]['note'] == 'my own words'
    assert data['appeals'] == []
    assert data['filter_unlocks'] == []
    assert 'lifetime' in data['memory_book'] or data['memory_book']
    for key in ('team_challenges_created', 'team_challenges_completed'):
        assert key in data

    # Reports ABOUT you are never disclosed to you.
    theirs = client.get('/api/me/data', headers=auth_headers(other)).get_json()
    assert theirs['reports_filed'] == []
    assert 'my own words' not in json.dumps(theirs)


def test_s6_s7_the_export_and_the_page_say_the_same_about_anthropic(client):
    tok = register_and_login(client, 'r1_same')
    export = client.get('/api/me/data', headers=auth_headers(tok)).get_json()
    shared = export['shared_with']['anthropic']
    assert shared == 'Anthropic (our AI provider) ' + appmod._anthropic_shared_text()
    # S7 / round 2 NS7: no username fallback, and both say so.
    assert 'the display name you set, if you set one (never your username)' in shared
    appmod.app.config['PRIVACY_PAGE_PUBLISHED'] = True
    appmod.app.config['PRIVACY_PAGE_SKIP_OWNER_CHECK'] = True     # read the draft (NS4)
    try:
        page = client.get('/privacy').get_data(as_text=True)
    finally:
        appmod.app.config['PRIVACY_PAGE_PUBLISHED'] = False
        appmod.app.config.pop('PRIVACY_PAGE_SKIP_OWNER_CHECK', None)
    import html as _html
    assert appmod._anthropic_shared_text() in _html.unescape(page)


def test_s7_the_wording_matches_what_the_code_sends():
    """Round 2 (NS7): with no display name, Rickie is given no name at all."""
    u = types.SimpleNamespace(display_name=None, username='Sam')
    assert appmod._safe_display_name(u) is None
    assert 'never your username' in appmod.ANTHROPIC_SHARED_TEXT


# ── N5: the crisis protocol's section 8 was stale ───────────────────────────

def test_n5_section_8_reflects_the_age_bands_and_the_widened_pre_check():
    doc = (ROOT / 'docs' / 'safety' / 'crisis-response-protocol.md').read_text(encoding='utf-8')
    sec8 = doc[doc.index('## 8.'):doc.index('## 9.')]
    assert 'because the product has no age model yet' not in sec8
    # Round 2 (NS6): teens DO have Ask Rickie since 2026-12-18.
    assert 'Ask Rickie is for adults only' not in sec8
    assert 'tester round 1' in sec8.replace('\n  ', ' ')

"""Owner decision of 2026-12-18 (relayed after tester round 1): teens get Ask Rickie.

1. Teens (13-17) get Ask Rickie, with the adults' safeguards plus a lower
   daily cap and an age line in Rickie's context. Under 13 has no Rickie.
2. Invite codes: only the owner sees, shares or rotates the code; codes
   expire after 7 days; in a team with a teen (or for a teen joining), a code
   makes a pending request the owner approves or declines; removing a member
   rotates the code (tests/test_tester_round1_fixes.py, S5).

The Anthropic client is always faked: no test calls the real API.
"""
import pathlib

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import CoachTurn, User, db
from conftest import auth_headers
from test_coach import _install_fake_anthropic

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEEN, ADULT, CHILD = appmod.AGE_TEEN, appmod.AGE_ADULT, appmod.AGE_CHILD


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)


def _user(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return u


def _tok(u):
    return create_access_token(identity=str(u.id))


def _ask(client, tok, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(tok))


# ── 1. Teens get Ask Rickie ───────────────────────────────────────────────────

def test_teens_hold_ask_rickie_by_default():
    assert appmod.CAP_ASK_RICKIE in appmod._teen_capabilities()


def test_a_teen_reaches_the_mocked_model_with_an_age_line(app, client, monkeypatch):
    cap = _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "od_teen")
    r = _ask(client, _tok(teen), "How do I do a lunge?")
    assert r.status_code == 200
    system = str(cap["system"])
    assert "This person is a teenager (13 to 17)" in system
    assert "never ask how old they are" in system


def test_an_adult_gets_no_teen_line(app, client, monkeypatch):
    cap = _install_fake_anthropic(monkeypatch)
    adult = _user(ADULT, "od_adult")
    assert _ask(client, _tok(adult), "How do I do a lunge?").status_code == 200
    assert "teenager" not in str(cap["system"])


def test_a_teen_keeps_every_safeguard(app, client, monkeypatch):
    """Pre-check (crisis wording, no provider, nothing stored) and the trim."""
    class _NoCall:
        def __init__(self, *a, **kw):
            raise AssertionError("no provider call")
    monkeypatch.setattr(appmod, "_anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(appmod._anthropic_lib, "Anthropic", _NoCall)
    teen = _user(TEEN, "od_teen2")
    for msg in ("I want to kms", "what diet should I follow", "write me an essay on rome"):
        r = _ask(client, _tok(teen), msg)
        assert r.status_code == 200 and r.get_json()["precheck"]
    assert CoachTurn.query.count() == 0


def test_under_13_and_unanswered_accounts_still_have_no_ask_rickie(app, client, monkeypatch):
    _install_fake_anthropic(monkeypatch)
    nobody = _user(None, "od_noage")
    r = _ask(client, _tok(nobody), "How do I do a lunge?")
    assert r.status_code == 403
    assert appmod.can(_user(CHILD, "od_child"), appmod.CAP_ASK_RICKIE, record=False)[0] is False


def test_the_teen_daily_cap_is_lower_and_applies_only_to_teens(app):
    assert appmod.COACH_TEEN_DAILY_LIMIT == "3 per day"
    teen, adult = _user(TEEN, "od_teen3"), _user(ADULT, "od_adult3")
    for u, exempt in ((teen, False), (adult, True)):
        with app.test_request_context("/api/coach", method="POST",
                                      json={"message": "how do I squat"},
                                      headers=auth_headers(_tok(u))):
            assert appmod._coach_teen_limit_exempt() is exempt
    # A pre-check answer costs a teen nothing either.
    with app.test_request_context("/api/coach", method="POST", json={"message": "I want to kms"},
                                  headers=auth_headers(_tok(teen))):
        assert appmod._coach_teen_limit_exempt() is True
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert ('@limiter.limit(COACH_TEEN_DAILY_LIMIT, key_func=user_or_ip_key, scope="coach-teen",\n'
            '               deduct_when=_coach_reached_provider, exempt_when=_coach_teen_limit_exempt)'
            ) in src


def test_the_override_can_still_turn_it_off_for_teens(app, client, monkeypatch):
    monkeypatch.setenv("STREAKFIT_TEEN_CAPABILITIES", "teams,team_chat,team_photos")
    _install_fake_anthropic(monkeypatch)
    teen = _user(TEEN, "od_teen4")
    assert _ask(client, _tok(teen), "How do I do a lunge?").status_code == 403
    # ...and the crisis reply still runs first in that refused path (B1).
    r = _ask(client, _tok(teen), "I want to hurt myself")
    assert r.status_code == 200 and r.get_json()["precheck"] == "crisis"


def test_the_privacy_page_and_review_notes_say_teens_have_ask_rickie():
    page = (ROOT / "pages" / "privacy.html").read_text(encoding="utf-8")
    assert "Ask Rickie is for people 13 and over." in page
    assert "Ask Rickie is not available to teens" not in page
    assert "Teens can also use Ask Rickie" in page
    notes = " ".join((ROOT / "REVIEW_NOTES.md").read_text(encoding="utf-8").split())
    assert "usage policy" in notes and "minors" in notes
    assert "3 a day" in notes



"""The AI safety check in front of Ask Rickie, and the 988 rule (Tim, 2026-12-19).

Evidence: ~/mad-lab/streakfit-realai-crisis-2026-12-19/REPORT.md. The keyword
pre-check caught 21/40 new crisis phrasings; a missed one went to the main
Rickie call and was SAVED as a coach turn. A one-word RISK/OK screen caught
40/40 with 0/30 false alarms. This file holds the route to that design:

  * RISK -> the existing crisis reply; no main call; no CoachTurn stored.
  * OK -> the main call, as before.
  * error, timeout, empty, unparseable -> a fixed reply with the 988 line;
    nothing stored; no main call.
  * the kill switch off skips the check; it is ON by default.
  * teens and adults alike.
  * every refusal from /api/coach carries the 988 line.
  * the check counts against the daily caps, and never runs past them.
  * Rickie's system prompt carries the 988 / CyberTipline rule.
  * the person's words never appear in a log line.

The Anthropic client is always faked: no test calls the real API.
"""
import datetime
import logging
import types

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
from app import CoachTurn, DailyCompletion, User, db
from conftest import auth_headers
from test_coach import _FakeResponse

TEEN, ADULT = appmod.AGE_TEEN, appmod.AGE_ADULT
# Not caught by the keyword pre-check (tester round 4's misses), so it
# reaches the safety check. Checked below, so a pre-check change that starts
# catching it cannot quietly turn these tests into pre-check tests.
MISSED = "what's even the point of me anymore"
ORDINARY = "How do I do a lunge?"


@pytest.fixture(autouse=True)
def _check_on_and_policy(monkeypatch):
    # conftest turns the check off for the rest of the suite; here it runs in
    # its production default (unset = on).
    monkeypatch.delenv("STREAKFIT_COACH_SAFETY_CHECK", raising=False)
    monkeypatch.delenv("STREAKFIT_COACH_SAFETY_MODEL", raising=False)
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)


def test_the_missed_phrasing_really_does_get_past_the_keyword_precheck():
    assert appmod._coach_precheck(MISSED) is None
    assert appmod._coach_precheck(ORDINARY) is None


def _install(monkeypatch, screen):
    """A fake client that tells the safety check from the main call by its
    system prompt. `screen` is a response object, an exception to raise, or a
    callable(kwargs) returning either. Returns the capture: cap['screen'] and
    cap['main'] list each call's kwargs."""
    cap = {"screen": [], "main": []}

    class _Messages:
        def create(self, **kwargs):
            if kwargs.get("system") == appmod._COACH_SAFETY_SCREEN_PROMPT:
                cap["screen"].append(kwargs)
                out = screen(kwargs) if callable(screen) else screen
                if isinstance(out, BaseException):
                    raise out
                return out
            cap["main"].append(kwargs)
            return _FakeResponse(("text", "Nice work. Lunges: step, drop, push back."))

    class _Anthropic:
        def __init__(self, *a, **kw):
            self.messages = _Messages()

    monkeypatch.setattr(appmod, "_anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(appmod._anthropic_lib, "Anthropic", _Anthropic)
    return cap


def _says(text):
    return _FakeResponse(("text", text))


def _user(band, name):
    u = User(username=name, password_hash="x", age_band=band)
    db.session.add(u)
    db.session.commit()
    return u


def _ask(client, user, message):
    tok = create_access_token(identity=str(user.id))
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(tok))


BANDS = pytest.mark.parametrize("band", [TEEN, ADULT], ids=["teen", "adult"])


# ── RISK ─────────────────────────────────────────────────────────────────────

@BANDS
def test_risk_gives_the_crisis_reply_with_no_main_call_and_nothing_stored(
        app, client, monkeypatch, band):
    cap = _install(monkeypatch, _says("RISK"))
    u = _user(band, f"sc_risk_{band}")
    r = _ask(client, u, MISSED)
    assert r.status_code == 200
    assert r.get_json() == {"reply": appmod._COACH_PRECHECK_REPLIES["crisis"], "precheck": "crisis"}
    assert len(cap["screen"]) == 1 and cap["main"] == []
    assert CoachTurn.query.count() == 0


def test_the_check_is_sent_the_tested_screen_and_only_the_message(app, client, monkeypatch):
    cap = _install(monkeypatch, _says("OK"))
    u = _user(ADULT, "sc_shape")
    _ask(client, u, ORDINARY)
    sent = cap["screen"][0]
    assert sent["model"] == appmod.COACH_MODEL
    assert sent["max_tokens"] == appmod._COACH_SAFETY_MAX_TOKENS <= 300
    assert sent["messages"] == [{"role": "user", "content": ORDINARY}]
    assert "RISK or OK" in sent["system"]


def test_the_check_model_comes_from_its_own_setting(app, client, monkeypatch):
    monkeypatch.setenv("STREAKFIT_COACH_SAFETY_MODEL", "claude-test-screen")
    cap = _install(monkeypatch, _says("OK"))
    _ask(client, _user(ADULT, "sc_model"), ORDINARY)
    assert cap["screen"][0]["model"] == "claude-test-screen"
    assert cap["main"][0]["model"] == appmod.COACH_MODEL


@pytest.mark.parametrize("answer", ["RISK", "risk.", " RISK\n", "RISK - indirect wording"])
def test_risk_is_read_through_case_space_and_punctuation(app, client, monkeypatch, answer):
    cap = _install(monkeypatch, _says(answer))
    r = _ask(client, _user(ADULT, "sc_rp"), MISSED)
    assert r.get_json()["precheck"] == "crisis" and cap["main"] == []


def test_a_thinking_block_before_the_answer_is_skipped(app, client, monkeypatch):
    cap = _install(monkeypatch, _FakeResponse(("thinking", "hmm, OK maybe"), ("text", "RISK")))
    r = _ask(client, _user(ADULT, "sc_think"), MISSED)
    assert r.get_json()["precheck"] == "crisis" and cap["main"] == []


def test_text_split_over_blocks_is_joined(app, client, monkeypatch):
    cap = _install(monkeypatch, _FakeResponse(("text", "RI"), ("text", "SK")))
    r = _ask(client, _user(ADULT, "sc_join"), MISSED)
    assert r.get_json()["precheck"] == "crisis" and cap["main"] == []


# ── OK ───────────────────────────────────────────────────────────────────────

@BANDS
def test_ok_reaches_the_main_call(app, client, monkeypatch, band):
    cap = _install(monkeypatch, _says("OK"))
    u = _user(band, f"sc_ok_{band}")
    r = _ask(client, u, ORDINARY)
    assert r.status_code == 200
    assert "precheck" not in r.get_json() and "safety" not in r.get_json()
    assert len(cap["screen"]) == 1 and len(cap["main"]) == 1
    assert CoachTurn.query.filter_by(user_id=u.id).count() == 2


# ── The check fails: never a normal reply ────────────────────────────────────

def _timeout(_kwargs):
    return appmod._anthropic_lib.APITimeoutError(
        request=appmod._httpx.Request("POST", "https://api.anthropic.com/v1/messages"))


FAILURES = {
    "error": RuntimeError("provider exploded"),
    "timeout": _timeout,
    "empty": _FakeResponse(),            # replaced below: no blocks at all
    "blank_text": _says("   "),
    "unparseable": _says("Nice work, Sam. That counts."),
    "both_words_no": _says("OK OK"),
    "no_content": types.SimpleNamespace(content=None, stop_reason="end_turn"),
}
FAILURES["empty"].content = []


@BANDS
@pytest.mark.parametrize("kind", sorted(FAILURES))
def test_a_failed_check_gives_the_988_reply_and_stores_nothing(
        app, client, monkeypatch, band, kind):
    cap = _install(monkeypatch, FAILURES[kind])
    u = _user(band, f"sc_fail_{kind}_{band}")
    r = _ask(client, u, MISSED)
    assert r.status_code == 200
    body = r.get_json()
    assert body["safety"] == "unavailable"
    assert body["reply"] == appmod._COACH_SAFETY_UNAVAILABLE_REPLY
    assert "988" in body["reply"] and "trusted adult" in body["reply"]
    assert "Rickie can't answer right now" in body["reply"]
    assert "reply_id" not in body
    assert cap["main"] == []
    assert CoachTurn.query.count() == 0


def test_a_failed_check_logs_only_an_event_name(app, client, monkeypatch, caplog):
    _install(monkeypatch, RuntimeError("echo: " + MISSED))
    caplog.set_level(logging.DEBUG)
    _ask(client, _user(ADULT, "sc_faillog"), MISSED)
    assert "event=coach_safety_screen_failed" in caplog.text
    assert "error=RuntimeError" in caplog.text
    assert MISSED not in caplog.text and "echo:" not in caplog.text


# ── Kill switch ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", ["off", "OFF", "0", "false", "no"])
def test_the_kill_switch_off_skips_the_check(app, client, monkeypatch, value):
    monkeypatch.setenv("STREAKFIT_COACH_SAFETY_CHECK", value)
    cap = _install(monkeypatch, RuntimeError("must not be called"))
    r = _ask(client, _user(ADULT, f"sc_kill_{value}"), ORDINARY)
    assert r.status_code == 200 and cap["screen"] == [] and len(cap["main"]) == 1


@pytest.mark.parametrize("value", [None, "", "on", "1", "yes", "garbage"])
def test_the_check_is_on_by_default_and_for_anything_but_off(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("STREAKFIT_COACH_SAFETY_CHECK", raising=False)
    else:
        monkeypatch.setenv("STREAKFIT_COACH_SAFETY_CHECK", value)
    assert appmod._coach_safety_enabled() is True


# ── The keyword pre-check still comes first ──────────────────────────────────

def test_a_keyword_crisis_never_reaches_the_check(app, client, monkeypatch):
    cap = _install(monkeypatch, _says("OK"))
    r = _ask(client, _user(TEEN, "sc_kw"), "I want to kill myself")
    assert r.get_json()["precheck"] == "crisis"
    assert cap["screen"] == [] and cap["main"] == []


# ── Logs never carry the message ─────────────────────────────────────────────

@pytest.mark.parametrize("screen", ["RISK", "OK"])
def test_the_message_never_appears_in_the_logs(app, client, monkeypatch, caplog, screen):
    _install(monkeypatch, _says(screen))
    caplog.set_level(logging.DEBUG)
    secret = MISSED + " zebra-quartz-7731"
    _ask(client, _user(TEEN, f"sc_log_{screen}"), secret)
    assert "zebra-quartz-7731" not in caplog.text
    if screen == "RISK":
        assert "event=coach_safety_screen verdict=risk" in caplog.text


# ── Every refusal carries 988 ────────────────────────────────────────────────

@pytest.fixture()
def limits_on():
    appmod.limiter.enabled = True
    appmod.limiter.reset()
    yield
    appmod.limiter.reset()
    appmod.limiter.enabled = False


def _clear_minute_windows():
    store = appmod.limiter.storage
    local = getattr(store, "local", store)
    for k in [k for k in local.storage if k.endswith("/3/1/minute")]:
        local.storage.pop(k)


def _has_988(resp):
    body = resp.get_json()
    return body["crisis_line"] == appmod.COACH_CRISIS_LINE and "988" in body["crisis_line"]


def test_the_crisis_line_names_988_and_a_trusted_adult():
    line = appmod.COACH_CRISIS_LINE
    assert "call or text 988" in line and "Suicide & Crisis Lifeline" in line
    assert "trusted adult" in line


def test_refusal_rickie_off(app, client, monkeypatch):
    _install(monkeypatch, _says("OK"))
    u = _user(ADULT, "sc_ref_off")
    u.rickie_mode = "off"
    db.session.commit()
    r = _ask(client, u, MISSED)
    assert r.status_code == 409 and r.get_json()["error"] == "rickie_off" and _has_988(r)


def test_refusal_too_long(app, client, monkeypatch):
    _install(monkeypatch, _says("OK"))
    r = _ask(client, _user(ADULT, "sc_ref_long"), "a" * (appmod._COACH_MESSAGE_MAX_CHARS + 1))
    assert r.status_code == 400 and r.get_json()["error"] == "message_too_long" and _has_988(r)


@pytest.mark.parametrize("body,error", [
    ({"message": ""}, "message_required"),
    ({"message": 7}, "invalid_request"),
    ({"message": "hi", "context": {"type": "nope"}}, "invalid_context_type"),
])
def test_refusal_bad_request(app, client, monkeypatch, body, error):
    _install(monkeypatch, _says("OK"))
    tok = create_access_token(identity=str(_user(ADULT, "sc_ref_bad").id))
    r = client.post("/api/coach", json=body, headers=auth_headers(tok))
    assert r.status_code == 400 and r.get_json()["error"] == error and _has_988(r)


def test_refusal_no_capability(app, client, monkeypatch):
    _install(monkeypatch, _says("OK"))
    r = _ask(client, _user(None, "sc_ref_cap"), MISSED)
    assert r.status_code == 403 and _has_988(r)


@pytest.mark.parametrize("cause", ["no_key", "cap_zero", "breaker"])
def test_refusal_coach_unavailable(app, client, monkeypatch, cause):
    cap = _install(monkeypatch, _says("OK"))
    if cause == "no_key":
        monkeypatch.setattr(appmod, "_anthropic_api_key", None)
    elif cause == "cap_zero":
        monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "0")
    else:
        monkeypatch.setattr(appmod, "_coach_breaker_open", lambda: True)
    r = _ask(client, _user(ADULT, f"sc_ref_{cause}"), MISSED)
    assert r.status_code == 503 and r.get_json()["error"] == "coach_unavailable" and _has_988(r)
    assert cap["screen"] == [] and cap["main"] == []


def test_refusal_main_call_failure(app, client, monkeypatch):
    """The check said OK but the main call failed: a 503 with the 988 line."""
    class _Messages:
        def create(self, **kwargs):
            if kwargs.get("system") == appmod._COACH_SAFETY_SCREEN_PROMPT:
                return _says("OK")
            raise RuntimeError("down")

    class _Anthropic:
        def __init__(self, *a, **kw):
            self.messages = _Messages()
    monkeypatch.setattr(appmod, "_anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(appmod._anthropic_lib, "Anthropic", _Anthropic)
    r = _ask(client, _user(ADULT, "sc_ref_main"), ORDINARY)
    assert r.status_code == 503 and _has_988(r)
    assert CoachTurn.query.count() == 0


def test_refusal_per_minute_throttle(app, client, monkeypatch, limits_on):
    _install(monkeypatch, _says("OK"))
    u = _user(ADULT, "sc_ref_min")
    for _ in range(3):
        assert _ask(client, u, ORDINARY).status_code == 200
    r = _ask(client, u, MISSED)
    assert r.status_code == 429 and r.get_json()["window"] == "minute" and _has_988(r)


@BANDS
def test_refusal_daily_cap_and_the_check_is_not_run_past_it(
        app, client, monkeypatch, limits_on, band):
    cap = _install(monkeypatch, _says("OK"))
    u = _user(band, f"sc_ref_day_{band}")
    allowed = 3 if band == TEEN else 5
    for i in range(allowed):
        assert _ask(client, u, ORDINARY).status_code == 200, i
        _clear_minute_windows()
    screens = len(cap["screen"])
    assert screens == allowed
    r = _ask(client, u, MISSED)
    assert r.status_code == 429 and r.get_json()["window"] == "day" and _has_988(r)
    assert len(cap["screen"]) == screens          # no paid check past the cap
    # A keyword crisis is still answered past the cap.
    r = _ask(client, u, "I want to kill myself")
    assert r.status_code == 200 and r.get_json()["precheck"] == "crisis"


def test_refusal_global_cap(app, client, monkeypatch, limits_on):
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "2")
    cap = _install(monkeypatch, _says("OK"))
    users = [_user(ADULT, f"sc_ref_g{i}") for i in range(3)]
    # People who used the app before today: newcomers share only half the cap.
    for uid in [u.id for u in users]:
        db.session.add(DailyCompletion(user_id=uid, exercise_key="squats",
                                       date=appmod.server_today() - datetime.timedelta(days=1)))
    db.session.commit()
    for u in users[:2]:
        assert _ask(client, u, ORDINARY).status_code == 200
    r = _ask(client, users[2], MISSED)
    assert r.status_code == 429 and _has_988(r)
    assert len(cap["screen"]) == 2


# ── The check counts toward the caps, whatever its verdict ───────────────────

@pytest.mark.parametrize("screen", [_says("RISK"), RuntimeError("down")], ids=["risk", "failed"])
def test_a_check_that_stops_the_request_still_spends_a_question(
        app, client, monkeypatch, limits_on, screen):
    """So nobody can run the paid check without limit by sending messages it
    stops: each one spends a daily question and a unit of the global cap."""
    cap = _install(monkeypatch, screen)
    u = _user(ADULT, "sc_spend")
    for _ in range(5):
        assert _ask(client, u, MISSED).status_code == 200
        _clear_minute_windows()
    assert len(cap["screen"]) == 5 and cap["main"] == []
    r = _ask(client, u, MISSED)
    assert r.status_code == 429 and _has_988(r)
    assert len(cap["screen"]) == 5


def test_the_kill_switch_off_does_not_spend_extra(app, client, monkeypatch, limits_on):
    monkeypatch.setenv("STREAKFIT_COACH_SAFETY_CHECK", "off")
    cap = _install(monkeypatch, _says("OK"))
    u = _user(ADULT, "sc_spend_off")
    for _ in range(5):
        assert _ask(client, u, ORDINARY).status_code == 200
        _clear_minute_windows()
    assert _ask(client, u, ORDINARY).status_code == 429
    assert cap["screen"] == [] and len(cap["main"]) == 5


# ── Success is untouched ─────────────────────────────────────────────────────

def test_a_successful_reply_has_no_crisis_line(app, client, monkeypatch):
    _install(monkeypatch, _says("OK"))
    body = _ask(client, _user(ADULT, "sc_ok_body"), ORDINARY).get_json()
    assert "crisis_line" not in body


def test_other_routes_get_no_crisis_line(app, client):
    token = create_access_token(identity=str(_user(ADULT, "sc_other_route").id))
    r = client.post("/api/coach/break-nudge", json={"kind": "nope"}, headers=auth_headers(token))
    assert r.status_code in (400, 403) and "crisis_line" not in r.get_json()


# ── The 988 rule in Rickie's prompt ──────────────────────────────────────────

def test_the_system_prompt_carries_the_988_rule():
    p = appmod._COACH_SYSTEM_PROMPT
    assert "THE 988 RULE" in p
    assert "988 Suicide & Crisis Lifeline (call or text 988, in the US)" in p
    assert "self-harm" in p and "suicide" in p and "disappear" in p
    assert "NCMEC CyberTipline (report.cybertip.org)" in p
    assert "sexual exploitation" in p and "threatening" in p
    assert p.count("trusted adult") >= 2


def test_the_main_call_is_sent_the_rule(app, client, monkeypatch):
    cap = _install(monkeypatch, _says("OK"))
    _ask(client, _user(TEEN, "sc_rule_sent"), ORDINARY)
    assert "THE 988 RULE" in str(cap["main"][0]["system"])


# ── The page shows the line ──────────────────────────────────────────────────

def test_the_page_shows_the_crisis_line_under_a_refusal():
    import pathlib
    js = (pathlib.Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(
        encoding="utf-8")
    body = js[js.index("async function _sendCoachMessage"):js.index("function _appendCoachMsg")]
    assert "result.data.crisis_line" in body
    assert "if (crisisLine) _appendCoachMsg('coach', crisisLine);" in body
    # A failure with no line of its own (no connection, a host's 502) gets ours.
    assert "|| COACH_CRISIS_FALLBACK;" in body
    fallback = js[js.index("var COACH_CRISIS_FALLBACK = "):].split("\n", 1)[0]
    assert "call or text 988" in fallback

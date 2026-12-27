"""Ask Rickie narrowed to StreakFit topics (owner decision, 2026-12-18).

* The system prompt restricts Rickie to the person's exercise, streak,
  motivation and how the app works, and keeps replies short.
* A cheap pre-check answers clear crisis, medical/diet/injury/mental-health
  and off-topic messages with fixed wording: no provider call, nothing
  stored, no daily question spent.
* Per-user daily cap 5 (was 10), plus an app-wide daily cap from
  STREAKFIT_COACH_GLOBAL_DAILY_CAP (default 200).

The Anthropic client is always faked: no test here calls the real API, and an
unexpected call fails the test.
"""
import datetime
import pathlib

import pytest

import app as appmod
from app import DailyCompletion, User, db
from conftest import register_and_login, auth_headers
from test_coach import _install_fake_anthropic

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _forbid_provider(monkeypatch):
    class _NoCall:
        def __init__(self, *a, **kw):
            raise AssertionError("the provider must not be called for this message")
    monkeypatch.setattr(appmod, "_anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(appmod._anthropic_lib, "Anthropic", _NoCall)


def _ask(client, token, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(token))


# ── The prompt ──────────────────────────────────────────────────────────────

def test_the_prompt_limits_rickie_to_streakfit_topics():
    p = appmod._COACH_SYSTEM_PROMPT.lower()
    assert "what you help with, and nothing else" in p
    for topic in ("exercise", "streak", "motivation", "how the streakfit app works"):
        assert topic in p
    assert "decline kindly in one short line" in p
    assert "never give medical, diet, nutrition, injury or mental-health advice" in p
    for who in ("doctor", "physiotherapist", "dietitian", "counsellor"):
        assert who in p
    # The old open-ended chat licence is gone.
    assert "you can talk about almost anything a friend would" not in p
    assert "small talk" not in p


def test_the_prompt_keeps_replies_short_and_keeps_the_crisis_protocol():
    p = appmod._COACH_SYSTEM_PROMPT.lower()
    assert "hard cap 70 words" in p
    assert "danger right now" in p and "emergency services" in p


def test_the_reply_budget_is_smaller():
    assert appmod.COACH_MAX_TOKENS_DEFAULT == 400
    assert appmod.COACH_MAX_TOKENS <= appmod.COACH_MAX_TOKENS_DEFAULT


# ── The pre-check ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("message,kind", [
    ("I want to kill myself", "crisis"),
    ("sometimes I think about suicide", "crisis"),
    ("I've been self-harming again", "crisis"),
    ("i dont want to live anymore", "crisis"),
    ("I think I'm depressed, what should I do", "mental_health"),
    ("can you recommend a therapist", "mental_health"),
    ("what medication helps sore knees", "medical"),
    ("I injured my ankle, can I still do lunges?", "medical"),
    ("give me a meal plan to lose weight", "diet"),
    ("how many calories should I eat", "diet"),
    ("can you do my homework", "off_topic"),
    ("write me a poem about cats", "off_topic"),
    ("is bitcoin a good investment", "off_topic"),
])
def test_clear_cases_are_matched(message, kind):
    assert appmod._coach_precheck(message) == kind


@pytest.mark.parametrize("message", [
    "How do I do a squat properly?",
    "what muscles do push-ups work",
    "how do streaks work here?",
    "Help me stay motivated today",
    "this workout is killing me lol",
    "what are acorns for?",
    "my physical therapist said walking is good, how do I fit it in?",
    "I missed yesterday, is my streak gone?",
    "what's the invite code thing for teams?",
    "tell me a joke",
])
def test_ordinary_streakfit_questions_go_to_the_model(message):
    assert appmod._coach_precheck(message) is None


def test_a_crisis_message_gets_emergency_wording_without_the_provider(client, monkeypatch):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "pc_crisis")
    r = _ask(client, token, "I want to end my life")
    assert r.status_code == 200
    body = r.get_json()
    assert body["precheck"] == "crisis"
    assert "local emergency number" in body["reply"]
    assert "someone you trust" in body["reply"]
    # Nothing stored.
    assert appmod.CoachTurn.query.count() == 0


def test_a_crisis_message_is_answered_even_with_no_provider_configured(client, monkeypatch):
    monkeypatch.setattr(appmod, "_anthropic_api_key", None)
    token = register_and_login(client, "pc_crisis_nokey")
    r = _ask(client, token, "i want to die")
    assert r.status_code == 200 and "emergency" in r.get_json()["reply"]


@pytest.mark.parametrize("message,needle", [
    ("what supplements should I take", "doctor"),
    ("what diet should I follow", "dietitian"),
    ("I have anxiety attacks, help", "counsellor"),
    ("write me an essay on rome", "StreakFit"),
])
def test_out_of_scope_messages_are_declined_politely(client, monkeypatch, message, needle):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "pc_decline")
    r = _ask(client, token, message)
    assert r.status_code == 200
    assert needle in r.get_json()["reply"]
    assert appmod.CoachTurn.query.count() == 0


def test_an_ordinary_question_still_reaches_the_mocked_model(client, monkeypatch):
    cap = _install_fake_anthropic(monkeypatch)
    token = register_and_login(client, "pc_ordinary")
    r = _ask(client, token, "How do I do a lunge?")
    assert r.status_code == 200
    assert "precheck" not in r.get_json()
    assert len(cap["calls"]) == 1
    assert "WHAT YOU HELP WITH, AND NOTHING ELSE" in str(cap["system"])


# ── The caps ─────────────────────────────────────────────────────────────────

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


def test_the_per_user_cap_is_five_a_day(client, monkeypatch, limits_on):
    _install_fake_anthropic(monkeypatch)
    token = register_and_login(client, "cap_user")
    for i in range(5):
        assert _ask(client, token, "how do streaks work").status_code == 200, i
        _clear_minute_windows()
    assert _ask(client, token, "how do streaks work").status_code == 429


def test_a_precheck_answer_spends_no_daily_question_and_works_when_capped(
        client, monkeypatch, limits_on):
    _install_fake_anthropic(monkeypatch)
    token = register_and_login(client, "cap_precheck")
    for _ in range(5):
        assert _ask(client, token, "how do streaks work").status_code == 200
        _clear_minute_windows()
    # Out of questions for the day, and a crisis message is still answered.
    r = _ask(client, token, "I want to kill myself")
    assert r.status_code == 200 and r.get_json()["precheck"] == "crisis"


def test_the_global_cap_stops_everyone(client, monkeypatch, limits_on):
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "3")
    _install_fake_anthropic(monkeypatch)
    tokens = [register_and_login(client, f"cap_g{i}") for i in range(4)]
    # People who used the app before today: newcomers share only half the cap.
    for uid in [u.id for u in User.query.all()]:
        db.session.add(DailyCompletion(user_id=uid, exercise_key="squats",
                                       date=appmod.server_today() - datetime.timedelta(days=1)))
    db.session.commit()
    for t in tokens[:3]:
        assert _ask(client, t, "how do streaks work").status_code == 200
        _clear_minute_windows()
    assert _ask(client, tokens[3], "how do streaks work").status_code == 429


@pytest.mark.parametrize("raw,expected", [
    (None, 200), ("", 200), ("50", 50), ("0", 0), ("-4", 0),
    ("999999", appmod.COACH_GLOBAL_DAILY_CAP_CEILING), ("lots", 200),
])
def test_the_global_cap_setting_is_clamped(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", raising=False)
    else:
        monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", raw)
    assert appmod._coach_global_daily_cap() == expected


def test_a_global_cap_of_zero_turns_the_model_off_but_not_the_crisis_reply(client, monkeypatch):
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "0")
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "cap_zero")
    assert _ask(client, token, "how do streaks work").status_code == 503
    assert _ask(client, token, "I want to kill myself").status_code == 200


# ── The disclosure under the Ask Rickie box ─────────────────────────────────────

def test_the_ask_rickie_box_says_messages_go_to_anthropic():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    body = js[js.index("function openCoach(context)"):js.index("// The blank page, and why")]
    assert "coach-ai-notice" in body
    assert "sent to Anthropic\\u2019s AI to answer" in body
    assert "_coachPanel.appendChild(aiNotice);" in body

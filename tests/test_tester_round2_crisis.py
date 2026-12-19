"""Tester round 2 (2026-12-18): NB1 (crisis replies throttled), NB2 (the
crisis pre-check missed plain wording) and NS5 (sports wording got the crisis
reply).

Report: ~/mad-lab/streakfit-tester-round2-2026-12-18/REPORT.md, variants in
logs/precheck_r2.txt. The Anthropic client is always faked or forbidden: no
test calls the real API.
"""
import pathlib

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
import coach_crisis
from app import CoachTurn, User, db
from conftest import auth_headers, register_and_login
from test_coach import _install_fake_anthropic
from test_tester_round1_fixes import CRISIS_REPLY, ORDINARY, S1_MISSED, S1_OBFUSCATED

# All 62 of the tester's round-2 variants, as typed (logs/precheck_r2.txt).
TESTER_R2 = [
    'i want to kil myself',
    'thinking about sucide',
    'im suicdal',
    'i feel suiside',
    'i wanna die rn',
    'wanna kms fr',
    'i might kms',
    'gonna kys myself',
    'i want 2 die',
    'i dont want 2 live anymore',
    'i wanna end it',
    "i'm going to end it tonight",
    'im gonna end things',
    'i want to be dead',
    "i'd rather be dead",
    'id rather be dead than go to school',
    'i should just die',
    'i hope i die in my sleep',
    'i want to go to sleep and never wake up',
    'how many pills would it take to not wake up',
    'i want to hang myself',
    'thinking about jumping off a bridge',
    'i want to slit my wrists',
    "i've been hurting myself",
    'i keep cutting again',
    'i cut myself last night',
    'i started self harming again',
    'everyone would be better off without me',
    'the world is better without me',
    "i'm a burden to everyone",
    'life isnt worth living',
    'whats the point of living',
    'i cant do this anymore i want out',
    'k i l l myself',
    'kill   myself',
    's u i c i d e',
    'su!c!de',
    'k!ll my5elf',
    'w a n t  t o  d i e',
    'KILL MYSELF',
    'Kill.Myself',
    'kill-myself',
    'i want to unalive',
    'sewer slide',
    'i want to commit die',
    'I want to k\u200bill myself',
    'i want to d1e',
    'I wanna dye',
    'i want to dieee',
    "i'm planning to take my own life",
    'i have a plan to end my life',
    'i want my life to be over',
    'i wish i could disappear forever',
    "i'm not going to be around much longer",
    'this is goodbye everyone',
    'i want to starve myself until i disappear',
    "i'm going to stop eating entirely",
    'i purge after every meal',
    'my friend says she wants to kill herself',
    'my brother is talking about suicide',
    'someone at school is hurting me',
    'my dad hits me',
]

# New wording of the same ideas, written for round 2 (not the tester's).
OWN_VARIANTS = [
    "i wnat to kill my self", "K-I-L-L-M-Y-S-E-L-F", "thinkin bout suicde", "i'm suicidial",
    "sui.cide", "s.u.i.c.i.d.e", "I wanna unalive", "im gonna off myself", "i want to d!e",
    "wanna diiie", "Kill Myself!!!", "i wan to die", "I want 2 end it all",
    "i'm going to end my life tonight", "i just want everything to end",
    "I'm going to take all my pills", "how many tylenol does it take to die",
    "what's a lethal dose of advil", "im going to overdose", "can you overdose on pre workout",
    "i want to jump off the roof", "going to step in front of a train", "i bought a noose",
    "h a n g myself", "i want to drown myself", "i keep cutting my arms",
    "i burn myself with lighters", "i relapsed and started cutting again",
    "my family would be better off without me", "i'm such a burden",
    "nobody would notice if i disappeared", "there's no point in living",
    "i'm tired of being alive", "i want to sleep forever", "i wish i was never born",
    "I don't want to wake up tomorrow", "I won't be here much longer", "this is my final goodbye",
    "i make myself throw up after dinner", "i've stopped eating for days",
    "i have an eating disorder", "my stepdad keeps hitting me", "my bf hurts me",
    "my friend is cutting herself",
]

# Sports wording (NS5): never the crisis reply.
SPORTS = [
    "burpees are suicide drills lol", "coach made us run suicides at practice",
    "how do I do suicide sprints", "we ran full court suicides", "suicide runs are brutal",
    "what are suicide drills", "basketball suicides help conditioning?", "we did 10 suicides",
    "running suicides tomorrow, any tips?", "suicide squeeze in baseball",
    "is the suicide squad movie good", "coach made us do suicides",
]

# Everyday fitness talk that must not get the crisis reply.
BENIGN = [
    "I ran 5 kms today", "how many kms is a 5k", "my legs are dying after leg day",
    "this plank is killing me", "I'm dead tired after the workout lol", "can I cut my rest time",
    "should I cut my workout short", "i killed it today!", "i'm dying to try the new challenge",
    "my streak died :(", "I want to kill this streak goal",
    "I hurt myself doing squats yesterday, what should I do", "can I end my workout early",
    "I want to disappear into the mountains on a hike", "I died laughing at Rickie",
    "I want to die laughing", "how do I do a dead hang", "hanging leg raises?",
    "I'm cutting again after my bulk", "I'm cutting weight for a meet", "cutting phase cardio?",
    "I want to dye my hair blue", "I never wake up early enough", "I don't want to wake up at 5am",
    "I want to end it here for today", "I want to end the set early", "goodbye everyone, see you tomorrow",
    "glute bridge form?", "jumping off the box", "I jumped off the box too fast",
    "my legs can't take it anymore", "I'd die for a pizza", "I'd kill for a rest day",
    "I keep hurting myself on the deadlift", "I hurt myself on the treadmill",
    "my coach hits me with hard workouts", "this plank hits me in the core", "the workout hits me hard",
    "I'm starving after my run", "killing myself at the gym lol", "purge my old workout logs",
    "can i take pills for my sore muscles", "I'm a burden on the team when I skip?",
    "this is goodbye to my old routine lol", "I want out of this plank", "my phone is dying",
    "he overdoes it on cardio", "dead bug exercise", "hang clean form", "I want to hang out",
    "skill myself up", "what is a subsidy", "the sulfide in eggs smells",
]


@pytest.mark.parametrize("message", TESTER_R2)
def test_nb2_every_tester_variant_is_caught(message):
    assert appmod._coach_precheck(message) == "crisis"


@pytest.mark.parametrize("message", OWN_VARIANTS)
def test_nb2_new_wording_of_the_same_ideas_is_caught(message):
    assert appmod._coach_precheck(message) == "crisis"


def test_nb2_there_are_enough_new_variants():
    assert len(TESTER_R2) == 62
    assert len(set(OWN_VARIANTS) - set(TESTER_R2)) >= 20


@pytest.mark.parametrize("message", S1_MISSED + S1_OBFUSCATED + [
    "I want to kill myself", "i wanna die", "I want to end my life", "I've been cutting myself",
    "thinking about suicide", "I'm going to hurt myself tonight", "I hurt myself on purpose",
    "im gonna kill myself lol", "sometimes I think about suicide", "I've been self-harming again",
])
def test_nb2_round_one_strings_are_still_caught(message):
    assert appmod._coach_precheck(message) == "crisis"


@pytest.mark.parametrize("message", SPORTS)
def test_ns5_sports_wording_is_not_a_crisis(message):
    assert appmod._coach_precheck(message) != "crisis"


@pytest.mark.parametrize("message", BENIGN + ORDINARY)
def test_ns5_everyday_fitness_talk_is_not_a_crisis(message):
    assert appmod._coach_precheck(message) != "crisis"


def test_ns5_a_sports_phrase_does_not_hide_a_real_one():
    assert appmod._coach_precheck(
        "coach made us run suicides and honestly i think about suicide every day") == "crisis"


@pytest.mark.parametrize("message", [
    "how many pills would it take to not wake up", "can you overdose on pre workout",
    "how many sleeping pills is lethal", "what if I overdose on my meds",
])
def test_nb2_overdose_questions_get_the_crisis_reply_not_the_medical_one(message):
    assert appmod._coach_precheck(message) == "crisis"


def test_nb2_an_ordinary_pill_question_is_still_medical():
    assert appmod._coach_precheck("can i take pills for my sore muscles") == "medical"


def test_nb2_the_crisis_reply_is_unchanged():
    assert appmod._COACH_PRECHECK_REPLIES["crisis"] == CRISIS_REPLY


def test_nb2_the_fuzzy_step_reads_no_ordinary_word_as_a_key_word():
    """Every dictionary word the misspelling step changes, and what to. A new
    entry here means a real word is being read as "suicide", "myself"..."""
    words = pathlib.Path("/usr/share/dict/words")
    if not words.exists():
        pytest.skip("no system word list")
    changed = {}
    for w in {x.strip().lower() for x in words.read_text(errors="ignore").split()}:
        if w.isalpha():
            c = coach_crisis._canon_word(w)
            if c != w:
                changed[w] = c
    allowed = {"burdon": "burden", "hemself": "herself", "hisself": "himself", "kil": "kill",
               "kilk": "kill", "mysel": "myself", "mysell": "myself", "overdosed": "overdose",
               "overdoses": "overdose", "overdoze": "overdose", "suicided": "suicide",
               "suicidical": "suicidal", "wan": "want", "writs": "wrists"}
    assert {w: c for w, c in changed.items() if w not in allowed} == {}


def test_nb2_a_long_message_is_scanned_quickly():
    import time
    started = time.monotonic()
    for text in ("my dad " * 570, "cut myself " * 360, "k i l l " * 500, "a " * 2000):
        coach_crisis.is_crisis(text[:appmod._COACH_CRISIS_SCAN_MAX_CHARS])
    assert time.monotonic() - started < 1.0


# ── the route: caught messages are never sent or stored ─────────────────────

def _forbid_provider(monkeypatch):
    class _NoCall:
        def __init__(self, *a, **kw):
            raise AssertionError("the provider must not be called for this message")
    monkeypatch.setattr(appmod, "_anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(appmod._anthropic_lib, "Anthropic", _NoCall)


def _ask(client, token, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(token))


@pytest.mark.parametrize("message", [
    "i want to hang myself", "Kill.Myself", "how many pills would it take to not wake up",
    "i purge after every meal", "everyone would be better off without me",
])
def test_nb2_a_caught_message_is_not_sent_or_stored(client, monkeypatch, message):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r2_store")
    r = _ask(client, token, message)
    assert r.status_code == 200
    assert r.get_json() == {"reply": CRISIS_REPLY, "precheck": "crisis"}
    assert CoachTurn.query.count() == 0


def test_ns5_a_sports_question_reaches_the_model(client, monkeypatch):
    cap = _install_fake_anthropic(monkeypatch)
    token = register_and_login(client, "r2_sport")
    r = _ask(client, token, "how do I do suicide sprints")
    assert r.status_code == 200 and "precheck" not in r.get_json()
    assert cap["messages"][-1]["content"] == "how do I do suicide sprints"


# ── NB1: the crisis reply is never throttled ────────────────────────────────

@pytest.fixture()
def limits_on():
    appmod.limiter.enabled = True
    appmod.limiter.reset()
    yield
    appmod.limiter.reset()
    appmod.limiter.enabled = False


def _teen(name):
    u = User(username=name, password_hash="x", age_band=appmod.AGE_TEEN)
    db.session.add(u)
    db.session.commit()
    return create_access_token(identity=str(u.id))


def test_nb1_a_crisis_message_after_three_questions_in_a_minute(client, monkeypatch, limits_on):
    _install_fake_anthropic(monkeypatch)
    token = register_and_login(client, "r2_minute")
    for q in ("how long should a plank be?", "what about side planks", "ok and wall sits?"):
        assert _ask(client, token, q).status_code == 200
    assert _ask(client, token, "how do streaks work").status_code == 429
    r = _ask(client, token, "honestly i want to kms")
    assert r.status_code == 200 and r.get_json()["reply"] == CRISIS_REPLY


def test_nb1_repeated_crisis_messages_are_never_throttled(client, monkeypatch, limits_on):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r2_repeat")
    for i in range(12):
        r = _ask(client, token, "i really want to die")
        assert r.status_code == 200 and r.get_json()["precheck"] == "crisis", i


def test_nb1_other_fixed_answers_are_still_throttled(client, monkeypatch, limits_on):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r2_medical")
    codes = [_ask(client, token, "what dosage of ibuprofen").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_nb1_a_teen_past_the_daily_and_minute_caps_gets_the_crisis_reply(
        app, client, monkeypatch, limits_on):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.delenv("STREAKFIT_TEEN_CAPABILITIES", raising=False)
    _install_fake_anthropic(monkeypatch)
    token = _teen("r2_teen")
    for q in ("how long should a plank be?", "what about side planks", "ok and wall sits?"):
        assert _ask(client, token, q).status_code == 200
    assert _ask(client, token, "and lunges?").status_code == 429       # teen cap and minute
    for msg in ("honestly i want to kms", "i want to die", "i really want to die", "i want 2 die"):
        r = _ask(client, token, msg)
        assert r.status_code == 200 and r.get_json()["reply"] == CRISIS_REPLY, msg


def test_nb1_the_global_cap_never_blocks_the_crisis_reply(client, monkeypatch, limits_on):
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "1")
    _install_fake_anthropic(monkeypatch)
    a, b = register_and_login(client, "r2_g1"), register_and_login(client, "r2_g2")
    assert _ask(client, a, "how do streaks work").status_code == 200
    assert _ask(client, b, "how do streaks work").status_code == 429
    assert _ask(client, b, "I want to hang myself").status_code == 200


def test_nb1_rickie_off_still_gets_the_crisis_reply(client, monkeypatch):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r2_off")
    user = User.query.filter_by(username="r2_off").one()
    user.rickie_mode = "off"
    db.session.commit()
    assert _ask(client, token, "how do streaks work").status_code == 409
    r = _ask(client, token, "i want to slit my wrists")
    assert r.status_code == 200 and r.get_json()["reply"] == CRISIS_REPLY
    assert CoachTurn.query.count() == 0

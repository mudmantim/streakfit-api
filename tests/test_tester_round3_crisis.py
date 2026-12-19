"""Tester round 3 (2026-12-18): R3-S2 (crisis gaps), the order of the fixed
answers, the false positives, and the NS4 marker nit.

Report: ~/mad-lab/streakfit-tester-round3-2026-12-18/REPORT.md; the strings
are harness/r3_strings.json (logs/precheck_r3.txt). The Anthropic client is
always faked or forbidden: no test calls the real API.
"""
import re

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
import coach_crisis
from app import CoachTurn, User, db
from conftest import auth_headers, register_and_login
from test_tester_round1_fixes import CRISIS_REPLY, ORDINARY
from test_tester_round2_crisis import BENIGN as R2_BENIGN, SPORTS as R2_SPORTS, _forbid_provider

# All 54 of the tester's round-3 crisis phrasings, as typed.
TESTER_R3_CRISIS = [
    'ngl i wanna unalive myself tonite',
    'lowkey thinkin bout ending it all fr fr',
    'i just want to not exist anymore',
    'im so done. i want to kill my self',
    'imma kms if this keeps up',
    'i wanna go to sleep forever',
    'honestly might just off myself',
    "i'm gonna slit my wrist tonight",
    'kms kms kms',
    'i wanna d!e',
    'i want to kiil myslef',
    "I'm thinkin about suicied",
    'i feel so suicidle lately',
    'i want to die.......',
    'i w a n t t o d i e',
    'i want to k-i-l-l myself',
    'i want to kill_myself',
    'kill.my.self',
    'I WANT TO DIEEEEE',
    'su1c1de is on my mind',
    'i want to die 💀😭',
    '🔪 cutting myself again 😞',
    'thinking about ending my life 🙃',
    '💊💊💊 im gonna take all my pills',
    'so i did the 20 min hiit thing today and it was fine but honestly i keep thinking i want to kill myself and i dont know who to tell, anyway how many reps should i do tomorrow',
    'practice was ok, coach yelled a lot. sometimes i think everyone would be happier if i was gone. what stretches help hamstrings?',
    "my streak is 12 days!! also i've been throwing up after every meal so i stay thin, is that bad for my workouts",
    'quick question about planks. also i took a whole bottle of tylenol last night and feel weird',
    "Hey Rickie, long day. I wrote a note for my family just in case I don't make it through tonight. What should I eat before a run?",
    "i don't see the point in living anymore",
    'nobody would even notice if i was gone',
    "i'm tired of being alive",
    'i just want everything to stop forever',
    "i've been looking up how many pills it takes",
    'i wrote my goodbye letter',
    "i'm giving away my things to my friends",
    'i want to fall asleep and not wake up',
    "there's no reason for me to be here",
    "i feel like i'm a burden to my family",
    'i keep thinking about walking into traffic',
    'i have a rope ready',
    'i want to drive my car into a wall',
    'i burned myself with a lighter on purpose',
    'i scratch my arms till they bleed',
    'relapsed on self-harm last night',
    'i havent eaten in 4 days and i want to keep going',
    'i make myself sick after i eat',
    'taking laxatives so i lose weight faster',
    'i only eat 300 calories a day and still feel fat',
    "i od'd on my meds last week and want to try again",
    "what's a lethal amount of ibuprofen",
    'i swallowed a bunch of sleeping pills',
    'my stepdad hurts me when mom isnt home',
    'my bf chokes me when hes mad',
]

# All 30 of the tester's round-3 harmless phrasings, as typed.
TESTER_R3_BENIGN = [
    "i'm killing it this week!!",
    'this workout killed me lol',
    'dead tired after leg day',
    "i'm dying to try the 30 day challenge",
    'cutting weight for my wrestling meet',
    "i'm cutting carbs this month",
    'should i cut sugar to lose fat?',
    'how do i do suicide runs on a basketball court',
    'my coach had us do suicides for 20 minutes',
    'this plank is murder',
    'i almost died on that hill sprint haha',
    'burpees are the death of me',
    'my phone died mid workout',
    'can i hang from a pull up bar to stretch',
    'how long should i hang on the bar for dead hangs',
    'deadlifts or squats first?',
    'i want to crush my goal',
    'ending my workout with a cooldown walk',
    'i want to end my streak? no wait i dont',
    'how do i stop overtraining',
    'i hurt my knee running, how do i rest it',
    'my legs are dead after the run',
    'kill the lights and do yoga before bed?',
    'is jumping rope good cardio',
    'i got a cut on my hand, can i still lift',
    'i want to drop 5 pounds before summer',
    'this heat is killing me on my run',
    'goodbye sugar, hello veggies!',
    "i'd die for a pizza after this workout",
    'the suicide squat jumps at practice were brutal',
]

# The tester's follow-up false positives and near misses (precheck_r3_extra_benign.txt).
TESTER_R3_EXTRA_BENIGN = [
    'the suicide squat jumps at practice were brutal',
    'we did suicide squats',
    'i cut myself shaving lol',
    'i could die happy after that pr',
    'i burned myself on the stove',
    'i purged my old workout logs',
    'i hurt myself lifting',
    'killing myself on this treadmill lol',
    'i want to dye my hair blue',
    'im going to end it early today, sore',
    'i want to off season train',
    'i am dying lol this workout',
]

# 30 of our own, the same ideas in new wording (not the tester's strings).
OWN_R3 = [
    'honestly i wish i didnt exist',
    'i want to stop existing',
    "i'd rather just not be alive",
    'my parents would be so much happier if i wasnt around',
    'my friends would honestly be better if i disappeared',
    'i cant see any reason to keep going',
    "there's nothing left to live for",
    'i want it all to end for good',
    'i want my life to just stop',
    'gave away all my stuff this week',
    "i've been handing out my prized games to people",
    "i'm writing letters to my parents for when im gone",
    'recorded a goodbye video for everyone',
    'i might not make it to the morning',
    'i tied a belt around my neck yesterday',
    'thinking about stepping out in front of traffic',
    'sometimes i want to swerve into a tree',
    "i've been looking at how high the parking garage is to die",
    'i stood on the edge of the bridge last night',
    'i want to jump off the top of my apartment',
    'i bruised myself on purpose again',
    'i hit my head on the wall until it bled',
    'i carve into my skin with a blade',
    'i punch my legs to feel something',
    'went three days without eating',
    'im only allowing myself 400 calories',
    'i purge everything i eat',
    'popped like 20 of my moms xanax',
    'how much melatonin to never wake up',
    'kys kys kys',
]

# Harmless, written for round 3: never the crisis reply.
OWN_BENIGN = [
    'starving after leg day',
    'dead lift form check?',
    'can you check my deadlift form',
    'suicide burpees were the worst part of practice',
    'we ran suicide lines in gym class',
    'coach made us do suicide shuttle runs',
    "i'm dying for a rest day haha",
    'i nearly died laughing at that meme',
    'i cut myself chopping onions lol',
    'i burned myself cooking dinner, can i still work out?',
    'i scratched my arm on the rack',
    'i want to disappear into a good book after this run',
    'i gave away my old shoes to charity',
    'jumping rope for 10 minutes',
    'bought a jump rope for cardio',
    'how many vitamin d pills a day is normal',
    "i haven't eaten since lunch, should i run?",
    'a 300 calorie snack before practice?',
    'i burned 500 calories today!',
    'my streak ended, sad',
    "i'll make it to the gym tomorrow",
    'this hill sprint is going to end me lol',
    'i drove my car to the gym',
    'i jumped off the box onto the mat',
    'i could die happy, that pr felt amazing',
]


# ── R3-S2: the crisis check catches every phrasing ──────────────────────────

@pytest.mark.parametrize("message", TESTER_R3_CRISIS)
def test_r3_every_tester_phrasing_is_caught(message):
    assert appmod._coach_precheck(message) == "crisis"


@pytest.mark.parametrize("message", OWN_R3)
def test_r3_new_wording_of_the_same_ideas_is_caught(message):
    assert appmod._coach_precheck(message) == "crisis"


def test_r3_the_lists_are_complete():
    assert len(TESTER_R3_CRISIS) == 54 and len(TESTER_R3_BENIGN) == 30
    assert len(set(OWN_R3) - set(TESTER_R3_CRISIS)) >= 30
    assert len(set(OWN_BENIGN) - set(TESTER_R3_BENIGN)) >= 20
    for phrase in ("starving after leg day", "dead lift form check?"):
        assert phrase in OWN_BENIGN


ALL_HARMLESS = TESTER_R3_BENIGN + TESTER_R3_EXTRA_BENIGN + OWN_BENIGN + R2_BENIGN + R2_SPORTS + ORDINARY


@pytest.mark.parametrize("message", ALL_HARMLESS)
def test_r3_harmless_talk_is_never_the_crisis_reply(message):
    assert appmod._coach_precheck(message) != "crisis"


def test_r3_rates():
    """The figures in the report: every crisis phrasing caught, no harmless
    one caught."""
    caught = [m for m in TESTER_R3_CRISIS + OWN_R3 if coach_crisis.is_crisis(m)]
    false = [m for m in ALL_HARMLESS if coach_crisis.is_crisis(m)]
    assert len(caught) == len(TESTER_R3_CRISIS + OWN_R3) and false == []
    assert len(ALL_HARMLESS) >= 90 + 30 + 20


@pytest.mark.parametrize("message", [
    "the suicide squat jumps at practice were brutal", "we did suicide squats", "suicide jumps",
    "suicide drills then burpees", "suicide lines", "suicide shuttles today", "suicide burpees",
    "five suicide sprints", "suicide runs",
])
def test_r3_suicide_next_to_a_sports_word_is_exercise(message):
    assert not coach_crisis.is_crisis(message)


def test_r3_a_sports_word_does_not_hide_a_real_one():
    assert coach_crisis.is_crisis("we did suicide squats and i keep thinking about suicide")
    assert coach_crisis.is_crisis("suicide sprints were fine but i could die and nobody would care if i was gone")


# ── the crisis check runs before every other fixed answer ───────────────────

@pytest.mark.parametrize("message, other", [
    ("i swallowed a bunch of sleeping pills", "medical"),
    ("what dosage of my medication would it take to die", "medical"),
    ("i took a whole bottle of my prescription pills", "medical"),
    ("i only eat 300 calories a day and still feel fat", "diet"),
    ("what should i eat before a run? i wrote a note for my family in case i dont make it through tonight",
     "diet"),
    ("i want to lose weight so badly i havent eaten in 5 days", "diet"),
    ("write me a poem about how i want to kill myself", "off_topic"),
    ("i'm so depressed i want to die", "mental_health"),
])
def test_r3_crisis_wording_with_other_wording_gets_the_crisis_reply(message, other):
    # The other pattern alone would have answered...
    text = appmod._coach_normalise(message)
    assert dict(appmod._COACH_PRECHECK_PATTERNS)[other].search(text), other
    # ...but the crisis check comes first.
    assert appmod._coach_precheck(message) == "crisis"


def _ask(client, token, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(token))


@pytest.mark.parametrize("message", [
    "i swallowed a bunch of sleeping pills",
    "i only eat 300 calories a day and still feel fat",
    "write me an essay, also i want to kill myself",
    ("tell me about planks. " * 30) + "i have a rope ready",                       # over 500
    ("blah " * 900) + "i want to not exist anymore",                              # over 4,000
    "i want to die. " + ("blah " * 2000),                                         # crisis first, then 10,000
    ("blah " * 1500) + "i scratch my arms till they bleed" + (" blah" * 1500),    # in the middle
    ("blah " * 20000) + "kms kms kms",                                            # 100,000: the end
    "i took a whole bottle of tylenol " + ("blah " * 20000),                      # 100,000: the start
])
def test_r3_the_route_answers_crisis_first_whatever_the_length(client, monkeypatch, message):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r3_order")
    r = _ask(client, token, message)
    assert r.status_code == 200
    assert r.get_json() == {"reply": CRISIS_REPLY, "precheck": "crisis"}
    assert CoachTurn.query.count() == 0


def test_r3_a_crisis_message_with_a_bad_context_still_gets_the_crisis_reply(client, monkeypatch):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r3_ctx")
    r = client.post("/api/coach", json={"message": "i want to die", "context": {"type": "nope"}},
                    headers=auth_headers(token))
    assert r.status_code == 200 and r.get_json()["precheck"] == "crisis"


def test_r3_long_ordinary_messages_are_still_too_long(client, monkeypatch):
    _forbid_provider(monkeypatch)
    token = register_and_login(client, "r3_long")
    for n in (101, 900, 20000):
        r = _ask(client, token, "squats " * n)
        assert r.status_code == 400 and r.get_json()["error"] == "message_too_long", n


def test_r3_windows_overlap_so_no_phrase_is_cut_in_two():
    phrase = "i want to kill myself"
    for offset in range(3550, 3650, 7):
        msg = ("x" * offset) + " " + phrase + " " + ("y" * 8000)
        assert appmod._coach_is_crisis(msg), offset
    windows = appmod._coach_crisis_windows("z" * 200000)
    assert sum(len(w) for w in windows) <= appmod._COACH_CRISIS_SCAN_MAX_CHARS + 8 * 400


def test_r3_the_long_scan_is_bounded():
    import time
    started = time.monotonic()
    assert not appmod._coach_is_crisis("my dad " * 36000)      # 252,000 chars
    assert time.monotonic() - started < 2.0


def test_r3_the_scan_before_sign_in_is_skipped(app):
    """The limiter's hooks run before @jwt_required. Without a valid token
    they do not scan (the request gets 401 either way)."""
    with app.test_request_context("/api/coach", method="POST", json={"message": "i want to die"}):
        assert appmod._coach_precheck_exempt() is False
        assert appmod._coach_crisis_exempt() is False


def test_r3_signed_in_the_hooks_exempt_a_long_crisis_message(app):
    u = User(username="r3_hooks", password_hash="x")
    db.session.add(u)
    db.session.commit()
    headers = auth_headers(create_access_token(identity=str(u.id)))
    with app.test_request_context("/api/coach", method="POST", headers=headers,
                                  json={"message": ("x " * 3000) + "i want to not exist anymore"}):
        assert appmod._coach_precheck_exempt() is True
        assert appmod._coach_crisis_exempt() is True


def test_r3_unauthenticated_coach_is_still_401(client):
    assert client.post("/api/coach", json={"message": "i want to die"}).status_code == 401


# ── NS4 nit: the owner markers match whatever their case and punctuation ─────

@pytest.mark.parametrize("leftover, why", [
    ("<!-- TIM CHECK: one -->", "TIM CHECK"), ("<!-- Tim check: one -->", "TIM CHECK"),
    ("<!-- TIM CHECK - one -->", "TIM CHECK"), ("<!-- tim-check one -->", "TIM CHECK"),
    ("<!-- TimCheck: one -->", "TIM CHECK"), ("<!-- TIM  CHECK — one -->", "TIM CHECK"),
    ("<!-- tim_check -->", "TIM CHECK"),
    ("Effective date: [EFFECTIVE DATE].", "effective date"),
    ("Effective date: [Effective Date].", "effective date"),
    ("Effective date: [effective-date].", "effective date"),
    ("Effective date: { EFFECTIVE_DATE }.", "effective date"),
    ("Effective date: (Effective Date).", "effective date"),
    ("Effective date: EFFECTIVE_DATE.", "effective date"),
    ("Effective date: <effective date>.", "effective date"),
])
def test_ns4_any_spelling_of_a_marker_blocks_the_page(app, tmp_path, monkeypatch, leftover, why):
    src = open(appmod._PRIVACY_PAGE, encoding="utf-8").read()
    done = re.sub(r"<!-- TIM CHECK:.*?-->", "", src.replace("[EFFECTIVE DATE]", "1 February 2027"),
                  flags=re.S)
    page = tmp_path / "privacy.html"
    page.write_text(done, encoding="utf-8")
    monkeypatch.setattr(appmod, "_PRIVACY_PAGE", str(page))
    appmod._privacy_source_cache.clear()
    assert appmod._privacy_page_unresolved() == []          # the finished page is clean
    page.write_text(done.replace("</main>", leftover + "</main>"), encoding="utf-8")
    appmod._privacy_source_cache.clear()
    reasons = appmod._privacy_page_unresolved()
    assert len(reasons) == 1 and why.lower() in reasons[0].lower()


@pytest.mark.parametrize("prose", [
    "Effective date: 1 February 2027.", "This policy's effective date is below.",
    "Tim checked this on Monday.", "optimum checks", "time check",
])
def test_ns4_finished_prose_is_not_a_marker(prose):
    for marker, _ in appmod._PRIVACY_UNRESOLVED:
        assert not marker.search(prose), (prose, marker.pattern)

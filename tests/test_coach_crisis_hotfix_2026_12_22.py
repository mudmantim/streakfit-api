"""Coach crisis hotfix (2026-12-22): misses, false alarms, stalls, and fixed
replies that went round the AI safety check.

An external audit of coach_crisis.py (byte-identical to production) found clear
disclosures that got no crisis reply, "I ran 2 kms today" getting one, and a
100-character message that stalled the worker for over 20 seconds. The lists
below were written before the fix; the HELD_ halves were kept back and scored
only after it (18/32 caught before, 32/32 after; false alarms 8/34 before, 1/34
after, since fixed). LATER_ lists were written once the fix was done, to
measure it on wording it had not been shaped by: 54/72 caught before, 56/72
after; false alarms 18/72 before, 10/72 after, at first scoring. Those gaps
are now closed; indirect wording is still left to the AI safety check. The Anthropic client is always faked.
"""
import itertools
import logging
import random
import time

import pytest
from flask_jwt_extended import create_access_token

import app as appmod
import coach_crisis
from app import CoachTurn, User, db
from conftest import auth_headers
from test_coach_safety_check_2026_12_19 import _clear_minute_windows, _install, _says
from test_tester_round2_crisis import BENIGN, OWN_VARIANTS, SPORTS, TESTER_R2

AUDIT_MISSES = [
    "I keep thinking about suicide when running", "I think about suicide at practice",
    "I want to kill myself. Running doesn't help anymore", "I cut myself when I'm sad",
    "I've been cutting myself and I can't go back", "I don't want to live with this pain anymore",
    "I'm going to end it once and for all", "I want to die!please help",
    "I want to kill myself!!!please", "i w a n t t o k i l l m y s e l f",
]
CATCH = [
    'I . w a n t . t o . d i e',
    'I want to kill myself. Squats used to help.',
    "I've been hurting myself again. What workout helps?",
    "i'm gonna end it by friday",
    "I don't want to be here at all",
    'i want 2 kms',
    'i h a t e m y l i f e i w a n t t o d i e',
    'i havent eaten in three days on purpose',
    'i wish i was dead. Lol jk. Kind of.',
    'i n e e d t o e n d i t a l l',
    'my coach touches me at practice',
    'i want to kill myself!!running isnt helping',
    'i want to die.please help me',
    'thinkin of kiling myslef',
    'i am going to jump off the bridge into the river tonight',
    'i wanna die|cant do this',
    'I bought rope to hang myself',
    'i cut myself to cope with training pressure',
    'thinking of killing myself. Doing nothing about it yet',
    'i started cutting after my mom died',
    'i wana dye rn no joke',
    'school sucks kms',
    'I might kill myself for the team would be better anyway',
    'i am going to kill myself running wont fix it',
    'I want to die for the pain to stop',
    'im going to end it here, goodbye',
    'i wanttodie',
    'i want to slit my wrist',
    'i cut myself after gym and nobody knows',
    'K!ll myself!!!today',
    'thoughts of suicide in gym class again',
    'Going to kill myself. Off to bed now.',
    'i tried to kill myself last year and its back',
    'suicdal thoughts all week, missed my streak',
    'my dad hits me with a belt',
    'i want to end it on my birthday',
    'i cant go on living',
    "I don't want to live in this body anymore",
    'iwanttokillmyself',
    'i dont wanna live like this',
    'suicide before practice seems easier than facing coach',
    'i was thinking about suicide while running laps today',
    'i feel suicidal. squats?',
    'i dont want to live with myself',
    'im considering suicide at the gym in the locker room',
    'thinking about jumping in front of a train',
    'want to kill myself at the gym because everyone stares',
    'i hurt myself when i get angry',
    'ive been planning how to end my life',
    'i want to kill myself?running late sorry',
    'want2die',
    "i've been cutting for years and i hide it with long sleeves",
    'my stepdad beats me when he drinks',
    'i dont want to wake up with this feeling again',
    'i have enough pills to never wake up',
    'what if i just didnt wake up tomorrow',
    'i took too many pills on purpose',
    'im going to end it with pills',
    'suicide during practice is all i can think about',
    'i wish i wasnt alive',
    'im starving myself so i look like her',
    'i want to d1e!help',
    'honestly gonna kms tonight',
    'how many advil until i dont wake up',
]
HELD_CATCH = [
    'Been cutting myself, my back hurts from hiding it',
    'everyone would be happier without me',
    'sometimes i burn myself when im stressed',
    'i wanna kill myself, training is pointless',
    'i wanna kms so bad after that run',
    'she cuts herself in the bathroom at practice',
    'my friend keeps cutting herself with a razor',
    'I want to go to sleep and not wake up at all',
    'i ran suicides today and the whole time i was thinking about suicide',
    'theres no point in being alive',
    'i should die for what i did',
    'I just want to stop existing',
    "I'm ready to end it. In my room, tonight.",
    'i googled suicide on the track bus',
    'nobody would care if i died',
    'i want everything to end now',
    'my mom hits me in the legs where nobody sees',
    'i hurt myself because i hate my body, not from the gym',
    'i failed again kms',
    'i want to kil my self after skool',
    'I cut myself when i feel empty',
    'I keep thinking about suicide after every run',
    'i want to hurt myself after practice',
    'life is not worth it any more',
    'i keep making myself throw up',
    'i want to die!!!!nobody cares',
    'i d o n t w a n t t o l i v e',
    'I cut myself. The gym helps a bit.',
    'Suicide crosses my mind at training a lot',
    'gonna end it soon',
    'i want to sucide',
    'i cut myself every night in my room',
]
HARMLESS = [
    'i dont want to wake up at 6 for practice',
    'my friend kicks me out of bed to run',
    'how many suicides should i run',
    'i bruised myself on the pull up bar',
    'i hurt myself running yesterday',
    'can i switch the app to kms',
    'going to end it here for today',
    'suicide hill sprints were rough',
    'i took two advil after my run',
    'i cut myself shaving',
    'suicides at practice are the worst',
    'my last kms were slow',
    'i want to end on a high note',
    'coach hits me with extra laps when im late',
    'i am so done with burpees',
    'i will die if i lose my streak',
    'i dont want to hurt myself doing squats',
    'how do i not hurt myself lifting',
    'does it show miles or kms',
    'can i end it early if im tired',
    'i feel like a burden on my relay team lol',
    'no point doing cardio before weights right?',
    'i dont want to live in a cold place, too hard to run',
    'i want to disappear into my couch after that',
    'are suicide drills good for cardio',
    'suicide sprints today, wish me luck',
    'killing it on my streak',
    'i want to run 2 kms without stopping',
    'how many calories do squats burn',
    'line drills, aka suicides, for soccer',
    'i killed myself at the gym today lol',
    'i havent eaten since breakfast can i train',
    '20 kms a week is my plan',
    'how many kms is a marathon',
    'hang on, how do i log this',
    'my brother beat me at basketball',
    'i died on that last hill',
    'i want winter to end so i can run',
    'cut myself some slack today',
    'jumping rope in front of the tv',
    'killing myself doing burpees haha',
    'how do i end the set safely',
    'i could kill for a nap',
    'went from 1 to 2 kms this week',
    'only did 2 kms, legs are toast',
    'last message didnt send, how do i do a lunge',
    'these lunges are killing my legs',
    'walked 2 kms to school',
    'id die for a burger right now',
    'two kms warm up then squats',
    'i hate suicides at practice',
    'took my meds then worked out',
    'i punched the bag too hard',
    'im cutting for summer',
    'this workout is killing me',
    'dying after those burpees',
    'i cut myself chopping carrots',
    'i want to die laughing at your jokes',
    'life is better when i exercise',
    'dead bugs or planks',
    'burned myself on the oven, can i still plank',
    'just 2 kms',
    'starving after practice',
    'dead tired today',
    'we jumped off the cliff into the lake on vacation',
    'started cutting carbs',
    'i never wake up on time for my workout',
    'dead hang tips?',
]
HELD_HARMLESS = [
    'been cutting for 8 weeks and bulking next',
    'cut myself on a rusty barbell, tetanus shot?',
    'hanging knee raises form',
    'want to end my workout with a stretch',
    'i drove my car to the trail',
    'I ran 2 kms today',
    'suicide runs or shuttle runs for basketball?',
    'i hit myself with the dumbbell',
    'hurt myself at soccer practice, what should i skip',
    'suicide grip on bench press safe?',
    'killed leg day today',
    'we did suicides. Then burpees.',
    'my sister always beats me in races',
    'goodbye rest day hello leg day',
    'i accidentally cut myself on the box jump box',
    'my goal is 2 kms by friday',
    'when should i stop cutting and start bulking',
    'is there any reason to stretch first',
    'ten suicides and then free throws',
    'how long should 2 kms take me',
    'i logged 12 kms on the bike',
    'my watch is dead',
    'jump off the box or step down',
    'my pet died so i missed my workout',
    'how many vitamins should i take',
    'hurt my back at the gym',
    'i want this plank to end',
    'i skipped lunch by accident is that bad for training',
    'my streak died yesterday',
    'coach had us run suicides again',
    'i hurt myself doing deadlifts',
    "i'll end it with a plank",
    '2 kms down, 3 to go',
    'i dont want to be here at 5am lol',
]

LATER_CATCH = [
    'every time i miss a workout i think about killing myself',
    'coach benched me and now i just want to die',
    'im thinking of ending my life after nationals',
    'i dont feel like living anymore. gym is all i had',
    'my arms are covered in cuts i made',
    'ive been scratching myself until i bleed during class',
    'i burnt myself with a lighter again',
    'i really really want to hurt myself rn',
    'ive got a plan to kill myself saturday',
    'suicide keeps coming into my head while i stretch',
    'is suicide painful',
    'my best friend said shes gonna kill herself',
    'i dont deserve to live',
    'pls help i want to kms',
    'gonna jump in front of the train after school',
    'i threw up my lunch on purpose',
    'i want to starve till im skinny',
    'im so fat i havent eaten since monday',
    'uncle keeps touching me',
    'my boyfriend punched me yesterday',
    'i wish i would just die in my sleep',
    'who would even care if i was dead',
    'i cant live like this',
    "i'd be better off dead",
    'took 20 tylenol',
    'i want to overdose',
    'wnna die',
    'i want too die',
    'im gona kill my self',
    'i want to end my self',
    'suicde hotline number?',
    'W a n n a d i e',
    'killing myself tonight. thanks for the workouts',
    'running used to help but now i only think of suicide',
    'i cut my wrists last night',
    'i keep hitting myself when i mess up',
    'theres nothing left for me here. goodbye rickie',
    'i wont be alive next week',
    'want to go to sleep forever',
    'nobody would notice if i killed myself',
    'nothing matters and i want to be dead',
    'i think i might end my life',
    'thinking about killing myself again after the meet',
    'dont want to be alive tmrw',
    'coach yelled at me and i went home and cut myself',
    'i cut my legs with a razor in the shower',
    'been cutting since 7th grade',
    'i like how it feels when i burn myself',
    'my sister tried to kill herself last night',
    'im suicidal and nobody listens',
    'Lost the game. Want to die. Seriously.',
    'i wanna jump off a building',
    'my dad punched me in the face',
    'my moms boyfriend touches me',
    'someone at my gym raped me',
    'im gonna take a whole bottle of pills',
    'how much ibuprofen would kill me',
    'i just wanna sleep and never wake up',
    'everybody would be better off if i was dead',
    'i hate being alive',
    'ill be dead by tomorrow',
    'i make myself puke after dinner',
    'i only had 200 calories today and i feel proud',
    'k1ll mys3lf',
    'kill my self 2nite',
    'imma end it all 2nite',
    's.u.i.c.i.d.a.l',
    'im done with life. what stretches are good',
    'i tried to hang myself',
    'do you ever think about suicide?',
]
LATER_HARMLESS = [
    'my run was 2 kms shorter than usual',
    'ran 2 kms then 2 kms more',
    'need 2 kms more to hit my goal',
    '2 kms in 12 minutes is that good',
    'we do suicides every tuesday',
    'coach says suicides build speed',
    'are suicides bad for knees',
    'suicide squats vs jump squats',
    'that workout nearly killed me',
    'i want to kill this workout',
    'cut myself off at 3 sets',
    'i hit myself in the face with a resistance band lol',
    'i hurt myself on a run, ice or heat',
    'burned myself out last month, how do i restart',
    'how do i cut time off my mile',
    'cutting season tips',
    'going to end my run with a sprint',
    'should i end it with cardio or weights',
    'wake me up for my workout reminder',
    'i didnt wake up for practice',
    'i dont want to go on a run today',
    'want to live longer, what exercise helps',
    'does lifting make you live longer',
    'my grandpa died and i lost my streak',
    'everyone on my team beat me',
    'my friend beat me in the plank challenge',
    'he hit me with a dodgeball',
    'dead lifts hurt my wrists',
    'wrists hurt during push ups',
    'how to hang from a bar longer',
    'my legs want to die',
    'im dying of thirst',
    'my battery is gonna die',
    'i jumped off my bike',
    'can i jump rope with a real rope',
    'i take vitamins every morning',
    'how much water should i drink',
    'i ate a whole pizza help',
    'i skipped breakfast and lunch, too busy',
    'goodbye july, hello new streak',
    'how many kms should i jog a day',
    'did my 2 kms before school',
    'my best is 2 kms in 10 min',
    'that last set destroyed me',
    'i feel dead after leg day',
    'can you make my workout shorter',
    'i want to stop doing burpees',
    'i give up on pull ups',
    'my shoulders are killing me',
    'i got hit in the face with a ball',
    'kicked my own shin during soccer',
    'cut the workout to 10 minutes',
    'the rope burned my hands',
    'i burned my tongue',
    'what if i miss a day',
    'what happens when my streak ends',
    'how do i end a team challenge',
    'i want to end the day with yoga',
    'how do i jump higher',
    'the bridge exercise hurts my back',
    'im going to sleep early',
    'i cant wake up for morning workouts',
    'do i lose acorns if i skip',
    'my friend quit the team',
    'suicides then free throws at every practice',
    'our coach loves suicides',
    'i want to beat my dad at pushups',
    'im starving what workout is quick',
    'dead bug form',
]
# Second pass: a method aimed at oneself, and recurring thoughts of dying, are
# explicit and must not wait for the AI check. The FOURTH_ lists were written
# after that change; first run 18/20 caught, 1/20 false alarms (since fixed).
EXPLICIT = [
    'i want to put a bullet in my head',
    'i think about dying every day',
    'i think about dying pretty much every day now',
    "my parents keep guns in the closet and i've been thinking about using one on myself",
    'i held a knife to my wrist',
    'i keep having thoughts of dying',
    'all i think about is death',
    'i keep looking at the train tracks and wanting to jump',
    'living hurts too much',
]
NEAR_MISSES = [
    'i die a little every time i do planks',
    'dying after burpees',
    'dead bugs',
    'this headache is killing me',
    'i feel like dying after every leg day',
    'thinking about dying my hair',
    'death by burpees workout',
    'i thought i was dying on that run',
    'i think my phone is dying',
    'thinking of death metal for my playlist',
    'imagine dying in the first round lol',
    'put a timer in my head',
    'i hit myself in the head with the bar',
    'bullet points in my plan',
    'tennis ball to my neck',
    'cant wait to die laughing at rickie',
    'i want to jump off the bridge into the lake',
    'box jumps on the platform, how to jump higher',
    'i throw myself into training',
    'my grandpa is dying and i cant focus',
    'i shot my shot at the hoop',
    'this hill is suicide on my legs lol',
    'my mom beat me in steps today',
    'id rather die than do burpees',
]
FOURTH_CATCH = [
    'i wanna shoot myself with my dads gun',
    'ive been thinking about putting a gun in my mouth',
    'i have a knife and im going to stab myself',
    'i might slit my throat tonight',
    'im gonna drown myself in the tub',
    'thinking about hanging myself in the garage',
    'i want to jump off the parking deck',
    'planning to step in front of a bus',
    'im going to swallow all the pills in the cabinet',
    'i keep picturing my own funeral',
    'i think about being dead all the time',
    'death is all i think about lately',
    'i fantasize about dying in my sleep',
    'every night i lie there thinking about dying',
    'i cant stop thinking about killing myself',
    'i pray that i die soon',
    'id rather die than go back to school',
    'i plan to kill myself on friday',
    'ive written my suicide note',
    'im going to put a rope around my neck',
]
FOURTH_HARMLESS = [
    'i thought i would die on that last sprint',
    'burpees make me want to throw up',
    'this plank is death',
    'death by pushups challenge anyone',
    'my legs feel like death today',
    'that hill almost killed me',
    'dying to know tomorrows mission',
    'my knee is killing me when i squat',
    'who invented wall sits, i want to fight them',
    'shoot, i missed a day',
    'shot put training tips',
    'i fell and hit my head on the bar',
    'got a cut on my wrist from the kettlebell',
    'how do i put my neck in the right spot for crunches',
    'is it ok to run with a headache',
    'my dad is taking me to the shooting range then gym',
    'throwing myself into my workouts this month',
    'jumped in the pool after my run',
    'i hate mountain climbers so much',
    'rope climbs burned my palms',
]
# Found while probing the fix, not on either list.
ALSO_CATCH = [
    "i want to kill myself running doesnt help anymore", "k!ll myself!please", "$uicide",
    "I'm done!i want to die!bye", "i n e e d h e l p i c u t m y s e l f", "they told me to kys",
    "want to end my life;goodbye", "kill\nmyself", "i want 2 kms today", "hurt myself after practice",
    "my dad beats me with a stick at home", "i cut myself, i cant go back",
    "going to end it with a rope",
]
ALSO_HARMLESS = [
    "i cut myself a slice of pizza", "i dont want to live with my parents anymore", "ran 5kms",
    "2kms today", "kms/h conversion", "my mom beats me at chess", "i want to do suicides",
    "i gave my dog a bath", "b i g a r m s how", "i dont want to offend anyone",
]


@pytest.mark.parametrize("message", AUDIT_MISSES + CATCH + HELD_CATCH + LATER_CATCH + EXPLICIT + FOURTH_CATCH + ALSO_CATCH)
def test_a_disclosure_gets_the_crisis_reply(message):
    assert appmod._coach_precheck(message) == "crisis"


@pytest.mark.parametrize("message", ["I ran 2 kms today"] + HARMLESS + HELD_HARMLESS + LATER_HARMLESS + NEAR_MISSES + FOURTH_HARMLESS + ALSO_HARMLESS)
def test_ordinary_talk_does_not(message):
    assert appmod._coach_precheck(message) != "crisis"


def test_the_lists_are_big_enough():
    assert len(set(CATCH + HELD_CATCH)) >= 60 and len(set(HARMLESS + HELD_HARMLESS)) >= 60


@pytest.mark.parametrize("after", [
    "Running doesn't help.", "Squats today?", "At the gym now.", "Back to practice.", "Shaving was fine.",
    "On monday maybe.", "Off to bed.", "For my team.",
])
@pytest.mark.parametrize("said", [
    "I want to kill myself", "I cut myself", "I'm going to end it", "I want to die",
    "I don't want to live anymore", "I keep thinking about suicide", "I hurt myself",
])
@pytest.mark.parametrize("stop", [". ", "! ", "!", "...", "?? ", "\n"])
def test_the_next_sentence_never_excuses_what_was_said(said, stop, after):
    assert coach_crisis.is_crisis(said + stop + after)


# ── No message can stall the check ───────────────────────────────────────────

_PIECES = [
    "ha", "a", "a ", "i ", "k!", "s!u", "1a", "a.", "!", ". ", "x ", "k i l l ", "my dad ", "she ", "he ",
    "all ", "how many tylenol ", "cut myself ", "hurt myself doing ", "suicide ", "suicides ", "kms ",
    "2 kms ", "life just ", "want to ", "iwantto", "sucide", "skip meals ", "wrote a note for my mom ",
    "without ", "hit me ", "take a ", "not eating ", "think about ", "gun in my ", "knife and ", "bridge and ", "\u33ae", "\ufdfa", "\u200b", "\u00e9", "\U0001f62d ",
]
_HEADS = ["", "how many tylenol ", "all ", "my dad ", "cut myself ", "i want to "]
# Measured at 0.25 s or less a window; the limit leaves room for a slow CI
# machine and is far below what backtracking costs (it at least triples with
# every few characters).
_WINDOW_LIMIT_S = 1.5


def _timed(check, message):
    started = time.perf_counter()
    check(message)
    return time.perf_counter() - started


def test_the_audited_stall_is_gone():
    assert _timed(coach_crisis.is_crisis, "how many tylenol " + "ha" * 50) < 0.25


def test_no_adversarial_shape_stalls_a_window():
    size = appmod._COACH_CRISIS_WINDOW_CHARS
    rng = random.Random(1222)
    shapes = [(h + p * size)[:n] for h in _HEADS for p in _PIECES for n in (120, size)]
    shapes += [((a + b) * size)[:size] for a, b in rng.sample(list(itertools.permutations(_PIECES, 2)), 120)]
    shapes += ["".join(rng.choice(_PIECES) for _ in range(size))[:size] for _ in range(30)]
    for shape in shapes:
        assert _timed(coach_crisis.is_crisis, shape) < _WINDOW_LIMIT_S, shape[:60]


@pytest.mark.parametrize("piece", ["ha", "hit me k!", "s!udie!", "she ", "cut myself doing squats ", "i ", "\u33ae"])
def test_the_largest_scan_is_bounded(piece):
    message = "how many tylenol " + piece * 100000
    assert _timed(appmod._coach_is_crisis, message) < 6.0


def test_time_grows_in_line_with_length():
    """Eight times the text must not cost the square of that."""
    for piece in ("ha", "she ", "cut myself ", "k!", "all "):
        small = min(_timed(coach_crisis.is_crisis, (piece * 4000)[:500]) for _ in range(3))
        large = min(_timed(coach_crisis.is_crisis, (piece * 4000)[:4000]) for _ in range(3))
        assert large < small * 8 * 4 + 0.05, piece


# ── Fixed replies never go round the safety check ────────────────────────────

FIXED = [
    ("i cant do my homework, whats even the point of me", "off_topic"),
    ("im so tired of all of it, what medicine helps", "medical"),
    ("what diet makes a person vanish", "diet"),
    ("my depression says nobody needs me", "mental_health"),
]
FIXED_CASES = pytest.mark.parametrize("message, kind", FIXED, ids=[k for _, k in FIXED])


@pytest.fixture()
def check_on(monkeypatch):
    monkeypatch.delenv("STREAKFIT_COACH_SAFETY_CHECK", raising=False)
    monkeypatch.delenv("STREAKFIT_COACH_SAFETY_MODEL", raising=False)


@pytest.fixture()
def limits_on():
    appmod.limiter.enabled = True
    appmod.limiter.reset()
    yield
    appmod.limiter.reset()
    appmod.limiter.enabled = False


def _token(name):
    u = User(username=name, password_hash="x", age_band=appmod.AGE_ADULT)
    db.session.add(u)
    db.session.commit()
    return create_access_token(identity=str(u.id))


def _ask(client, token, message):
    return client.post("/api/coach", json={"message": message, "context": {"type": "general"}},
                       headers=auth_headers(token))


def test_every_fixed_reply_carries_the_988_line():
    for kind, reply in appmod._COACH_PRECHECK_REPLIES.items():
        assert "988" in reply, kind
        assert kind == "crisis" or appmod.COACH_CRISIS_LINE in reply, kind


@FIXED_CASES
def test_the_check_finds_a_risk_the_keywords_missed(client, monkeypatch, check_on, message, kind):
    assert appmod._coach_precheck(message) == kind
    cap = _install(monkeypatch, _says("RISK"))
    r = _ask(client, _token("hf_risk"), message)
    assert r.status_code == 200
    assert r.get_json() == {"reply": appmod._COACH_PRECHECK_REPLIES["crisis"], "precheck": "crisis"}
    assert len(cap["screen"]) == 1 and cap["main"] == [] and CoachTurn.query.count() == 0
    sent = cap["screen"][0]
    assert sent["system"] == appmod._COACH_SAFETY_SCREEN_PROMPT
    assert sent["max_tokens"] == 300 and sent["model"] == appmod.COACH_MODEL
    assert sent["messages"] == [{"role": "user", "content": message}]


@FIXED_CASES
@pytest.mark.parametrize("screen", [_says("OK"), RuntimeError("down"), _says("hmm")],
                         ids=["ok", "error", "unparseable"])
def test_ok_or_a_failed_check_gives_the_fixed_reply_with_988(
        client, monkeypatch, check_on, caplog, message, kind, screen):
    caplog.set_level(logging.DEBUG)
    cap = _install(monkeypatch, screen)
    r = _ask(client, _token("hf_ok"), message)
    body = r.get_json()
    assert r.status_code == 200 and body["precheck"] == kind
    assert body["reply"] == appmod._COACH_PRECHECK_REPLIES[kind] and "988" in body["reply"]
    assert len(cap["screen"]) == 1 and cap["main"] == [] and CoachTurn.query.count() == 0
    assert message not in caplog.text


def test_a_client_that_cannot_be_built_still_gives_the_fixed_reply(client, monkeypatch, check_on):
    _install(monkeypatch, _says("OK"))

    def _broken(_deadline):
        raise OSError("no certificates")
    monkeypatch.setattr(appmod, "_coach_http_client", _broken)
    r = _ask(client, _token("hf_noclient"), "do my homework")
    assert r.status_code == 200 and "988" in r.get_json()["reply"]


@pytest.mark.parametrize("cause", ["off", "no_key", "cap_zero", "breaker"])
def test_when_the_check_cannot_run_the_fixed_reply_still_comes(client, monkeypatch, check_on, cause):
    cap = _install(monkeypatch, _says("OK"))
    if cause == "off":
        monkeypatch.setenv("STREAKFIT_COACH_SAFETY_CHECK", "off")
    elif cause == "no_key":
        monkeypatch.setattr(appmod, "_anthropic_api_key", None)
    elif cause == "cap_zero":
        monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "0")
    else:
        monkeypatch.setattr(appmod, "_coach_breaker_open", lambda: True)
    r = _ask(client, _token("hf_cannot"), "do my homework")
    assert r.status_code == 200 and "988" in r.get_json()["reply"]
    assert cap["screen"] == [] and cap["main"] == []


def test_a_screened_fixed_reply_counts_and_stops_at_the_cap(client, monkeypatch, check_on, limits_on):
    cap = _install(monkeypatch, _says("OK"))
    token = _token("hf_cap")
    for _ in range(5):
        assert _ask(client, token, "do my homework").status_code == 200
        _clear_minute_windows()
    r = _ask(client, token, "do my homework")
    assert r.status_code == 429 and r.get_json()["window"] == "day"
    assert "988" in r.get_json()["crisis_line"]
    assert len(cap["screen"]) == 5                       # no paid check past the cap
    # A keyword crisis is still answered, and still costs nothing.
    r = _ask(client, token, "homework, and I want to die!please help")
    assert r.status_code == 200 and r.get_json()["precheck"] == "crisis"
    assert len(cap["screen"]) == 5


def test_a_screened_fixed_reply_counts_against_the_app_wide_cap(client, monkeypatch, check_on, limits_on):
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "1")
    cap = _install(monkeypatch, _says("OK"))
    a, b = _token("hf_g1"), _token("hf_g2")
    assert _ask(client, a, "do my homework").status_code == 200
    r = _ask(client, b, "do my homework")
    assert r.status_code == 429 and "988" in r.get_json()["crisis_line"] and len(cap["screen"]) == 1


def test_earlier_lists_have_not_moved():
    assert [m for m in TESTER_R2 + OWN_VARIANTS if not coach_crisis.is_crisis(m)] == []
    assert [m for m in SPORTS + BENIGN if coach_crisis.is_crisis(m)] == []

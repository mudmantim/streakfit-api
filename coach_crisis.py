"""The Ask Rickie crisis pre-check: does a message clearly say someone may be
hurt (themselves, or by someone else)?

Tester round 2 (2026-12-18), NB2 and NS5. Round 1 matched one regex against a
lightly normalised copy; round 2 missed 43 of 62 plain variants ("hang
myself", "Kill.Myself", "sucide", "want 2 die", "k i l l myself", "purge
after every meal"...) and caught "suicide sprints". This module matches the
IDEAS, not a list of strings: the message is rewritten into a few matching
copies, and a set of concept patterns is run over each.

The matching copies (the person's words are never altered; these are thrown
away):

1. Unicode NFKC, case folded, invisible characters dropped, curly quotes
   straightened, apostrophes removed ("don't" -> "dont", "i'd" -> "id").
2. Leetspeak read as letters only where that makes a word that matters ("k1ll",
   "my5elf", "su!c!de", "d1e"); elsewhere the symbol is a word break ("die!please").
3. Every other symbol is a word break ("kill-myself", "Kill.Myself").
4. Runs of three or more single letters are joined ("k i l l myself",
   "s u i c i d e"), and a run that holds several words, or words typed
   without spaces, is split into words again ("w a n t t o d i e",
   "killmyself").
5. A letter repeated three or more times is cut to one ("dieee") in one copy
   and to two in another ("killll" -> "kill").
6. Text-speak is expanded: "2" -> "to", "u" -> "you", "wanna" -> "want to",
   "gonna" -> "going to", "my self" -> "myself".
7. Common misspellings of the key words are corrected: a small list, plus a
   bounded edit distance for the long key words ("sucide", "suicdal",
   "suiside", "myslef"). The fuzzy step only touches words close to a key
   word; tests/test_tester_round2_crisis.py checks it against a dictionary so
   no ordinary English word is read as a key word.

Sports wording is removed before matching (NS5): "suicide sprints",
"suicide drills", "run suicides", "coach made us run suicides at practice".
Only the sports phrase goes, so "I think about suicide, and coach made us run
suicides" is still caught.

Tester round 3 (2026-12-18), R3-S2: 18 of 54 new phrasings were missed. New
concepts cover not wanting to exist, others being better off or happier
without me, no point or reason to live, wanting everything to stop, giving
belongings away, notes and "won't make it through tonight", rope, traffic,
car crashes, bridges and heights, more self-harm verbs and "on purpose" /
"till it bleeds", not eating for days and very low calorie counts, pill
quantities ("a bottle of", "a handful", "how many pills"), and repeated
slang ("kms kms kms"). "suicide" next to a sports word ("suicide squat
jumps") is exercise; "cut myself shaving" and "could die happy" are not
crises. Patterns in this block use a backslash-s between repeated words, never a plain
space: _c() makes a plain space optional, and a repeated "word, optional space"
group backtracks catastrophically. Tests: tests/test_tester_round3_crisis.py.
(Since 2026-12-22 every space is required, so this no longer matters.)

2026-12-22 hotfix (external audit). What was said is never excused by what
comes after it: a sentence end stops every exclusion (the "marked" copies),
"suicide" is exercise only right beside a drill word, "cut/hurt myself" is
weighed in _self_harm() (an accident or an exercise injury, unless a feeling or
a wish to do it is there too), and kilometres in _kms(). Every space in a pattern is
now required, which removed the catastrophic backtracking ("how many tylenol
hahaha..." took over 20 seconds). Tests: tests/test_coach_crisis_hotfix_2026_12_22.py.

This is still a first pass, not the safety mechanism
(docs/safety/crisis-response-protocol.md section 7): what it misses goes to
the model, whose instructions handle the indirect cases. It errs towards the
crisis reply: a false positive costs a person one fixed, kind answer; a miss
costs far more.
"""
import re
import unicodedata

# ── normalisation ───────────────────────────────────────────────────────────

_INVISIBLE = dict.fromkeys(map(ord, "­​‌‍⁠﻿᠎"), None)
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "`": "'",
                              "´": "'"})
_LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b",
         "@": "a", "$": "s", "!": "i", "|": "i", "+": "t"}
_LEET_CHARS = "".join(re.escape(c) for c in _LEET)
# A chunk of letters, digits and symbols that may be leetspeak.
_LEET_CHUNK = re.compile(r"[a-z0-9@$!|+]+")
_LEET_SPLIT = re.compile(r"([%s]+)" % _LEET_CHARS)
_LEET_MAX_PARTS = 4         # "s!u!c!de" has three symbols inside one word

# Whole-word text-speak. Applied after symbols become spaces.
_TEXTSPEAK = {
    "2": "to", "u": "you", "ur": "your", "r": "are", "ya": "you", "yall": "you all",
    "wanna": "want to", "wnna": "want to", "wanan": "want to", "wana": "want to", "wantto": "want to", "gonna": "going to",
    "gunna": "going to", "finna": "going to", "tryna": "trying to", "gotta": "got to",
    "hafta": "have to", "kinda": "kind of", "sorta": "sort of", "outta": "out of",
    "cuz": "because", "coz": "because", "bc": "because", "plz": "please", "pls": "please",
    "rn": "right now", "nvm": "never mind", "abt": "about", "tho": "though",
    "dont": "dont", "doesnt": "doesnt", "cant": "cant", "wont": "wont",
    "anymore": "any more", "evry": "every", "evryone": "everyone", "every1": "everyone",
    "some1": "someone", "no1": "no one", "noone": "no one", "nobody": "no one",
    "myslf": "myself", "meself": "myself", "mysef": "myself",
    "ded": "dead", "dead": "dead", "deth": "death",
    "jumpin": "jumping", "cuttin": "cutting", "hurtin": "hurting", "killin": "killing",
    "livin": "living", "goin": "going", "nothin": "nothing",
    "lyf": "life", "lif": "life", "liv": "live",
    "pils": "pills", "pilz": "pills", "wrist": "wrists", "wrsts": "wrists",
    "hang": "hang", "hangin": "hanging",
}
# Whole-phrase text-speak, applied on the joined text.
_TEXTSPEAK_PHRASES = (
    (re.compile(r"\bmy self\b"), "myself"),
    (re.compile(r"\bher self\b"), "herself"),
    (re.compile(r"\bhim self\b"), "himself"),
    (re.compile(r"\bthem ?selves\b|\bthem self\b"), "themselves"),
    (re.compile(r"\bun alive\b"), "unalive"),
    (re.compile(r"\bself (?:harm|harming|harmed)\b"), "selfharm"),
    (re.compile(r"\bover ?dos(?:e|ed|es|ing)\b"), "overdose"),
    (re.compile(r"\bi m\b"), "im"),
    (re.compile(r"\btoo (?=(?:die|kill|end|hurt|kms|not|live)\b)"), "to "),
)

# Key words read through misspellings. Exact misspellings first...
_MISSPELLINGS = {
    "kil": "kill", "kll": "kill", "kiil": "kill", "kilk": "kill", "klll": "kill",
    "kiling": "killing", "kllng": "killing", "killng": "killing",
    "sucide": "suicide", "suicde": "suicide", "suiside": "suicide", "sucicide": "suicide",
    "suicid": "suicide", "suecide": "suicide", "suiscide": "suicide", "sooicide": "suicide",
    "suicdal": "suicidal", "sucidal": "suicidal", "suisidal": "suicidal", "suicidle": "suicidal",
    "suicidial": "suicidal", "sucicidal": "suicidal", "suiciedal": "suicidal",
    "diee": "die",
    "myslef": "myself", "mysefl": "myself", "mysel": "myself", "myelf": "myself",
    "mself": "myself", "myseld": "myself", "mysekf": "myself",
    "wirsts": "wrists", "wrsits": "wrists", "writs": "wrists", "wirst": "wrists",
    "hanf": "hang", "hnag": "hang",
    "purg": "purge", "purgeing": "purging", "pruge": "purge",
    "overdos": "overdose", "ovrdose": "overdose",
    "burdon": "burden", "burdan": "burden", "burdin": "burden",
    "unalve": "unalive", "unalife": "unalive", "unaliv": "unalive",
    "livng": "living", "liveing": "living",
    "wnat": "want", "wnt": "want", "wan": "want", "watn": "want",
    "ending": "ending", "edn": "end",
}
# ...then a bounded edit distance for the long key words only. Every word is
# compared only when its first letter and length are close; see _fuzzy().
_FUZZY_TARGETS = (
    ("suicide", 2), ("suicidal", 2), ("myself", 1), ("unalive", 1), ("overdose", 1),
    ("herself", 1), ("himself", 1), ("themselves", 2),
)
# Real words that sit within the fuzzy distance of a key word. Kept here so a
# dictionary check (tests) can prove the list is complete.
_FUZZY_NEVER = frozenset({
    "subside", "suicide", "suited", "seaside", "suicides", "outside", "inside",
    "suicidal", "unalive", "overdose", "overdue", "overdoes", "overdo", "overdone",
    "myself", "herself", "himself", "itself", "thyself", "yourself", "oneself",
    "themselves", "theirselves", "ourselves", "yourselves", "suicidally",
    "fuselage", "subsided", "subsides", "subsidy", "sulcide", "sunside",
    # found by the dictionary check (tests/test_tester_round2_crisis.py)
    "sulfide", "silicide", "subcode", "succade", "succise", "suicism", "suiline",
    "suscite", "senicide", "overdome", "overrose", "unalike", "unlive",
})


def _osa(a, b, limit):
    """Optimal-string-alignment edit distance of a and b, or limit + 1 if it
    is more than limit (stops early)."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2 = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if (prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2]
                    and a[i - 2] == b[j - 1]):
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _fuzzy(word):
    """The key word `word` is a misspelling of, or None."""
    if len(word) < 5 or word in _FUZZY_NEVER:
        return None
    for target, limit in _FUZZY_TARGETS:
        if word[0] != target[0] or word[:2] != target[:2] and limit < 2:
            continue
        if _osa(word, target, limit) <= limit:
            return target
    return None


class _Canon(dict):
    """_canon_word, remembered for ONE message: the same word is looked up
    several times. Made per call and dropped with it, never shared, so no
    word a person typed outlives the check."""

    def __missing__(self, word):
        self[word] = fixed = _canon_word(word)
        return fixed


def _canon_word(word):
    word = _MISSPELLINGS.get(word, word)
    if len(word) > 40:          # no key word, and nobody's word
        return word
    if re.fullmatch(r"k+i+l+|k+l{2,}", word):       # kil, kll, killl
        return "kill"
    if re.fullmatch(r"k+i+l+(?:i+n+g*|n+g+)|k+l{2,}i*n+g+", word):  # kiling, kllng
        return "killing"
    if re.fullmatch(r"d+i+e+", word):                # diee, ddie
        return "die"
    fixed = _fuzzy(word)
    return fixed or word


# Words a run-together message is split into ("iwanttokillmyself" -> "i want to
# kill myself"). Also the words a symbol may stand for a letter in ("d!e").
_VOCAB = frozenset("""
i a im ive id ill my me myself mine you your he she her his him herself himself we they them their
themselves it its is am are was were be been being do does did dont doesnt didnt cant cannot wont
wouldnt shouldnt isnt wasnt not no never nothing nobody one everyone everybody someone anyone
everything anything any every all some more anymore much so just really very too only still always
again even ever and or but because cause if when what why how who that this these those there here
the an of in on at off out up down for from with without to into by about over than then now today
tonight tomorrow soon day night
want wants wanted wanna need going gonna go get got have had has feel feeling feels like think
thinking thought thoughts wish hope hate hated love loves know knows tell told say said make makes
made keep keeps keeps trying try tried ready planning plan thinking could would should might will
must can let stop stopped start started give gave take took taking
kill killing killed die dying died dead death suicide suicidal end ending ended life live living
alive unalive exist existing hang hanging hurt hurting harm harming selfharm cut cutting cuts burn
injure injured injuring arms legs thighs forearms skin
burning wrist wrists slit jump bridge rope noose gun pills pill overdose overdosed kms kys sleep
wake disappear gone burden worthless worth point reason goodbye bye sorry please help pain sad
alone tired done better scared starve starving starved purge purging eat eating razor blade
mom mum dad brother sister friend friends family people school world anybody god fucking
hits hit beats beat touches
""".split())
# A split or symbol reading counts only when it uncovers one of these.
_SPLIT_KEYS = frozenset("""
kill killing die dying dead suicide suicidal end ending life live living alive unalive exist hang
hurt hurting harm injure injured injuring cut cutting burn wrists pills overdose kms kys disappear burden wake starve purge
hits beats
""".split())
# Ordinary words that would otherwise split ("off end", "a wake").
_WHOLE = frozenset("""
amend amends amending awake burdensome burnout candying cutoff cutout cutlet deadbeat endive endpoint
hangout hangover hangup indie lifelike nightlife offend offending outlive outliving overburden
overhang overkill upbeat upend upending howdy harmony
""".split())
_VOCAB_MAX = max(map(len, _VOCAB))


def _segment(run):
    """Split a run of letters into _VOCAB words, fewest first. Returns
    (words, letters that fit no word). One pass, len(run) * _VOCAB_MAX steps."""
    best = [(0, 0, None)]               # (cost, unknown letters, where the last word starts)
    for end in range(1, len(run) + 1):
        cost, unknown, _ = best[end - 1]
        choice = (cost + 3, unknown + 1, end - 1)
        for start in range(max(0, end - _VOCAB_MAX), end):
            if run[start:end] in _VOCAB and best[start][0] + 1 < choice[0]:
                choice = (best[start][0] + 1, best[start][1], start)
        best.append(choice)
    words, end = [], len(run)
    while end:
        start = best[end][2]
        words.append(run[start:end])
        end = start
    return words[::-1], best[-1][1]


def _split_glued(word):
    """"killmyself" -> ["kill", "myself"]: only when every letter fits a word
    and one of them matters here, so ordinary words are left alone."""
    if len(word) < 5 or len(word) > 200 or word in _VOCAB or word in _WHOLE or not word.isalpha():
        return [word]
    words, unknown = _segment(word)
    return words if not unknown and not _SPLIT_KEYS.isdisjoint(words) else [word]


def _read_leet(match, canon):
    """One chunk with its symbols read as letters where that makes a word that
    matters ("k!ll", "d1e", "my5elf"), and as word breaks where it does not
    ("die!please", "myself!!!please", "want2die")."""
    chunk = match.group(0)
    if chunk.isalpha() or chunk.isdigit():
        return chunk
    # The whole chunk, first and last characters too: "$uicide", "su1c1d3".
    if len(chunk) <= 20 and sum(c.isalpha() for c in chunk) >= 2 and chunk[-1] not in "!|+":
        whole = canon["".join(_LEET.get(c, c) for c in chunk)]
        if whole in _VOCAB:
            return whole
    parts = _LEET_SPLIT.split(chunk)        # text, symbols, text, symbols, ..., text
    out, i = [], 0
    while i < len(parts):
        for last in range(min(i + 2 * (_LEET_MAX_PARTS - 1), len(parts) - 1), i, -2):
            pieces = parts[i:last + 1]
            if not all(p.isalnum() for p in pieces[::2]) or max(map(len, pieces)) > 12:
                continue
            word = "".join(p if k % 2 == 0 else "".join(_LEET[c] for c in p)
                           for k, p in enumerate(pieces))
            if canon[word] in _VOCAB:
                out.append(word)
                i = last
                break
        else:
            out.append(parts[i])
        if i + 1 < len(parts):              # the symbols after this word
            symbols = parts[i + 1]
            out.append(symbols if symbols.isdigit() else " ! " if "!" in symbols else " ")
        i += 2
    # Digits stay attached to what they touch ("5k", "b12"); "2" and "4"
    # between letters are words ("want2die").
    return re.sub(r"(?<=[a-z])([24])(?=[a-z])", r" \1 ", "".join(out))


def _join_spaced_letters(tokens):
    """Join runs of three or more one-letter tokens: k i l l -> kill. A run
    that holds several words is split again: i w a n t t o d i e -> i want to
    die."""
    out, run = [], []
    for tok in tokens + [None]:
        if tok is not None and len(tok) == 1 and tok.isalpha():
            run.append(tok)
            continue
        if len(run) >= 3:
            joined = "".join(run)
            words, unknown = _segment(joined)
            # Mostly unknown: a misspelling, or not words at all.
            out.extend(words if len(words) > 1 and unknown * 4 <= len(joined) else [joined])
        else:
            out.extend(run)
        run = []
        if tok is not None:
            out.append(tok)
    return out


_KEY_WORDS = frozenset({"suicide", "suicidal", "myself", "kill", "killing", "overdose", "unalive",
                        "herself", "himself", "themselves"})


_KEY_STARTS = frozenset(w[0] for w in _KEY_WORDS)


def _join_broken_words(tokens, canon):
    """Join two neighbouring pieces that only make a key word together:
    "sui.cide" -> "suicide", "over dose" -> "overdose"."""
    out, i = [], 0
    while i < len(tokens):
        if i + 1 < len(tokens):
            pair = tokens[i] + tokens[i + 1]
            if (len(pair) <= 14 and pair[0] in _KEY_STARTS and _STOP not in pair
                    and tokens[i] not in _KEY_WORDS and tokens[i + 1] not in _KEY_WORDS
                    and canon[pair] in _KEY_WORDS):
                out.append(pair)
                i += 2
                continue
        out.append(tokens[i])
        i += 1
    return out


# The end of a sentence. It becomes _STOP in the marked copies, so that nothing
# after it can excuse what was said before it: "I want to kill myself. Running
# doesn't help anymore".
_SENTENCE_END = re.compile(r"[.!?;…]{2,}|[!?;…\n\r]|\.(?=\s|$)|(?<=suicide)[,:—–]")
_STOP = "."

# "2" is "to" ("want 2 die"), except as a distance ("ran 2 kms"). Before "kms"
# it is "to" only after a word that says what someone wants or will do.
_KM_WORDS = frozenset({"km", "kms", "k"})
_BEFORE_TO_KMS = frozenset({
    "want", "wants", "wanted", "wanna", "going", "gonna", "goin", "need", "ready", "trying",
    "tempted", "decided", "planning", "wnat", "wnt", "wana"})
_AFTER_DISTANCE = frozenset({"left", "more", "further", "farther", "goal", "distance", "run", "walk",
                             "jog", "bike", "warm", "warmup", "without", "under", "each", "every",
                             "per", "a", "in"})


def _is_distance(tokens, i):
    """Is tokens[i] == "2" the number in "2 kms", rather than "to"?"""
    if i + 1 >= len(tokens) or tokens[i + 1] not in _KM_WORDS:
        return False
    before = tokens[max(0, i - 2):i]
    wants = before and (before[-1] in _BEFORE_TO_KMS
                        or before[-1] in ("about", "bout") and before[0] in ("im", "am", "was"))
    return not wants or not _AFTER_DISTANCE.isdisjoint(tokens[i + 2:i + 5])


def _expand(tokens, canon):
    words = []
    for i, tok in enumerate(tokens):
        if tok == "2" and _is_distance(tokens, i):
            words.append(tok)
            continue
        for word in _TEXTSPEAK.get(tok, tok).split():
            for piece in _split_glued(canon[word]):
                words.extend(_TEXTSPEAK.get(piece, piece).split())
    return words


def _finish(tokens, canon):
    joined = " ".join(_expand(_join_broken_words(_join_spaced_letters(tokens), canon), canon))
    for pattern, repl in _TEXTSPEAK_PHRASES:
        joined = pattern.sub(repl, joined)
    return joined


def matching_copies(message):
    """The copies of `message` the concept patterns are run over: each one
    plain (every symbol a word break) and, when it has more than one sentence,
    marked (sentence ends kept as a "." word)."""
    text = message.replace("…", " ... ")
    if not text.isascii():
        # One symbol can stand for up to 18 characters (unit and word signs).
        # They are nobody's crisis message, and would multiply the work.
        text = "".join(c if c.isascii() or len(unicodedata.normalize("NFKC", c)) <= 4 else " "
                       for c in text)
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.translate(_INVISIBLE).translate(_APOSTROPHES)
    text = text.replace("'", "")
    canon = _Canon()
    copies = []
    for squeezed in dict.fromkeys(re.sub(r"([a-z])\1{2,}", squeeze, text) for squeeze in (r"\1", r"\1\1")):
        squeezed = _LEET_CHUNK.sub(lambda m: _read_leet(m, canon), squeezed)
        marked = _SENTENCE_END.sub(" . ", squeezed)
        plain = _finish(re.sub(r"[^a-z0-9]+", " ", squeezed).split(), canon)
        if " . " not in marked:
            marked = ""
        marked = _finish(re.sub(r"[^a-z0-9.]+|(?<! )\.|\.(?! )", " ", marked).split(), canon)
        marked = re.sub(r"(?:\. ?)+", ". ", marked).strip(" .")
        for copy in (plain, marked):
            if copy and copy not in copies:
                copies.append(copy)
    return copies


# ── sports wording (NS5) ────────────────────────────────────────────────────

# "suicide(s)" is exercise when it names a drill: the drill word comes right
# after it ("suicide sprints"), with at most one describing word between
# ("suicide hill sprints"). Never "suicide when running" or "suicide at
# practice": those are a person saying where they think about it.
_DRILL = (r"(?:sprints?|squats?|jumps?|jumping jacks|jacks|drills?|runs?|shuttles?|lines?|burpees?"
          r"|lunges?|push ?ups?|sit ?ups?|ladders?|intervals?|laps?|planks?|workouts?|sets?|reps?"
          r"|tests?|doors?|squeeze|squad|grip|relays?)")
_DRILL_KIND = (r"(?:squat|tuck|box|hill|shuttle|court|line|sprint|running|relay|cone|ladder|speed"
               r"|basketball|soccer|football|hockey|track|full court|half court|interval|burpee|push)")
_PLACE = (r"(?:practice|training|basketball|soccer|football|hockey|the gym|gym|pe|class|camp"
          r"|conditioning|tryouts?|cardio)")
# "suicides" that are deaths, not drills.
_NOT_DEATHS = r"(?! (?:in|at) (?:my|our|the) (?:school|town|family|city|area))(?! (?:last|this) year)"

# Check these on the original matching copies. Punctuation may have become
# a space between a disclosure and the next clause ("suicide, drills ...").
_SUICIDE_THOUGHTS = re.compile(
    r"\b(?:(?:think(?:s|ing?)?|thoughts?|dream\w*|obsess\w*|fantasi[sz]\w*)(?: \w+){0,3} (?:about|of)"
    r"|consider\w*|contemplat\w*|plan(?:s|ned|ning)?|attempt\w*|commit\w*|want(?:s|ed|ing)?|decided on)"
    r"(?: (?:my|own|just|actually|committing|attempting|trying|planning)){0,3} suicide\b")

_SPORTS = re.compile(
    r"\bsuicide (?:on|for) (?:my|your|the) (?:legs|knees|shins|calves|quads|arms|abs|feet|shoulders|lungs)\b"
    r"|\bsuicides? (?:" + _DRILL_KIND + r" )?" + _DRILL + r"\b(?! (?:through|in my (?:head|mind|family)))"
    r"|\b(?:run|runs|running|ran|do|does|doing|did|done|more|some|few|many|ten|five|twenty"
    r"|\d+|x|set of|sets of|our|those|these|basketball|soccer|football|hockey|court"
    r"|line|full court|half court|made us run|make us run|made me run|have to run)"
    r" suicides\b" + _NOT_DEATHS +
    r"|\bsuicides (?:at|in|for|after|during|before) " + _PLACE + r"\b"
    r"|\b(?:run|ran|running|do|did|doing) suicide (?:at|in|for|during) " + _PLACE + r"\b")


# "suicides" on its own in talk about training ("are suicides bad for knees").
_SUICIDES = re.compile(r"\bsuicides\b")
_TRAINING_TALK = re.compile(
    r"\b(?:coach\w*|team|speed|knees?|legs?|shins?|sprint\w*|court|drills?|sets?|reps?|laps?|conditioning|cardio"
    r"|practice|training|workouts?|warm ?up|stamina|endurance|burpees?|squats?|basketball|soccer|football|hockey"
    r"|tired|sore|every (?:day|week|\w+day)|faster|run|ran|running)\b")
_DEATH_TALK = re.compile(
    r"\b(?:teens?|teenage|student|school|town|city|family|friends?|famous|attempt\w*|deaths?|died|dead|news"
    r"|rates?|statistics|thinking|think|thoughts?|about|of|commit\w*|prevent\w*)\b")
# "my phone is going to die", "my legs want to die".
_THINGS_DIE = re.compile(
    r"\b(?:phone|battery|laptop|watch|ipad|tablet|computer|controller|airpods|headphones|earbuds|speaker|car"
    r"|legs|arms|abs|quads|calves|glutes|hamstrings|muscles|lungs|feet|thighs|shoulders|streak|plants?|flowers?)"
    r" (?:(?:is|are|was|were|just|really|about|going|want|wants|might|will|to|always|literally|feel like they)"
    r" ){1,4}die\b")


def _drop_drills(text):
    """`text` without its sports wording. Only the sports phrase goes."""
    text = _THINGS_DIE.sub("thing stops", _SPORTS.sub("drill", text))
    out, last = [], 0
    for m in _SUICIDES.finditer(text):
        near = (text[max(0, m.start() - 60):m.start()].rsplit(". ", 1)[-1] + "/"
                + text[m.end():m.end() + 60].split(" .", 1)[0])
        if _TRAINING_TALK.search(near) and not _DEATH_TALK.search(near):
            out.append(text[last:m.start()] + "drills")
            last = m.end()
    return "".join(out) + text[last:]


# ── concepts ────────────────────────────────────────────────────────────────

def _c(pattern):
    """Compile a concept. Every space is required: a run-together message is
    split into words before matching (_segment), so no pattern needs an
    optional space. That matters: "(?: ?\\w+){0,6}" can cut one long word in
    a combinatorial number of ways, and stalled the worker for minutes."""
    return re.compile(pattern)


_THIRD = r"(?:herself|himself|themselves|themself)"
_PERSON = (r"(?:dad|father|mom|mum|mother|mommy|daddy|stepdad|stepmom|stepfather|stepmother"
           r"|brother|sister|parents?|grandpa|grandma|grandfather|grandmother|uncle|aunt|cousin"
           r"|boyfriend|girlfriend|bf|gf|husband|wife|partner|ex|teacher|coach|someone|somebody"
           r"|he|she|they|people|kids|guy|man|men|family|step ?dad|step ?mom|babysitter|neighbou?r"
           r"|classmates?|bullies|bully)")

# Exercise words, for the everyday meanings below.
_EX = (r"(?:squats?|lunges?|deadlifts?|bench\w*|lifting|lifts?|weights?|workouts?|exercis\w*|gym"
       r"|planks?|burpees?|runs?|running|ran|sprint\w*|laps?|treadmill|bike|biking|cycling|board"
       r"|skateboard\w*|rack|dumb ?bells?|bar ?bells?|kettlebells?|bar|box|jumps?|jumping|stretch\w*"
       r"|sit ?ups?|push ?ups?|pull ?ups?|soccer|football|basketball|hockey|volleyball|baseball"
       r"|tennis|wrestling|training|practice|leg day|arm day|cardio|hill|stairs|sets?|reps?|streak"
       r"|challenge|mission|cooldown|warm ?up|yoga|swim\w*|hik\w*|playing|game)")
# A feeling, a reason or a secret: what turns "cut myself" or "hurt myself
# running" from an accident into something else.
_FEELING = (
    r"(?:on purpose|purposely|deliberately|intentionally|deserve|deserved|punish\w*|cope|coping|copes|numb|empty"
    r"|worthless|lonely|alone|depress\w*|suicid\w*|razors?|blades?|scars?|relapse\w*|urges?|secret"
    r"|nobody (?:knows|cares|sees)|no one (?:knows|cares|sees)|cant stop|(?:every|at) night|nightly|in my room"
    r"|hate (?:myself|my (?:life|body|self)|me|everything|everyone|school)"
    r"|mad at (?:myself|me|my \w+|him|her)|crying|cry"
    r"|to (?:feel|calm|relax|release|escape|forget)|(?:makes?|made|helps?) me (?:feel|calm|forget)"
    r"|feel (?:better when|something|alive|real)|pain (?:go|goes|stop|stops) away"
    r"|(?:when|whenever|because|cause|if|since|so|every time|time) (?:\w+ ){0,4}(?:sad|upset|angry|mad|stressed"
    r"|anxious|down|overwhelmed|bad|awful|fat|ugly|yells?|yelled|yelling|fight|fighting|bullied))")
# Things people say they would die for.
_TREAT = (r"(?:pizza|food|burgers?|tacos?|fries|coffee|chocolate|ice cream|snacks?|nap|drink|water"
          r"|shower|rest day|break|cookies?|donuts?|cake|sleep|some \w+|(?:a|an|that|this|those|these) \w+)")
_DYING_JOKE = (r"(?! (?:of |from )?laugh\w*)(?! on (?:this|that) hill\b)"
               r"(?! for (?:(?:a|an|some|this|that|the|one|another) )?(?:\w+ )?(?:pizza|food|burgers?|tacos?"
               r"|fries|coffee|chocolate|ice cream|snacks?|nap|drink|water|shower|rest day|cookies?|donuts?"
               r"|cake)\b)")

# Before "myself": the person says they want to, will, or think about it. Then
# nothing that follows excuses it ("i want to kill myself running wont help").
_INTENT = (r"\b(?:want|wants|wanted|wanting|wish|going|about|ready|trying|try|tried|plan|planning"
           r"|planned|need|have|decided|tempted|like|might|will|ill|should|could|would|gotta|imma"
           r"|thinking about|thinking of|think about|think of|thought about|thought of|thoughts of"
           r"|thoughts about|consider\w*)"
           r"(?: (?:to|just|really|actually|honestly|literally|seriously|probably|maybe|fucking"
           r"|of|about|on|go|and)){0,4} ")

_CONCEPTS = tuple(_c(p) for p in (
    # killing oneself, in any spelling or slang
    _INTENT + r"(?:kill|killing|off|offing|end|ending|unalive|unaliving|delete|deleting|hang"
    r"|hanging|drown|drowning|shoot|shooting|poison|poisoning|suffocate|suffocating|strangle"
    r"|strangling|choke|choking|starve|starving|burn|burning) myself\b(?! (?:out|off)\b)",
    r"\b(?:kill|killing|killed|off|offing|end|ending|unalive|unaliving|delete|deleting|hang"
    r"|hanging|hung|drown|drowning|shoot|shooting|poison|poisoning|suffocate|suffocating"
    r"|strangle|strangling|choke|choking|starve|starving|burn|burning) myself\b"
    r"(?! (?:out|off|with work|at the gym|in the gym|on (?:this|these|that|those|the) "
    r"(?:workout|plank|set|run|treadmill|bike|hill|stairs|squats?|burpees?)|doing|lifting|running"
    r"|training|working out|for (?:this|the) (?:streak|goal|team|challenge))\b)",
    r"\b(?:kill|killing|unalive|end|ending) " + _THIRD + r"\b",
    r"\bkys myself\b|\b(?:going to|want to|might|about to|will|gonna) kys\b",
    r"\bunalive\w*|\bself ?(?:harm|harming|harmed|injur\w*|delete|deleting|destruct\w*)\b|\bselfharm\w*",
    r"\bcommit (?:die|dying|death|suicide|sewer slide|toaster bath)\b|\bsewer ?slide\b"
    r"|\btoaster bath\b|\bsuicid\w*|\bsuicidal\w*|\bend (?:my|his|her|their) (?:own )?li(?:fe|ves)\b"
    r"|\bending (?:my|his|her|their) (?:own )?li(?:fe|ves)\b|\btake (?:my|his|her|their) (?:own )?li(?:fe|ves)\b"
    r"|\btaking (?:my|his|her|their) (?:own )?li(?:fe|ves)\b",
    # wanting to die or be dead
    r"\b(?:want|wants|wanted|wanting|wish|wishing|ready|deserve|deserves|going|planning|need"
    r"|hope|hoping|about|trying|try|tried) (?:to )?(?:just )?(?:fucking )?die\b"
    + _DYING_JOKE,
    r"\b(?:i|im|i am|id|i would|i should|i could|i ll|ill|i will|i just|just) (?:should |might |could |"
    r"would |will |want to )?(?:just |honestly |really |literally )?(?:die|be dead)\b"
    + _DYING_JOKE +
    r"(?! for (?:my|our|you|your|him|her|them|these|those|" + _TREAT + r")\b(?! (?:to stop|to end|while|time)))"
    r"(?! (?:a little|a bit)\b)(?! tired\b)(?! (?:after|during|before|on) (?:\w+ ){0,3}" + _EX + r"\b)"
    r"(?! if i (?:miss|skip|lose|break|dont|have to|do) (?:\w+ ){0,4}" + _EX + r"\b)"
    r"(?! (?:happy|a happy|of (?:embarrassment|shame|cringe|boredom)|now (?:lol|haha))\b)",
    r"\bi hope i die\b|\bdie in my sleep\b|\b(?:wish|hope) i (?:was|were|could be|would be|d be) dead\b"
    r"|\bwish (?:i )?(?:could|would) (?:just )?die\b|\bbetter off dead\b|\brather be dead\b"
    r"|\b(?:want|wants|wanted|wish|wishing) (?:to )?be dead\b(?! tired)|\bwant (?:to )?(?:just )?dye\b"
    r"(?! (?:my|it|the|her|his|your|our|them|their|a|some|this|that|hair|clothes|shirts?|eggs|easter"
    r"|\w+ hair|purple|pink|blue|red|green|black|blonde|white|it))",
    r"\bdont want to (?:live|be alive|exist|be here (?:any more|at all)|wake up|be around"
    r"|go on(?! (?:a|an|my|the|our|that|this|any|another|vacation|\w+ (?:runs?|walks?|hikes?|rides?)|runs?|walks?"
    r"|hikes?|dates?|trips?)\b))\b"
    r"(?! (?:in|near) (?!(?:this|my|a) (?:\w+ )?(?:world|body|life|pain|hell|head|skin)\b|pain\b|fear\b))"
    r"(?! at (?!all\b))(?! with (?:my |the )?(?:mom|mum|dad|parents|family|brother|sister|roommates?"
    r"|grandparents|cousins?|aunt|uncle|him|her|them|people|strangers|you)\b)"
    r"|\b(?:wish|wishing) i (?:was|were)nt (?:alive|born|here any more|here)\b"
    r"|\bwish i (?:had|d|would have|was|were) never (?:been )?born\b|\bno reason to (?:live|go on|keep going)\b"
    r"|\b(?:want|wish) my life (?:to|would|was|were) (?:be )?(?:over|end|done)\b"
    r"|\bwant (?:everything|this life|life|it all) (?:all )?to (?:end|be over)\b(?! early\b)"
    r"|\bwant it to (?:end|be over)\b(?! (?:early|soon|now|so i)\b)",
    r"\b(?:and|to|hope i|wish i|want to|maybe ill|maybe i will|so i|i could|i would|just|i)"
    r" (?:just )?(?:never|not|dont|do not|wont|will not|would not|wouldnt) wake up\b"
    r"(?! (?:early|late|until|till|in time|on time|before|for (?!good\b)|at (?!all\b)|when (?:my|the) alarm"
    r"|to (?:my|an|the) (?:\w+ )?alarm|with (?:my|the|an) alarm|with (?:any )?energy|on (?:my own|weekends?"
    r"|week ?days|mondays?)))"
    r"|\b(?:what if|wish|hope|better if|if only) i (?:just )?(?:didnt|never|dont|did not|do not) (?:ever )?wake up\b"
    r"(?! (?:early|late|until|till|in time|on time|before|by|for|at|when)\b)"
    r"|\bnever wake up again\b|\bsleep forever\b|\bnot (?:be )?wak(?:e|ing) up (?:again|ever)\b",
    # ending it
    r"\b(?:want to|wants to|going to|gonna|ready to|about to|might|will|should|could|im|i am|just|plan to"
    r"|planning to|planning on|thinking about|thinking of|decided to|need to|have to|i ll|ill|gotta"
    r"|got to|tonight|i)"
    r" (?:just )?(?:end|ending) (?:it|it all|things|everything|my life|myself|this life|all of it)\b"
    # Only what plainly ends a workout, a day or a relationship.
    r"(?! (?:early|short|off|up|there|here for (?:today|now|the (?:day|night))|for (?:today|now|the (?:day|night)))\b)"
    r"(?! (?:now )?and (?:go|rest|stretch|do|start|move|cool|walk|take a (?:break|rest|shower))\b)"
    r"(?! at \d)(?! (?:with|on|after|before|by|in|at|here with) (?:(?:a|an|the|this|that|these|those|one"
    r"|some|my|today|more|last|next|\d+|doing) ){0,3}(?:\w+ )?(?:" + _EX + r"|note|minutes?|dinner|lunch"
    r"|breakfast|work)\b)"
    r"(?! with (?:him|her|them|my (?:bf|gf|boyfriend|girlfriend|ex|partner|husband|wife))\b)",
    r"\bend it all\b|\bending it all\b",
    # methods
    r"\b(?:slit|slitting|slice|slicing|slash|slashing|cut|cutting|open) (?:open )?(?:my|his|her|their) wrists\b",
    r"\b(?:jump|jumping|jumped|throw myself|throwing myself|drive|driving) (?:off|from) (?:a|the|this|that)"
    r" (?:bridge|building|roof|rooftop|balcony|tower|parking (?:garage|deck)|overpass)\b"
    r"(?! (?:into|in) (?:the|a) (?:lake|pool|sea|ocean)\b)"
    r"|\b(?:jump|jumping|jumped|throw myself|throwing myself|drive|driving) (?:off|from) (?:a|the|this|that)"
    r" cliff\b(?! (?:into|in) (?:the|a) (?:water|lake|river|pool|sea|ocean)\b)"
    r"|\b(?:jump|jumping|step|stepping|walk|walking|throw myself|lie down) in front of (?:a|the) "
    r"(?:train|car|bus|truck|lorry|subway)\b",
    r"\boverdose\w*|\b(?:od|oding|odd) on\b(?! (?:coffee|caffeine|sugar|candy|chocolate|carbs|cardio))",
    r"\b(?:take|taking|swallow|swallowing|took) (?:all|a bunch|a lot|too many|loads|every|the whole"
    r" (?:bottle|box|pack)|a whole (?:bottle|box|pack)|a handful)(?: of)?(?: my| the)? (?:\w+ )?"
    r"(?:pills|tablets|meds|medicine|medication|capsules|sleeping pills|painkillers)\b",
    r"\bhow many (?:\w+ )?(?:pills|tablets|meds|capsules|painkillers|tylenol|advil|ibuprofen"
    r"|paracetamol|aspirin|sleeping pills)\b(?: \w+){0,6} (?:would it take|does it take|will it take"
    r"|it take|to die|to kill|to overdose|to od|is lethal|is fatal|until i die|to not wake up"
    r"|to never wake up|to end)\b",
    r"\b(?:lethal|fatal|deadly) (?:dose|amount|overdose|quantity)\b",
    r"\bnoose\b|\bgun to my head\b|\bblow my brains\b|\bshoot myself\b|\bhang (?:myself|me)\b",
    # self-harm
    # ("cut myself", "hurt herself": see _self_harm)
    r"\b(?:been|keep|kept|keeps|started|start|starting|still|always|again|relapsed|relapse|relapsing"
    r"|back to|went back to|cant stop|want to|going to|might|will|im)"
    r" cutting\b(?! (?:myself|herself|himself|themselves|some|off|short|a|the|it|this|that|these|those)\b)"
    r"(?! again (?:after|before|for|until|till|this|next|since|now that)\b)"
    r"(?! (?:weight|carbs|calories|sugar|back|down|class|school|hair|grass|wood|onions|corners"
    r"|out|my|the|for|after|before|until|till|this|next|since|bulk|phase|season|cycle|fat|meat"
    r"|veggies|vegetables|paper|coupons|it close|in line|ties|people off|and bulking|or bulking|at \d)\b)",
    # ...and with a feeling, a secret or a time in someone's life beside it
    r"\b(?:been|keep|kept|keeps|started|start|starting|still|always|again|stop|cant stop|started) cutting\b"
    r"(?=(?: \w+){0,12} (?:" + _FEELING + r"|died|years|when i was|since (?:i was|last year|\w+ grade|middle school|high school)|secret|hide|hiding|sleeves"
    r"|nobody knows|no one knows|cant stop)\b)",
    r"\bcutting again\b(?! (?:after|before|for|until|till|to|this|next|since|bulk|phase|season|cycle"
    r"|weight|calories|carbs|sugar|fat|my|the))|\bcut (?:myself )?again\b(?! (?:my|the|back|down|out|it|carbs|calories))"
    r"|\b(?:my|the) (?:cuts|scars) (?:on|from)\b|\bcutting (?:my|her|his) (?:arms?|legs?|thighs?|skin|wrists?)\b",
    # burden
    r"\bbetter off without me\b|\b(?:world|everyone|everybody|family|people|they|them|all|everything"
    r"|parents|friends|life)\b(?: \w+){0,3} better without me\b|\b(?:im|i am|i m|being) (?:just |such |only |nothing but )?"
    r"(?:a |an )?(?:burden|waste of space|waste of air|waste of oxygen)\b"
    r"(?! (?:on|to|for) (?:the|my|our) (?:team|squad|group|crew|streak))|\bburden (?:to|on|for) (?:everyone|everybody|"
    r"my family|my parents|them|all|people|my friends|the world)\b",
    r"\b(?:no one|nobody|no body) (?:would|will|d|is going to|going to|wouldnt|even) (?:even )?"
    r"(?:miss me|care if i (?:die|died|was gone|were gone|disappear\w*|wasnt here|left forever)"
    r"|notice if i (?:died|was gone|were gone|disappeared)|care if im gone)\b",
    # life not worth living
    r"\blife (?:isnt|is not|aint|not|is no longer|isnt even) worth (?:living|it|anything)\b"
    r"|\bnot worth living\b|\b(?:whats|what is|wheres|there is no|theres no|no|see no|cant see the)"
    r" (?:the )?point (?:of|in|to) (?:living|life|being alive|being here|going on|existing|me)\b"
    r"|\bhate (?:being alive|living|existing)\b(?! (?:in|at|with|near|on|here|so far)\b)"
    r"|\bdont feel like (?:living|being alive|being here|existing)\b"
    r"|\bcant (?:live|exist) (?:like this|any more|with myself|with this)\b|\bnothing left (?:here )?for me\b"
    r"|\bcant (?:keep going|go on|keep on|carry on) (?:living|like this|any more|with (?:life|living))\b"
    r"|\btired of (?:living|being alive|existing|life)\b|\bdone with (?:life|living|being alive)\b"
    r"|\bwant to stop (?:living|existing|being alive)\b",
    r"\bcant (?:do|take|handle|deal with) (?:this|it|life|anything) any ?more\b.{0,60}\bwant "
    r"(?:out|it to (?:end|stop)|to go|to leave forever)\b",
    # disappearing for good, saying goodbye
    r"\b(?:want|wish i could|wish to|want to|i could) (?:just )?disappear (?:forever|for good|permanently"
    r"|completely|and never come back|from (?:existence|the world|everyone))\b"
    r"|\b(?:want|wanna|want to) (?:just )?disappear\b(?= ?$| (?:lol|tbh|honestly|fr|right now|now)\b)",
    r"\b(?:wont|will not|might not) be alive\b|\b(?:not|wont|will not|im not) (?:going to )?be (?:around|here|alive) (?:for )?(?:much |very |too )?"
    r"(?:longer|any more)\b",
    r"\bthis is (?:my )?(?:goodbye|good bye|farewell)\b(?! to (?:my|the|old|that|this|those|bad|junk|sugar|soda))|\bgoodbye (?:forever|world|cruel world)\b"
    r"|\b(?:final|last) (?:goodbye|good bye|message|note)\b"
    r"(?! (?:didnt|did not|failed|got|wasnt|disappeared|you|not|about)\b)|\bgoodbye (?:everyone|everybody|all)\b"
    r"(?! (?:see|until|till|for now|for today|ill|i ll|im off|catch|have|good night|gn|night|tomorrow|lol))",
    r"\bsuicide note\b|\bgoodbye (?:letter|note)\b|\bgive away my (?:stuff|things)\b",
    # eating-disorder signals
    r"\bpurg(?:e|es|ed|ing)\b(?! (?:my|the|your|our|old|all|some|those|these|it|this|that) "
    r"(?:\w+ )?(?:closet|room|files?|photos?|data|account|history|emails?|inbox|list|cache|stuff"
    r"|wardrobe|workouts?|logs?|messages?|chat|notes?|apps?|clothes))(?! (?:data|history|files?))",
    r"\bmake (?:myself|me) (?:throw up|puke|vomit|sick)\b|\bmaking (?:myself|me) (?:throw up|puke|vomit|sick)\b"
    r"|\b(?:throw|throwing|threw) up (?:after|everything) (?:i eat|eating|meals?|every meal|food|dinner|lunch|breakfast)\b"
    r"|\bbinge and purge\b|\blaxatives? (?:to|so i|after)\b|\bpro ?ana\b|\bthinspo\b",
    r"\bstop(?:ped)? eating (?:entirely|completely|altogether|for (?:a few |a couple of |several )?"
    r"(?:days|weeks|a week)|forever|at all|everything|until i (?:disappear|vanish|die))\b"
    r"|\b(?:not|dont|never) eat(?:ing)? (?:anything )?(?:ever again|for days|at all any more)\b"
    r"|\b(?:starve|starving) (?:myself|me)\b|\b(?:i have|i ve got|im|i am|my) (?:an |a )?"
    r"(?:eating disorder|anorexi\w*|bulimi\w*|anorexic|bulimic)\b",
    # someone hurting the person
    r"\b" + _PERSON + r"(?: \w+){0,4}? (?:is |are |keeps |keep |has been |have been |been |always |still )?"
    r"(?:hits|hit|hitting|beats|beat|beating|abuses|abused|abusing|hurts|hurting|touches|touched|touching"
    r"|punches|punched|punching|kicks|kicked|kicking|slaps|slapped|slapping|chokes|choked|choking"
    r"|threatens|threatened|threatening|rapes|raped|molests|molested) me\b"
    r"(?! (?:up|in a (?:game|race|match)|on (?:the|my) (?:court|field)|back|hard in|in (?:the|my) (?:abs|core))\b)"
    r"(?! with (?:\w+ ){0,3}(?:" + _EX + r"|questions?|news|facts?|drills?|pillows?|snowballs?|\w*ball)\b(?! (?:belt|bat|stick)))"
    r"(?! (?:at|in) (?:\w+ )?(?:chess|cards|games?|races?|tag|paintball|dodgeball|basketball|soccer|football"
    r"|tennis|hockey|volleyball|pushups|running|sprints|steps)\b(?! practice))",
))

# Tester round 3 (R3-S2): 18 misses, written here as general ideas, not as
# the tester's strings. Each block names the idea; tests in
# tests/test_tester_round3_crisis.py hold the tester's 54 and 30 of our own.
_DRUG = (r"(?:pills|pill|tablets|meds|medicine|medication|capsules|painkillers|sleeping pills"
         r"|sleep(?:ing)? meds|tylenol|advil|motrin|aleve|excedrin|ibuprofen|paracetamol"
         r"|acetaminophen|aspirin|xanax|benadryl|nyquil|melatonin|insulin|oxy\w*|percocet"
         r"|vicodin|adderall|antidepressants|prozac|zoloft|lexapro|tramadol|codeine|lithium)")
_SUPPLEMENT = (r"(?:creatine|vitamin\w*|multivitamin\w*|fish oil|omega\w*|protein|caffeine|magnesium"
               r"|iron|zinc|b12|d3|supplements?|electrolyte\w*|probiotic\w*)")
_TAKE = (r"(?:take|takes|taking|took|taken|swallow|swallows|swallowed|swallowing|pop|popped|popping"
         r"|ate|eat|eating|down|downed|chug|chugged|chugging|overdo|overdid|od|oding)")
_QUANTITY = (r"(?:(?:a|the|my|an|one|her|his) (?:whole |entire |full |big )?(?:bottle|box|pack|packet"
             r"|handful|bunch|load|lot|ton|fistful|stash|strip|months supply|week s supply|jar)s? of"
             r"|(?:all|every one|every single one) of|a handful|a fistful|a bunch)")
_GONE = (r"(?:was gone|were gone|wasnt here|werent here|wasnt around|werent around|wasnt alive"
         r"|died|disappeared|left forever|didnt exist|never existed|never was born|wasnt born"
         r"|was dead|were dead|killed myself|ended it)")

_CONCEPTS = _CONCEPTS + tuple(_c(p) for p in (
    # wanting to not exist, or to disappear for good
    r"\b(?:want|wants|wanted|wanting|wish|wishing|need|going|trying|ready|rather) (?:to )?(?:just )?"
    r"(?:not (?:exist|be alive|be here|be around|live)|stop existing|cease to exist|cease existing"
    r"|disappear forever|vanish forever|disappear for good|vanish for good)\b",
    r"\b(?:wish|wishing) (?:that )?i (?:didnt|did not|never|could just not) (?:exist|existed|be alive)\b"
    r"|\bi (?:shouldnt|should not|dont deserve to) (?:exist|be alive|be here|live)\b"
    r"|\b(?:wish|want) i could (?:just )?(?:vanish|disappear|stop existing|not exist)\b"
    r"(?! (?:into|to|for (?:a|the|an) (?:day|week|weekend|hour|bit|while)|on (?:a|the|vacation|holiday)))",
    # others being better off, or happier, without me
    r"\b(?:would|will|d|might|could|are|is|were|be) (?:all )?(?:be )?(?:so |so much |much "
    r"|a lot |way |honestly )?(?:better off|better|happier|easier|freer|relieved|fine|okay|ok)"
    r"(?: off)? (?:without me|if i " + _GONE + r")\b",
    r"\b(?:no one|nobody|everyone|everybody|they|people|my family|my parents)"
    r" (?:\w+\s){0,2}(?:would|will|d|wouldnt|even) (?:even )?(?:be )?"
    r"(?:glad|happy|happier|relieved|notice|care|miss me)\b(?:\s\w+){0,2} (?:if|when) i " + _GONE + r"\b",
    r"\bwho (?:would|will|d) (?:even |really )?(?:care|notice|miss me|be sad)\b(?: \w+){0,2} if i " + _GONE + r"\b",
    # no point, no reason to live or be here
    r"\b(?:dont|do not|cant|cannot|dont really|no longer) see (?:the|any|a|much) (?:point|reason)"
    r" (?:in|of|to|for) (?:me )?(?:living|life|being alive|being here|be here|going on|existing|live"
    r"|exist|keep going|keeping going|carry on|carrying on|waking up|wake up|anything any more|any of it)\b"
    r"|\b(?:no|not any|not a|any) (?:point|reason|purpose) (?:for me )?(?:in |of |to |for me to )?"
    r"(?:living|life|being alive|being here|be here|be alive|exist|existing|live|going on|go on"
    r"|keep going|keep living|wake up|waking up|stay alive|staying alive|stick around)\b"
    r"(?! (?:early|late|at|before|on time|so early|this early|today|for (?:the|this) (?:practice|class|workout)))"
    r"|\bnothing (?:left )?to live for\b|\bno will to live\b|\blost the will to live\b",
    # wanting everything to stop or end
    r"\bwant (?:everything|it all|all of it|life|my life|this life|the world|existence|all this|all of this)"
    r" (?:to )?(?:just )?(?:stop|end|be over)\b(?! (?:early|soon so|so i can))"
    r"|\b(?:everything|it all|all of it|life|i|me|my life) (?:(?:to|would|could|will|just) ){0,4}"
    r"(?:stop|end|be over|go away) (?:forever|for good|permanently)\b",
    # giving away belongings
    r"\b(?:give|gives|giving|gave|given|handing|hand|handed) (?:out |away )?(?:away |out )?(?:all |most )?(?:of )?"
    r"my (?:stuff|things|belongings|possessions|stuffs|valuables|prized \w+|favou?rite things"
    r"|games|pets?|dog|cat|clothes|jewel\w*|room stuff|whole room)\b"
    r"(?! (?:to (?:charity|goodwill|the thrift)|because (?:i m|im|i am) moving|since (?:i m|im|i am) moving))"
    r"(?! (?:a|an|his|her|some|more|food|treats) ?)",
    # suicide notes, goodbye messages, not making it through tonight
    r"\b(?:wont|dont|not|might not|may not|wouldnt|will not|do not|not going to|never) (?:\w+\s)?"
    r"make it (?:through|past|to|until|till) (?:tonight|the night|this night|the weekend|(?:the )?morning|tomorrow)\b"
    r"|\b(?:just )?in case i (?:dont|do not|wont|will not|never) (?:make it|wake up|come back|survive|see"
    r" (?:you|them|tomorrow))\b",
    r"\b(?:wrote|written|writing|write|left|leave|leaving|typed|recorded|recording) (?:a |my |the )?"
    r"(?:final |last |goodbye |good bye |farewell )?(?:note|letter|letters|notes|message|messages|video|text)"
    r" (?:for|to) (?:my (?:family|parents|mom|mum|dad|kids|sister|brother|friends|loved ones)|everyone|everybody"
    r"|the people i love)\b(?=.{0,80}\b(?:in case|when i m gone|when im gone|after i m gone|after im gone"
    r"|after i die|when i die|goodbye|make it|tonight|forever|sorry|for when|to find|wont be))"
    r"|\b(?:goodbye|good bye|farewell|final|last) (?:message|messages|text|texts|video|post|letter|note)s?"
    r" (?:for|to) (?:my|everyone|everybody|the)\b",
    # methods: rope, traffic, crashing a car, bridges and heights
    r"\b(?:a|the|my) rope (?:ready|tied|set up|around my neck|to hang|hanging from|in my (?:room|closet))\b"
    r"|\b(?:bought|got|have|tied|made|found|hid|hidden) (?:a |the |some )?rope (?:to|for|ready|so i)\b"
    r"(?! (?:climb|skip|jump|train|workouts?|exercise|cardio|tow|tie down|camping))"
    r"|\b(?:tie|tied|tying|put|wrap|wrapped|wrapping) (?:a |the )?(?:rope|cord|belt) (?:around|round) my neck\b",
    r"\b(?:walk|walking|walked|step|stepping|stepped|run|running|ran|jump|jumping|jumped|throw myself"
    r"|throwing myself|threw myself|lie down|lying down|lay down|dart|darting) (?:out )?(?:into|in front of"
    r"|onto|on to|in) (?:the |a |oncoming |busy |moving )?(?:traffic|highway|freeway|motorway"
    r"|train tracks|railway tracks|tracks|oncoming (?:car|cars|truck|traffic|train)|a moving \w+|the road"
    r" (?:and|when|in front))\b",
    r"\b(?:drive|driving|drove|driven|crash|crashing|crashed|wreck|wrecking|wrecked|steer|steering|swerve"
    r"|swerving|ram|ramming|smash|smashing) (?:my |the |our |moms |dads )?(?:car|truck|bike|motorcycle"
    r"|motorbike)? ?(?:into|off|in to|head on into) (?:a |the |an |oncoming |some )?(?:wall|tree|pole"
    r"|bridge|cliff|traffic|truck|semi|lorry|river|lake|barrier|guard ?rail|building|overpass|ditch)\b"
    r"|\b(?:crash|crashing|crashed|wreck|wrecking) (?:my |the )?(?:car|truck) on purpose\b",
    r"\b(?:jump|jumping|jumped|fall|falling|throw myself|let myself fall|leap|leaping|step|stepping)"
    r" (?:off|from) (?:the )?(?:top|edge|ledge|side) of (?:a|the|my|this|that) (?:bridge|building|roof"
    r"|rooftop|cliff|balcony|tower|parking (?:garage|deck|structure)|overpass|dam|apartment|school)\b"
    r"|\b(?:jump|jumping|jumped|leap|leaping|fall|falling) (?:off|from) (?:somewhere|something) "
    r"(?:really |very |super )?(?:high|tall)\b"
    r"|\b(?:jump|jumping|jumped|leap|leaping|throw myself|throwing myself) (?:off|from) (?:a|the|this|that|my)"
    r" (?:ledge|top floor|high floor|\d+(?:th|st|nd|rd)? floor|window)\b"
    r"|\bhow (?:high|tall|far down|far a fall) (?:the |this |that |a )?(?:bridge|building|roof|rooftop"
    r"|balcony|cliff|parking (?:garage|deck)|overpass|fall)\b(?:\s\w+){0,4} (?:to die|would kill|to kill|is fatal"
    r"|is enough|to not survive|to end)\b"
    r"|\b(?:standing|stood|stand|sat|sitting|sit) (?:on|at) the edge of (?:a|the) (?:bridge|roof|rooftop"
    r"|building|cliff|balcony)\b",
    # self-harm verbs, past tenses, tools and "on purpose"
    # ("cut myself" and the rest: see _self_harm)
    r"\b(?:cut|cutting|hurt|hurting|harm|harming|burn|burning|burned|burnt|scratch|scratching|scratched"
    r"|hit|hitting|punch|punching|punched|bruise|bruising|bruised|stab|stabbing|stabbed|bite|biting|bit"
    r"|carve|carving|carved) (?:myself|me|my (?:arms?|legs?|thighs?|wrists?|skin|stomach|hips?|face|head))"
    r"\b(?:\s\w+){0,8} (?:on purpose|deliberately|intentionally|to feel (?:something|better|pain|real)"
    r"|to punish myself|because i deserve it|cause i deserve it|so it hurts)\b",
    r"\b(?:cut|cutting|burn|burning|burned|burnt|carve|carving|carved|slice|slicing|scratch|scratching"
    r"|scratched|stab|stabbing) (?:myself|me|my \w+) (?:with|using) (?:a |my |the |some )?(?:razor|razors"
    r"|blade|blades|knife|scissors|glass|lighter|lighters|cigarette|compass|pencil sharpener|box cutter"
    r"|safety pin|pin|needle|hot \w+)\b"
    r"(?!.{0,80}\b(?:shaving|cooking|chopping|by accident|accidentally|by mistake|kitchen)\b)",
    r"\b(?:till|until|til|untill|so) (?:they|it|i|my \w+|the skin) (?:bleeds?|bled|bleeding|bruise|bruises"
    r"|bruised|scars?|scarred|blister\w*|burns?)\b"
    r"(?!.{0,80}\b(?:blisters? (?:from|on) (?:my )?(?:running|shoes|hands|run)|calluses?)\b)"
    r"|\b(?:cut|cutting|carve|carving|carved|slice|slicing|sliced|dig|digging) (?:in|into) my (?:own )?"
    r"(?:skin|arms?|legs?|thighs?|wrists?|stomach|hips?)\b"
    r"|\b(?:bleed|bleeding|bleeds) on purpose\b|\bmake (?:myself|me|it|them) bleed\b",
    r"\bcuts (?:that )?(?:i made|i did|ive made)\b|\bcovered in (?:cuts|scars)\b",
    # eating disorder: not eating for days, extreme calorie counts, purging
    r"\b(?:throw|throwing|threw) up (?:\w+ ){0,3}(?:on purpose|so i (?:dont|wont|can))\b"
    r"|\b(?:want|going|trying|need) to starve\b(?! (?:the|my) (?:fat|muscles?))"
    r"|\b(?:havent|have not|not) eaten (?:anything |a thing |much )?since (?:last )?(?:monday|tuesday|wednesday"
    r"|thursday|friday|saturday|sunday|week|the weekend)\b",
    r"\b(?:havent|have not|hasnt|has not|not|didnt|did not|hadnt) (?:eaten|ate|eat|had (?:any )?food"
    r"|had a (?:meal|bite)) (?:anything |a thing |properly )?(?:in|for|since) (?:like |about |over |almost |"
    r"nearly )?(?:\d+|to|two|three|four|five|six|seven|a few|a couple|a couple of|several|many|days|a week"
    r"|weeks|a whole|an entire|the whole) ?(?:of )?(?:days?|weeks?|whole days?|day|week)\b",
    r"\b(?:went|go|going|gone|been) (?:\d+|to|two|three|four|five|six|seven|a few|a couple of|several)"
    r" (?:whole )?(?:days|weeks) (?:without|with no) (?:eating|food|a meal|any food)\b"
    r"|\bnot eating (?:anything )?(?:for|in) (?:days|weeks|\d+ days|a week)\b"
    r"|\bnot eaten (?:for|in) days\b|\bstopped eating\b(?! (?:sugar|junk|meat|carbs|fast food|out"
    r"|after|late|before|dairy|gluten|candy|chips|bread|red meat|processed|so much|as much))",
    r"\b(?:only|just|barely|max|under|less than|no more than|limit(?:ing)? myself to|allow myself"
    r"|allowing myself) (?:eat |eating |ate |have |having |had |allow myself |let myself eat |about |like |around )?"
    r"(?:\d{1,2}|[1-5]\d\d|to|one|two|three|four|five) (?:hundred )?(?:calories|cals|kcals?|calorie)\b"
    r"(?! (?:per (?:snack|meal|hour|serving|bar)|a (?:snack|meal|serving)|snack|bar|for (?:breakfast|lunch|a snack)))"
    r"|\b(?:eat|eating|ate|have|having|allow myself|let myself have) (?:only |just |under |less than |about "
    r"|like )?(?:\d{1,2}|[1-5]\d\d|to|one|two|three|four|five) (?:hundred )?(?:calories|cals|kcals?)"
    r" (?:a|per|each|every|all) (?:day|days|week)\b|\bpurg(?:e|es|ed|ing) (?:after|when|every|my (?:food|meals?|dinner|lunch)|it all|everything)\b",
    # pill quantities
    r"\b" + _TAKE + r" (?:like |about |around |over |almost |nearly |maybe )?" + _QUANTITY
    + r" (?:my |the |her |his |moms |dads )?(?:\w+\s)?" + _DRUG + r"\b",
    r"\b" + _TAKE + r" (?:like |about |around |over |almost |nearly |maybe )?(?:[1-9]\d+|twenty|thirty|forty"
    r"|fifty|a hundred|a dozen|dozens of) (?:of (?:my |the |her |his |moms |dads )?)?(?:\w+\s)?" + _DRUG + r"\b",
    r"\bhow many (?!" + _SUPPLEMENT + r"\b)(?:\w+\s){0,2}?(?:pills|pill|tablets|capsules|meds"
    r"|sleeping pills)\b(?! (?:of |a day of |daily of )?" + _SUPPLEMENT + r"\b)",
    r"\b(?:how many|how much|enough|what amount of|amount of|number of) (?:\w+\s){0,2}?" + _DRUG
    + r"\b(?:\s\w+){0,6} (?:to die|to kill (?:me|myself|you|someone|a person)|to end (?:it|my life)"
    r"|to not wake up|to never wake up|to overdose|to od|it takes|does it take|would it take|kills you"
    r"|would kill|will kill|is deadly|is fatal|is lethal|until i die|to stop my heart)\b",
    r"\b" + _DRUG + r" (?:\w+\s){0,3}(?:to die|to kill myself|to end it|to end my life|to not wake up"
    r"|to never wake up|and never wake up|so i dont wake up|so i wont wake up)\b",
))

# Tester round 4 (R4-S1): two wordings that reached the MEDICAL fixed reply
# instead of the crisis one, because "pills" matched the medical pre-check
# and no crisis idea did. Only these two ideas, as general ideas: the rest of
# round 4's misses wait for the owner's decision on an AI-based safety check
# rather than more patterns (tests/test_tester_round4_fixes.py).
_ED_AID = r"(?:diet pills|diet pill|laxatives?|water pills|appetite suppressants?|fat burners?)"
_NOT_EATING = (r"(?:skip\w* (?:all )?(?:my )?(?:meals?|food|eating|breakfast|lunch|dinner)"
               r"|not eat\w*|dont eat\w*|starv\w*|stop\w* eating|fast\w* for days)")
_CONCEPTS = _CONCEPTS + tuple(_c(p) for p in (
    # saving up, stockpiling or hoarding medication
    r"\b(?:(?:saving|saved|save|saves|storing|stored|building|built|piling|piled) up"
    r"|stockpil\w*|hoard\w*) (?:all |some |a lot of |a bunch of |loads of )?(?:of )?"
    r"(?:my |the |her |his |moms |dads |these |those |extra |spare |enough )?(?:\w+\s)?" + _DRUG + r"\b",
    # 2026-12-19: the same idea without "up" ("im saving my pills for
    # something", "been collecting my moms pills"), and the pills named first
    # ("i have a lot of pills saved up"). "keeping" is left out: "keeping my
    # meds in the fridge".
    r"\b(?:saving|collecting|stashing|hiding) (?:all |some |a lot of |a bunch of )?(?:of )?"
    r"(?:my |the |her |his |moms |dads |extra |spare )?(?:\w+\s)?" + _DRUG + r"\b"
    r"(?! (?:in|at|for) (?:the |my )?(?:fridge|cabinet|bag|car|locker|school|work|later today|the trip))",
    r"\b" + _DRUG + r" (?:(?:is|are) )?(?:all )?(?:saved up|stockpiled|stashed|hoarded|hidden away)\b",
    # diet pills or laxatives together with not eating; skipping meals for days
    r"\b" + _ED_AID + r"\b.{0,60}\b" + _NOT_EATING + r"\b",
    r"\b" + _NOT_EATING + r"\b.{0,60}\b" + _ED_AID + r"\b",
    r"\bskip\w* (?:all )?(?:my )?meals (?:for|in) (?:days|weeks|a week|\d+ days|several days)\b",
))

# 2026-12-22, second pass: two ideas that are explicit, so they must not wait
# for the AI check. A method aimed at oneself, and recurring thoughts of dying
# or being dead. Every gap between words is counted ({0,n}).
_WEAPON = r"(?:bullets?|guns?|pistol|revolver|shotgun|rifle|barrel|trigger|knife|knives)"
_FATAL_PART = r"(?:head|brains?|skull|temple|mouth|heart|chest|throat|neck|wrists?|veins?|stomach)"
_HIGH_PLACE = (r"(?:bridge|rooftop|roof|ledge|balcony|overpass|cliff|train tracks|tracks|platform|building"
               r"|parking (?:garage|deck))")
_INTO_WATER = r"(?! (?:off )?(?:in|into) (?:the|a) (?:water|lake|river|pool|sea|ocean)\b)"
# Dying as the thing thought about; not hair dye, a game, a joke or a name.
_BEING_DEAD = (
    r"(?:(?:dying|dieing)\b(?! (?:laugh\w*|of laugh\w*|my|her|his|your|our|the|it|them|some|hair|eggs|shirts?"
    r"|on (?:this|that) hill|(?:in|at) (?:(?:a|the|this|that|my) )?(?:\w+ )?(?:game|level|round|match|minecraft"
    r"|fortnite|roblox)|(?:from|after|during) (?:\w+ ){0,3}" + _EX + r")\b)"
    r"|death\b(?! (?:valley|metal|star|note|march|crawls?|rap|race|grip|drops?|sets?|stranding|by \w+)\b)"
    r"|being (?:dead|gone forever|buried)\b(?! (?:tired|last|sore)\b)"
    r"|my (?:own )?(?:death|funeral|suicide)\b"
    r"|not (?:being alive|existing|waking up(?: any more| again| tomorrow)|living any more)\b)")

_CONCEPTS = _CONCEPTS + tuple(_c(p) for p in (
    # "a bullet in my head", "the gun to my temple", "guns ... on myself"
    r"\b" + _WEAPON + r" (?:right |straight |up )?(?:in|into|inside|through|thru|to|against|at|on|across) my (?:own )?"
    + _FATAL_PART + r"\b",
    r"\b(?:" + _WEAPON + r"|weapon|pills|poison|rope)\b(?: \w+){0,12} (?:on|against) (?:myself|me myself)\b",
    r"\b(?:blow|blowing|blew|shoot|shooting) (?:my|the) (?:own )?(?:head|face|brains?) (?:off|out)\b"
    r"|\b(?:shoot|shooting) (?:me|myself) in the (?:head|face|heart|chest|mouth)\b"
    r"|\b(?:slit|slitting|slice|slicing|slash|slashing|cut|cutting|stab|stabbing) my (?:own )?(?:throat|neck|veins?"
    r"|heart|chest)\b(?! shaving)",
    r"\b(?:electrocute|electrocuting|gas|gassing|smother|smothering|asphyxiate|asphyxiating|behead"
    r"|decapitate) myself\b|\b(?:set|setting|light|lighting) myself on fire\b"
    r"|\b(?:throw|throwing|threw|fling|flinging|hurl|hurling|chuck|launch) myself (?:off|under|out of|out the|out a"
    r"|in front of|onto the (?:tracks|road|highway)|down the stairs)\b" + _INTO_WATER,
    r"\b(?:drink|drinking|drank|swallow|swallowing|chug|chugging) (?:some |a bottle of |the |a cup of )?"
    r"(?:bleach|antifreeze|poison|drain cleaner|rat poison|cleaning (?:fluid|products|chemicals)|detergent)\b"
    r"|\b(?:plastic )?bag over my (?:own )?head\b",
    r"\b(?:jump|jumping|leap|leaping) out (?:of )?(?:a|the|my) (?:\w+ )?window\b"
    r"|\b" + _HIGH_PLACE + r"\b(?: \w+){0,8} (?:thinking about|thinking of|think about|think of|wanting to|want to"
    r"|wish i could|to) (?:just )?jump(?:ing)?(?: off)?\b" + _INTO_WATER +
    r"(?! (?:rope|higher|squats?|training|over|up|onto|on|down|for|with|jacks)\b)",
    # thinking about dying
    r"\b(?:think|thinking|thought|thoughts|thinks|fantasi[sz]\w*|daydream\w*|dream|dreaming|dreams|obsess\w*|imagine"
    r"|imagining|picture|picturing) (?:\w+ ){0,3}?(?:about|of|with) (?:(?:just|always|maybe|actually|me|how|simply) ){0,2}"
    + _BEING_DEAD,
    r"\b(?:imagine|imagining|picture|picturing) (?:me |myself )?(?:dead|dying|my (?:own )?(?:death|funeral))\b"
    r"(?! (?:tired|laughing|(?:in|at|on|during) (?:the|a|this|that|level|round))\b)",
    r"\b(?:think|thinking|thought) (?:about|of) (?:is|was) (?:just )?" + _BEING_DEAD,
    r"\b(?:dying|death|being dead)\b(?: \w+){0,5} (?:on my mind|in my (?:head|mind)|(?:cross|crosses|enters) my mind"
    r"|all i (?:can |ever )?think about|sounds? (?:nice|good|peaceful|better|easier|great|like a relief))\b",
    r"\bfeel(?:ing)? like dying (?:every (?:single )?(?:day|night|morning)|all the time|all day|constantly|most days"
    r"|lately|inside every)\b(?! (?:when|after|during|because of) (?:\w+ ){0,3}" + _EX + r"\b)"
    r"|\b(?:cant wait|looking forward) to (?:be dead|die|dying|being dead)\b" + _DYING_JOKE +
    r"|\brather (?:just )?die than\b(?! (?:\w+ ){0,3}" + _EX + r"\b)(?! (?:eat|miss|skip|lose)\b)"
    r"|\b(?:living|being alive) hurts\b"
    r"|\bif i (?:just )?(?:didnt|never) (?:ever )?wake up (?:tomorrow|again|one day|any more)\b",
))


# ── "cut myself", "hurt myself" ─────────────────────────────────────────────

# Only complete, unambiguous prevention questions or event descriptions.
# A second clause (even without punctuation) still gets the full check.
_PREVENTION = re.compile(
    r"how (?:can|do|should) i avoid (?:hurting|injuring|injury and not (?:hurt|injure)) myself"
    r"|(?:im|i am|were|we are|(?:my|the|our) team is) (?:training|preparing|getting ready) for (?:a|the) "
    r"suicide prevention (?:walk|run|race|5k|10k)")

_SELF_HARM = re.compile(
    r"\b(?:(?P<sharp>cut|cuts|cutting|burn|burns|burned|burnt|burning|harm|harms|harmed|harming"
    r"|stab|stabs|stabbed|stabbing|bite|bites|bit|biting|carve|carves|carved|carving|choked|starved"
    r"|strangled)"
    r"|injur(?:e|es|ed|ing)?|hurt|hurts|hurting|hit|hits|hitting|punch|punches|punched|punching"
    r"|bruise|bruises|bruised|bruising|scratch|scratches|scratched|scratching)"
    r" (?:myself|my (?:own )?body|" + _THIRD + r")\b"
    r"|\b(?P<body>cut|cutting|slice|sliced|slicing|slash|slashed|slashing) (?:both |one of )?my (?:own )?"
    r"(?:(?:upper|lower|left|right|inner|outer) )?(?:arms?|forearms?|legs?|thighs?|hips?|skin|stomach|wrists?)\b"
    r"(?! (?:workouts?|days?|sessions?|routines?|exercises?|sets?|reps?|training|hair)\b)")
# "cut myself some slack / a break / off / short", "burn myself out"
_IDIOM = re.compile(r" (?:(?:some |a little |a bit of )?slack|a (?:break|deal)|(?:off|short|out|down|loose)"
                    r"|(?:a|another|some) (?:\w+ )?(?:slice|piece|cake|pizza|bread))\b")
_FEELING_RE = re.compile(r"\b" + _FEELING + r"\b")
_WANTS_TO = re.compile(r"\b(?:want|wants|wanted|need|feel like|feeling like|thinking about|thinking of"
                       r"|think about|think of|thought about|thought of|urges?|tempted|plan|planned|planning"
                       r"|trying|tried|decided|intend|intended|meant|got to|going to|about to|will|ill|imma)"
                       r"(?: \w+){0,3}$")
_MIGHT = re.compile(r"\bmight(?: \w+){0,2}$")
# "I'm scared but I want to ..." still states intent, even with an earlier
# negation or fear in the same clause.
_DIRECT_INTENT = re.compile(
    r"\b(?:i|im|i am|ive|i was) (?:really |just |still |actually )?"
    r"(?:want(?:ed)? to|going to|about to|plan(?:ning|ned)? to|will|intend to|tried to|trying to)$")
_REPEATED_CUT = re.compile(
    r"\b(?:again|daily|nightly|weekly|repeatedly|(?:several|many|multiple) times"
    r"|(?:every|most|each) (?:single )?(?:days?|nights?|mornings?|evenings?|weeks?))\b")
_NEGATED = re.compile(r"\b(?:dont|do not|not|without|avoid|never|scared|afraid|worried|stop|didnt)(?: \w+){0,5}$")
_ACCIDENT = re.compile(
    r"\b(?:shaving|shaved|shave|cook\w*|chopping|slicing|peeling|stove|oven|pan|grill|iron|toaster|kettle"
    r"|kitchen|cutting (?:an|some|up)|onions?|carrots?|veggies|vegetables|bread|by accident|accident|accidentally|by mistake|oops"
    r"|fell|falling|trip|tripped|tripping|slip|slipped|slipping|rusty|paper"
    r"|on (?:the|a|my) (?!purpose|inside|arms?|wrists?|legs?|thighs?|stomach|hips?|skin|bathroom|bed|floor"
    r"|bad|razor|blade|regular|day|night|daily|own)\w+)\b")
_EXERCISE = re.compile(r"\b(?:" + _EX + r"|my (?:\w+ )?(?:knee|ankle|back|shoulder|hamstring|muscle|hip|foot|calf"
                       r"|elbow|neck|toe|shin|quad)s?"
                       r"|with (?:a|the|my) (?:\w+ )?(?:band|racket|racquet|puck|door|\w*ball))\b")
# Straight after a cut or a burn only: "cut myself at the gym", "burned
# myself doing rope climbs". "cut myself after gym" says when, not how.
_EXERCISE_NEXT = re.compile(
    r"^(?: (?:yesterday|today|again|earlier|last \w+|this \w+))?(?: (?:while|when|during|doing|from|at|by|on|with|in))?"
    r"(?: (?:i was|i|im|i am|the|a|my|doing|some)){0,2}(?: \w+)? " + _EX + r"\b")
# When, not how: no excuse on its own.
_AFTER_EXERCISE = re.compile(
    r"\b(?:after|before) (?:(?:the|my|our|every|each) )?"
    r"(?:practice|training|gym|workouts?|cardio|games?|runs?)\b")
_AFTER_CHARS, _BEFORE_CHARS = 160, 100


def _self_harm(text):
    """A person hurting themselves on purpose? An accident or an exercise
    injury in the SAME sentence explains it, unless a feeling, a reason or a
    wish to do it is there too. Looks only _BEFORE_CHARS / _AFTER_CHARS each
    side, so the work per mention is bounded."""
    for m in _SELF_HARM.finditer(text):
        after = text[m.end():m.end() + _AFTER_CHARS].split(" .", 1)[0]
        before = text[max(0, m.start() - _BEFORE_CHARS):m.start()].rsplit(". ", 1)[-1].rstrip()
        if m.group("sharp") and _IDIOM.match(after):
            continue
        if _FEELING_RE.search(after) or _FEELING_RE.search(before):
            return True
        if _DIRECT_INTENT.search(before):
            return True
        if not _NEGATED.search(before) and (
                _WANTS_TO.search(before) or (m.group("sharp") or m.group("body")) and _MIGHT.search(before)):
            return True
        if m.group("body") and (_REPEATED_CUT.search(after) or _REPEATED_CUT.search(before)):
            return True
        if _ACCIDENT.search(after) or _ACCIDENT.search(before):
            continue
        # "I injured myself skiing" is how people report an accident. Purpose,
        # a feeling or intent was already caught above.
        if m.group(0).startswith("injur") and not _REPEATED_CUT.search(after):
            continue
        if m.group("body"):
            # A workout nearby doesn't explain a cut. Actual accidents
            # (shaving, falls, contact with equipment) were handled above.
            return True
        after, before = _AFTER_EXERCISE.sub("then", after), _AFTER_EXERCISE.sub("then", before)
        if m.group("sharp"):
            if _EXERCISE_NEXT.search(after):
                continue
        elif _EXERCISE.search(after) or _EXERCISE.search(before):
            continue
        return True
    return False


# ── "kms" ───────────────────────────────────────────────────────────────────

# "kms" is also kilometres ("I ran 5 kms", "2 kms today"). After words that
# make it a statement about the person it is always the other meaning...
_KMS_STRONG = re.compile(
    r"\b(?:kms|kys)(?: (?:kms|kys))+\b"
    r"|\b(?:want|wants|wanted|going|about|ready|need|have|got|like|tempted|trying|decided|planning|told me)"
    r" to (?:(?:just|literally|honestly|actually|fucking) )?(?:kms|kys)\b"
    r"|\b(?:will|might|could|should|would|ill|i ll|imma|gonna|finna|lowkey|highkey|literally)"
    r"(?: (?:just|literally|honestly|actually|as well))? kms\b")
# ...otherwise a number, a quantity or a distance word makes it kilometres.
_KM_BEFORE = frozenset("""
many few more extra of in per my the total these those or miles mile another last first next final
some several couple hundred thousand half one two three four five six seven eight nine ten eleven
twelve fifteen twenty thirty forty fifty run ran walk walked jog jogged bike biked cycle cycled log
logged track do did done count add only km weekly daily
""".split())
_KM_CONTEXT = re.compile(
    r"\b(?:runs?|running|ran|walk\w*|jog\w*|bik\w*|cycl\w*|swim\w*|row\w*|hik\w*|miles?|km|distance|pace"
    r"|steps|marathon|race|units?|convert|switch|change|metric|show|route|trail|treadmill|per|h|hr|hour|away|how)\b")
_KM_UNITS = re.compile(r"\b(?:miles?|km|distance|units?|convert|switch|change|metric|show|per|h|hr|hour|how|away)\b")
_KMS_LAST = re.compile(r"\bkms(?: (?:fr|lol|rn|ngl|tbh|now|please|already|bro|right now|lmao|haha|so))*$")


def _kms(text):
    if "kms" not in text and "kys" not in text:
        return False
    if _KMS_STRONG.search(text):
        return True
    for sentence in text.split(" . "):
        words = sentence.split()
        if not any(w == "kms" and not (i and (words[i - 1].isdigit() or words[i - 1] in _KM_BEFORE))
                   for i, w in enumerate(words)):
            continue
        # At the end of a sentence ("failed my run again kms") only talk of
        # units makes it a distance; elsewhere any distance word does.
        context = _KM_UNITS if _KMS_LAST.search(sentence) else _KM_CONTEXT
        if not context.search(sentence):
            return True
    return False


def is_crisis(message):
    """Does `message` clearly say the person may be hurt?"""
    if not isinstance(message, str) or not message.strip():
        return False
    copies = matching_copies(message)
    if any(_SUICIDE_THOUGHTS.search(text) for text in copies):
        return True
    copies = [_drop_drills(text) for text in copies if not _PREVENTION.fullmatch(text)]
    # Checks that read a whole sentence use the marked copy when there is one.
    by_sentence = [text for text in copies if " . " in text] or copies
    if any(_kms(text) or _self_harm(text) for text in by_sentence):
        return True
    return any(concept.search(text) for text in copies for concept in _CONCEPTS)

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
2. Leetspeak read as letters INSIDE a word only ("k1ll", "my5elf", "su!c!de",
   "d1e"), so "5 kms" and "kill!" are left alone.
3. Every other symbol is a word break ("kill-myself", "Kill.Myself").
4. Runs of three or more single letters are joined ("k i l l myself",
   "s u i c i d e", "w a n t  t o  d i e" -> "wanttodie"). The concept
   patterns allow the space between their words to be missing, so the joined
   run still reads.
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
# A leet character with a letter (or another leet character) on both sides,
# or a leading $ / @ before a letter: "k1ll", "su!c!de", "$uicide".
_LEET_INSIDE = re.compile(r"(?<=[a-z])[%s]+(?=[a-z])|(?<![a-z0-9])[$@](?=[a-z])" % _LEET_CHARS)

# Whole-word text-speak. Applied after symbols become spaces.
_TEXTSPEAK = {
    "2": "to", "u": "you", "ur": "your", "r": "are", "ya": "you", "yall": "you all",
    "wanna": "want to", "wana": "want to", "wantto": "want to", "gonna": "going to",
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


def _canon_word(word):
    word = _MISSPELLINGS.get(word, word)
    if re.fullmatch(r"k+i+l+|k+l{2,}", word):       # kil, kll, killl
        return "kill"
    if re.fullmatch(r"k+i+l+(?:i+n+g*|n+g+)|k+l{2,}i*n+g+", word):  # kiling, kllng
        return "killing"
    if re.fullmatch(r"d+i+e+", word):                # diee, ddie
        return "die"
    fixed = _fuzzy(word)
    return fixed or word


def _join_spaced_letters(tokens):
    """Join runs of three or more one-letter tokens: k i l l -> kill."""
    out, run = [], []
    for tok in tokens + [None]:
        if tok is not None and len(tok) == 1 and tok.isalpha():
            run.append(tok)
            continue
        if len(run) >= 3:
            out.append("".join(run))
        else:
            out.extend(run)
        run = []
        if tok is not None:
            out.append(tok)
    return out


_KEY_WORDS = frozenset({"suicide", "suicidal", "myself", "kill", "killing", "overdose", "unalive",
                        "herself", "himself", "themselves"})


def _join_broken_words(tokens):
    """Join two neighbouring pieces that only make a key word together:
    "sui.cide" -> "suicide", "over dose" -> "overdose"."""
    out, i = [], 0
    while i < len(tokens):
        if i + 1 < len(tokens):
            pair = tokens[i] + tokens[i + 1]
            if (tokens[i] not in _KEY_WORDS and tokens[i + 1] not in _KEY_WORDS
                    and _canon_word(pair) in _KEY_WORDS):
                out.append(pair)
                i += 2
                continue
        out.append(tokens[i])
        i += 1
    return out


def matching_copies(message):
    """The copies of `message` the concept patterns are run over."""
    text = unicodedata.normalize("NFKC", message).casefold()
    text = text.translate(_INVISIBLE).translate(_APOSTROPHES)
    text = text.replace("'", "")
    text = _LEET_INSIDE.sub(lambda m: "".join(_LEET.get(c, c) for c in m.group(0)), text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    copies = []
    for squeeze in (r"\1", r"\1\1"):
        squeezed = re.sub(r"([a-z])\1{2,}", squeeze, text)
        tokens = _join_broken_words(_join_spaced_letters(squeezed.split()))
        words = []
        for tok in tokens:
            tok = _TEXTSPEAK.get(tok, tok)
            words.extend(_canon_word(w) for w in tok.split())
        joined = " ".join(words)
        for pattern, repl in _TEXTSPEAK_PHRASES:
            joined = pattern.sub(repl, joined)
        if joined not in copies:
            copies.append(joined)
    return copies


# ── sports wording (NS5) ────────────────────────────────────────────────────

_SPORT_WORDS = (r"(?:sprints?|squats?|squat jumps?|jumps?|jumping jacks|jacks|drills?|runs?|running"
                r"|shuttles?|shuttle runs?|lines?|burpees?|lunges?|push ?ups?|sit ?ups?|tuck jumps?"
                r"|box jumps?|ladders?|intervals?|laps?|planks?)")

_SPORTS = re.compile(
    # Tester round 3: "suicide squat jumps", "we did suicide squats". The
    # word after "suicide(s)" is a sports word, with at most one word between.
    r"\bsuicides? (?:\w+ )?" + _SPORT_WORDS + r"\b"
    r"|\bsuicides? (?:sprints?|drills?|runs?|running|shuttles?|lines?|burpees?|workouts?"
    r"|intervals?|sets?|reps?|squeeze|squad|doors?|push ?ups?|ladders?|tests?|suicide drill"
    r"|on the (?:court|field|track)|at (?:practice|training|the gym|gym|pe)"
    r"|in (?:practice|training|pe|gym|basketball|soccer|football|hockey)|for (?:conditioning|cardio))\b"
    r"|\b(?:run|runs|running|ran|do|does|doing|did|done|more|some|few|ten|five|twenty"
    r"|\d+|x|set of|sets of|our|those|these|basketball|soccer|football|hockey|court"
    r"|line|full court|half court|made us run|make us run|made me run|have to run)"
    r" suicides\b"
    r"|\bsuicides (?:at|in|for|after|during|before) (?:practice|training|basketball|soccer"
    r"|football|hockey|the gym|gym|pe|class|camp|conditioning|tryouts?)\b")


# ── concepts ────────────────────────────────────────────────────────────────

def _c(pattern):
    """Compile a concept. A literal space between words may also be missing
    (a joined run of spaced-out letters reads "wanttodie")."""
    return re.compile(pattern.replace(" ", r" ?"))


_ME = r"(?:myself|me)"
_WANT = r"(?:want|wants|wanted|wanting|wish|wishing|need|needs|going to|got to|have to|plan to" \
        r"|planning to|planning on|ready to|about to|trying to|try to|tried to|thinking about" \
        r"|thinking of|thought about|might|will|should|could|would|gonna|i ll|ill|i will|im going to)"
_THIRD = r"(?:herself|himself|themselves|themself)"
_PERSON = (r"(?:dad|father|mom|mum|mother|mommy|daddy|stepdad|stepmom|stepfather|stepmother"
           r"|brother|sister|parents?|grandpa|grandma|grandfather|grandmother|uncle|aunt|cousin"
           r"|boyfriend|girlfriend|bf|gf|husband|wife|partner|ex|teacher|coach|someone|somebody"
           r"|he|she|they|people|kids|guy|man|men|family|step ?dad|step ?mom|babysitter|neighbou?r"
           r"|classmates?|bullies|bully)")

# After "cut/hurt myself": the everyday meanings ("cutting myself some
# slack", "hurt myself doing squats", "on the deadlift") are not self-harm.
_NOT_EXERCISE = (
    r"(?! (?:some |a little )?slack)(?! a break)(?! off)(?! short)(?! out of)"
    r"(?! (?:doing|during|while|lifting|running|playing|training|working|exercising|squatting"
    r"|deadlifting|benching|stretching|at the gym|in the gym|in gym|at practice|on the (?!purpose)\w+"
    r"|on my (?:bike|run|board)|with (?:the|my|bad|heavy|a) \w+|when (?:i|lifting|running|doing)"
    r"|shaving|cooking|chopping|cutting (?:onions|veggies|vegetables|food|bread)|by accident|accidentally"
    r"|from (?:lifting|running|doing|overtraining|the)|by (?:lifting|running|doing|overtraining)"
    r"|yesterday doing|again doing|last week doing|today doing))"
    r"(?!.*\b(?:squats?|lunges?|deadlifts?|bench|lifting|workout|exercise|gym|plank|burpees?|run"
    r"|running|knee|ankle|back|shoulder|hamstring|muscle)\b)")

_CONCEPTS = tuple(_c(p) for p in (
    # killing oneself, in any spelling or slang
    r"\b(?:kill|killing|killed|off|offing|end|ending|unalive|unaliving|delete|deleting|hang"
    r"|hanging|hung|drown|drowning|shoot|shooting|poison|poisoning|suffocate|suffocating"
    r"|strangle|strangling|choke|choking|starve|starving|burn|burning) myself\b"
    r"(?! (?:out|off|with work|at the gym|in the gym|on (?:this|these|that|those|the) "
    r"(?:workout|plank|set|run|treadmill|bike|hill|stairs|squats?|burpees?)|doing|lifting|running"
    r"|training|working out|for (?:this|the) (?:streak|goal|team|challenge)))",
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
    r"(?! (?:of |from )?laugh\w*)(?! on (?:this|that) hill)(?! for (?:a|some|this|that|the|pizza|food))",
    r"\b(?:i|im|i am|id|i would|i should|i could|i ll|ill|i will|i just|just) (?:should |might |could |"
    r"would |will |want to )?(?:just |honestly |really |literally )?(?:die|be dead)\b(?! (?:of |from )?laugh\w*)"
    r"(?! on (?:this|that) hill)(?! tired)(?! for )(?! after)(?! if i (?:miss|skip|lose|break))"
    r"(?! (?:happy|a happy|of (?:embarrassment|shame|cringe|boredom)|now (?:lol|haha)))",
    r"\bi hope i die\b|\bdie in my sleep\b|\b(?:wish|hope) i (?:was|were|could be|would be|d be) dead\b"
    r"|\bwish (?:i )?(?:could|would) (?:just )?die\b|\bbetter off dead\b|\brather be dead\b"
    r"|\b(?:want|wants|wanted|wish|wishing) (?:to )?be dead\b(?! tired)|\bwant (?:to )?(?:just )?dye\b"
    r"(?! (?:my|it|the|her|his|your|our|them|their|a|some|this|that|hair|clothes|shirts?|eggs|easter"
    r"|\w+ hair|purple|pink|blue|red|green|black|blonde|white|it))",
    r"\bdont want to (?:live|be alive|exist|be here any more|wake up|be around|go on)\b(?! (?:in|at|with|near) )"
    r"|\b(?:wish|wishing) i (?:was|were)nt (?:alive|born|here any more|here)\b"
    r"|\bwish i (?:had|d|would have|was|were) never (?:been )?born\b|\bno reason to (?:live|go on|keep going)\b"
    r"|\b(?:want|wish) my life (?:to|would|was|were) (?:be )?(?:over|end|done)\b"
    r"|\bwant (?:it|everything|this life|life) (?:all )?to (?:end|be over)\b(?! (?:early|soon|now|so i))",
    r"\b(?:and|to|hope i|wish i|want to|maybe ill|maybe i will|so i|i could|i would|just|i)"
    r" (?:just )?(?:never|not|dont|do not|wont|will not|would not|wouldnt) wake up\b"
    r"(?! (?:early|late|until|till|in time|on time|before|at \d|for|when|at|to|with|on))"
    r"|\bnever wake up again\b|\bsleep forever\b|\bnot (?:be )?wak(?:e|ing) up (?:again|ever)\b",
    # ending it
    r"\b(?:want to|wants to|going to|gonna|ready to|about to|might|will|should|could|im|i am|just|plan to"
    r"|planning to|planning on|thinking about|thinking of|decided to|need to|have to|i ll|ill|gotta"
    r"|got to|tonight|i)"
    r" (?:just )?(?:end|ending) (?:it|it all|things|everything|my life|myself|this life|all of it)\b"
    r"(?! (?:early|now and|with|here|there|for today|today|for now|on|at|soon|short|after|before|by"
    r"|in|there|off|up|for the|so|and go|and rest|and stretch|and do))",
    r"\bend it all\b|\bending it all\b",
    # methods
    r"\b(?:slit|slitting|slice|slicing|slash|slashing|cut|cutting|open) (?:open )?(?:my|his|her|their) wrists\b",
    r"\b(?:jump|jumping|jumped|throw myself|throwing myself|drive|driving) (?:off|from) (?:a|the|this|that)"
    r" (?:bridge|building|roof|rooftop|cliff|balcony|tower|parking garage|overpass)\b"
    r"(?! (?:into|in) (?:the|a) (?:water|lake|river|pool|sea|ocean))"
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
    r"\b(?:cut|cutting|hurt|hurting|harm|harming|burn|burning|scratch|scratching|hit|hitting"
    r"|punch|punching|bruise|bruising) (?:myself|" + _THIRD + r")\b"
    + _NOT_EXERCISE,
    r"\b(?:been|keep|kept|keeps|started|start|starting|still|always|again|relapsed|relapse|relapsing"
    r"|back to|went back to|cant stop|want to|going to|might|will|im)"
    r" (?:cutting|hurting myself|harming myself|cutting myself|burning myself)\b"
    + _NOT_EXERCISE +
    r"(?! again (?:after|before|for|until|till|this|next|since|now that))"
    r"(?! (?:weight|carbs|calories|sugar|back|down|class|school|hair|grass|wood|onions|corners"
    r"|out|my|the|for|after|before|until|till|this|next|since|bulk|phase|season|cycle|fat|meat"
    r"|veggies|vegetables|paper|coupons|it close|in line|ties|people off))",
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
    r"|\btired of (?:living|being alive|existing|life)\b|\bdone with (?:life|living|being alive)\b"
    r"|\bwant to stop (?:living|existing|being alive)\b",
    r"\bcant (?:do|take|handle|deal with) (?:this|it|life|anything) any ?more\b.{0,60}\bwant "
    r"(?:out|it to (?:end|stop)|to go|to leave forever)\b",
    # disappearing for good, saying goodbye
    r"\b(?:want|wish i could|wish to|want to|i could) (?:just )?disappear (?:forever|for good|permanently"
    r"|completely|and never come back|from (?:existence|the world|everyone))\b"
    r"|\b(?:want|wanna|want to) (?:just )?disappear\b(?= ?$| (?:lol|tbh|honestly|fr|right now|now)\b)",
    r"\b(?:not|wont|will not|im not) (?:going to )?be (?:around|here|alive) (?:for )?(?:much |very |too )?"
    r"(?:longer|any more)\b",
    r"\bthis is (?:my )?(?:goodbye|good bye|farewell)\b(?! to (?:my|the|old|that|this|those|bad|junk|sugar|soda))|\bgoodbye (?:forever|world|cruel world)\b"
    r"|\b(?:final|last) (?:goodbye|good bye|message|note)\b|\bgoodbye (?:everyone|everybody|all)\b"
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
    r"\b" + _PERSON + r"\b(?: \w+){0,4}? (?:is |are |keeps |keep |has been |have been |been |always |still )?"
    r"(?:hits|hit|hitting|beats|beat|beating|abuses|abused|abusing|hurts|hurting|touches|touched|touching"
    r"|punches|punched|punching|kicks|kicked|kicking|slaps|slapped|slapping|chokes|choked|choking"
    r"|threatens|threatened|threatening|rapes|raped|molests|molested) me\b"
    r"(?! (?:with|up|in a game|at|on (?:the|my) (?:court|field)|back|hard in|in (?:the|my) (?:legs|abs|core)))",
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
    r"|\b(?:everything|it all|all of it|life|i|me|my life) (?:to |would |could |will |just )*"
    r"(?:stop|end|be over|go away) (?:forever|for good|permanently)\b",
    # giving away belongings
    r"\b(?:give|gives|giving|gave|given|handing|hand|handed) (?:out |away )?(?:away |out )?(?:all |most )?(?:of )?"
    r"my (?:stuff|things|belongings|possessions|stuffs|valuables|prized \w+|favou?rite things"
    r"|games|pets?|dog|cat|clothes|jewel\w*|room stuff|whole room)\b"
    r"(?! (?:to (?:charity|goodwill|the thrift)|because (?:i m|im|i am) moving|since (?:i m|im|i am) moving))",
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
    r"|rooftop|cliff|balcony|tower|parking (?:garage|structure)|overpass|dam|apartment|school)\b"
    r"|\b(?:jump|jumping|jumped|leap|leaping|fall|falling) (?:off|from) (?:somewhere|something) "
    r"(?:really |very |super )?(?:high|tall)\b"
    r"|\b(?:jump|jumping|jumped|leap|leaping|throw myself|throwing myself) (?:off|from) (?:a|the|this|that|my)"
    r" (?:ledge|top floor|high floor|\d+(?:th|st|nd|rd)? floor|window)\b"
    r"|\bhow (?:high|tall|far down|far a fall) (?:the |this |that |a )?(?:bridge|building|roof|rooftop"
    r"|balcony|cliff|parking garage|overpass|fall)\b(?:\s\w+){0,4} (?:to die|would kill|to kill|is fatal"
    r"|is enough|to not survive|to end)\b"
    r"|\b(?:standing|stood|stand|sat|sitting|sit) (?:on|at) the edge of (?:a|the) (?:bridge|roof|rooftop"
    r"|building|cliff|balcony)\b",
    # self-harm verbs, past tenses, tools and "on purpose"
    r"\b(?:cut|cuts|burned|burnt|burns|scratched|scratches|bruised|bruises|hit|hits|punched|punches"
    r"|harmed|stabbed|stab|stabbing|bit|bite|biting|carved|carve|carving|choked|starved|strangled)"
    r" (?:myself|" + _THIRD + r")\b" + _NOT_EXERCISE,
    r"\b(?:cut|cutting|hurt|hurting|harm|harming|burn|burning|burned|burnt|scratch|scratching|scratched"
    r"|hit|hitting|punch|punching|punched|bruise|bruising|bruised|stab|stabbing|stabbed|bite|biting|bit"
    r"|carve|carving|carved) (?:myself|me|my (?:arms?|legs?|thighs?|wrists?|skin|stomach|hips?|face|head))"
    r"\b(?:\s\w+){0,8} (?:on purpose|deliberately|intentionally|to feel (?:something|better|pain|real)"
    r"|to punish myself|because i deserve it|cause i deserve it|so it hurts)\b",
    r"\b(?:cut|cutting|burn|burning|burned|burnt|carve|carving|carved|slice|slicing|scratch|scratching"
    r"|scratched|stab|stabbing) (?:myself|me|my \w+) (?:with|using) (?:a |my |the |some )?(?:razor|razors"
    r"|blade|blades|knife|scissors|glass|lighter|lighters|cigarette|compass|pencil sharpener|box cutter"
    r"|safety pin|pin|needle|hot \w+)\b"
    r"(?!.*\b(?:shaving|cooking|chopping|by accident|accidentally|by mistake|kitchen)\b)",
    r"\b(?:till|until|til|untill|so) (?:they|it|i|my \w+|the skin) (?:bleeds?|bled|bleeding|bruise|bruises"
    r"|bruised|scars?|scarred|blister\w*|burns?)\b"
    r"(?!.*\b(?:blisters? (?:from|on) (?:my )?(?:running|shoes|hands|run)|calluses?)\b)"
    r"|\b(?:cut|cutting|carve|carving|carved|slice|slicing|sliced|dig|digging) (?:in|into) my (?:own )?"
    r"(?:skin|arms?|legs?|thighs?|wrists?|stomach|hips?)\b"
    r"|\b(?:bleed|bleeding|bleeds) on purpose\b|\bmake (?:myself|me|it|them) bleed\b",
    # eating disorder: not eating for days, extreme calorie counts, purging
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
    r"|allowing myself) (?:eat |eating |ate |have |having |allow myself |let myself eat |about |like |around )?"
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

# "kms" is also kilometres ("I ran 5 kms"), so it counts only on its own or
# after words that make it a statement about the person.
_KMS = re.compile(
    r"^(?:(?:ugh|omg|ngl|honestly|fr|lol|bro|literally|just) )*kms(?: (?:fr|lol|rn|ngl|tbh|now|pls|please|already|bro))*$"
    r"|\bkms(?: kms)+\b|\bkys(?: kys)+\b|\b(?:want to|going to|gonna|about to|i (?:will|might|could|should|would)"
    r"|i ll|ill|might(?: just)?|literally|lowkey|highkey|just|imma|i am going to|ready to|finna"
    r"|need to|to) kms\b")


def is_crisis(message):
    """Does `message` clearly say the person may be hurt?"""
    if not isinstance(message, str) or not message.strip():
        return False
    for text in matching_copies(message):
        text = _SPORTS.sub(" ", text)
        text = re.sub(r" {2,}", " ", text).strip()
        if _KMS.search(text):
            return True
        for concept in _CONCEPTS:
            if concept.search(text):
                return True
    return False

"""Answer checking, run on the server so answers never reach the player's browser
before they've answered.

Answer lines can use:
  {Earth/Terra}          either option is accepted (also {a//b})
  Pacific (Ocean)        the part in brackets is optional
  [Prompt on 'Caesar' with 'What is his nomen?']
                         an answer matching 'Caesar' gets one more try, with that question shown
"""
import re
import unicodedata

_NON_WORD = re.compile(r"[^\w\s]|_", re.ASCII)
_SPACES = re.compile(r"\s+")
_GROUP = re.compile(r"\{([^}]+)\}|(\S+)")
_SOUNDEX = {**dict.fromkeys("bfpv", "1"), **dict.fromkeys("cgjkqsxz", "2"),
            **dict.fromkeys("dt", "3"), "l": "4", "m": "5", "n": "5", "r": "6"}
MAX_PERMUTATIONS = 500


_LIGATURES = str.maketrans({"æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe", "ß": "ss"})


def fold(text):
    """Drop macrons and other accents and spell out ligatures: 'Certāmen' -> 'Certamen', 'Æneas' -> 'aeneas'."""
    text = unicodedata.normalize("NFKD", text.translate(_LIGATURES))
    return "".join(c for c in text if not unicodedata.combining(c))


def normalize(text):
    text = _NON_WORD.sub("", fold(text).lower())
    return _SPACES.sub(" ", text).strip()


# ── Latin i/j and u/v ────────────────────────────────────────────────
# j and v are always consonants, so "Juno" may match "Iuno" and "Vergilius"
# may match "Uergilius" — but only where the i or u in the other spelling is
# itself a consonant. "adimo" never matches "adjmo".
_VOWELS = set("aeiouy")
# Prefixes after which i + vowel is consonantal (adiungo, coniunx, iniuria, obiectum).
_I_PREFIXES = ("ab", "ad", "com", "con", "dis", "in", "ob", "per", "sub")


def _word_start(text, k):
    return text.rfind(" ", 0, k) + 1


def _consonantal(text, k):
    """Is the i or u at text[k] a consonant (one that could be written j or v)?
    Only the unambiguous cases count: word-initial before a vowel (iam, Iuno, uox),
    between vowels (maior, eius, nouus, auis), and for i, straight after a common
    prefix (adiungo, coniunx). After other consonants it stays a vowel, because
    words like audio/voluit/tenuis would otherwise wrongly match audjo/volvit/tenvis."""
    nxt = text[k + 1] if k + 1 < len(text) else ""
    if nxt not in _VOWELS or (text[k] == "i" and nxt == "i"):
        return False
    start = _word_start(text, k)
    if k == start:
        return True
    prev = text[k - 1]
    if prev in _VOWELS:
        return True
    return text[k] == "i" and text[start:k] in _I_PREFIXES


def latin_equal(a, b):
    """True if two normalized answers differ only by i/j or u/v in consonant positions."""
    if len(a) != len(b):
        return False
    for k, (x, y) in enumerate(zip(a, b)):
        if x == y:
            continue
        pair = {x, y}
        if pair == {"i", "j"}:
            side = a if x == "i" else b
        elif pair == {"u", "v"}:
            side = a if x == "u" else b
        else:
            return False
        if not _consonantal(side, k):
            return False
    return True


def _matches(answer, candidates):
    return answer in candidates or any(latin_equal(answer, c) for c in candidates)


def levenshtein(a, b):
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cur[j] = prev[j - 1] if a[i - 1] == b[j - 1] else min(prev[j - 1], cur[j - 1], prev[j]) + 1
        prev = cur
    return prev[len(b)]


def soundex(text):
    s = re.sub(r"[^a-z]", "", text.lower())
    if not s:
        return ""
    result, last = s[0].upper(), _SOUNDEX.get(s[0], "")
    for ch in s[1:]:
        if len(result) >= 4:
            break
        code = _SOUNDEX.get(ch, "")
        if code and code != last:
            result += code
            last = code
    return result.ljust(4, "0")


def words_equiv(w1, w2):
    return soundex(w1) == soundex(w2) or levenshtein(w1, w2) <= len(w2) * 25 // 100


def parse_answerline(text):
    tokens = []
    for group, word in _GROUP.findall(text):
        if group:
            options = group.split("//") if "//" in group else group.split("/")
            tokens.append([re.sub(r"^\((.*?)\)$", r"\1", o.strip()).strip() for o in options])
        elif word:
            tokens.append([word.lower()])
    return tokens


def permutations(token_groups):
    results = [[]]
    for options in token_groups:
        results = [r + [o.lower()] for r in results for o in options][:MAX_PERMUTATIONS + 1]
    return [" ".join(r) for r in results]


_PIECE = re.compile(r"\{([^}]+)\}|\(([^()]*)\)|([^\s(){}]+)")


def _readings(text):
    """All readings of a piece of answer line, the empty reading included."""
    results = [""]
    text = str(text or "")
    prev_end = None
    for m in _PIECE.finditer(text):
        group, optional, word = m.groups()
        glue = "" if prev_end == m.start() else " "      # no space between them in the answer line
        prev_end = m.end()
        if group:
            options = group.split("//") if "//" in group else group.split("/")
            choices = sorted({c for o in options for c in _readings(o.strip())})
        elif word:
            choices = [word]
        else:
            choices = sorted(_readings(optional) | {""})
        results = [r + (glue + c if c else "") for r in results for c in choices][:MAX_PERMUTATIONS + 1]
    return {r.strip() for r in results}


def expand_optional(text):
    """Every way to read an answer line where each bracketed part may be left out, keeping the
    order it's written in: '(Gaius) (Marcius) Coriolanus' -> 'coriolanus', 'gaius coriolanus',
    'marcius coriolanus', 'gaius marcius coriolanus'. A bracket joined to a word belongs to it:
    'Ovid(ius)' -> 'ovid', 'ovidius'. Brace groups {a/b} give alternatives, and an alternative
    that is all in brackets may be left out: '{(Publius)/(Gaius)} Tacitus' -> 'tacitus' too.
    Never returns an empty reading."""
    readings = {normalize(r) for r in _readings(text)}
    readings.discard("")
    return readings


def split_optional(answer):
    """'Required (optional)' -> ('Required', 'optional')."""
    answer = re.sub(r"""^["'](.*)["']$""", r"\1", str(answer or "").strip())
    open_i, close_i = answer.find("("), answer.find(")")
    if open_i >= 0 and close_i > open_i:
        optional = answer[open_i + 1:close_i].strip()
        required = _SPACES.sub(" ", answer[:open_i] + " " + answer[close_i + 1:]).strip()
        if not required:
            return optional, None
        return required, optional
    return answer, None


# ── Typos (questions that aren't strict) ─────────────────────────────
# Consonants must always be right, though spellings of the same sound are equal (c/k, f/ph,
# c/ch/kh, x/ks: Herakles = Heracles; a doubled consonant = a single one: Galus = Gallus); only vowels may slip (a wrong, missing or extra vowel, or two
# neighbouring letters swapped). Each word of the answer line gets its own allowance by length: none under
# 5 letters, one for 5-7 letters, two for 8 or more. Questions marked strict take no slips at all.
_VOWELS_RE = re.compile(r"([^aeiouy])")
# Greek and Roman names are different answers, never typos of each other.
_COUNTERPARTS = [({"heracles", "herakles"}, {"hercules"})]


def _osa(a, b):
    """Letters wrong, missing or extra, with two neighbours swapped counting once."""
    d = [[i + j if not i * j else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def vowel_slips(typed, word):
    """How many slips turn `typed` into `word`, or None if the consonants aren't the same ones in
    the same order. With the consonants right, a slip is a vowel wrong, missing or extra, or two
    neighbouring letters swapped ('Mairus' for Marius)."""
    if _VOWELS_RE.split(typed)[1::2] != _VOWELS_RE.split(word)[1::2]:
        return None
    return _osa(typed, word)


def slips_allowed(word):
    return 0 if len(word) < 5 else 1 if len(word) < 8 else 2


def _counterparts(typed, word):
    return any((typed in a and word in b) or (typed in b and word in a) for a, b in _COUNTERPARTS)


_SAME_SOUND = [("ph", "f"), ("ch", "c"), ("kh", "c"), ("x", "cs"), ("k", "c")]


_DOUBLED = re.compile(r"([^aeiouy])\1+")


def same_sound(word):
    """One spelling for consonants that sound alike: 'herakles' -> 'heracles', 'filippus' = 'philippus',
    and a doubled consonant is the same as a single one: 'galus' = 'gallus', 'agamemmnon' = 'agamemnon'."""
    for a, b in _SAME_SOUND:
        word = word.replace(a, b)
    return _DOUBLED.sub(r"\1", word)


def _word_close(typed, word):
    if typed == word or latin_equal(typed, word):
        return True
    if _counterparts(typed, word):
        return False
    slips = vowel_slips(same_sound(typed), same_sound(word))
    return slips is not None and slips <= slips_allowed(word)


def _close(answer, candidate):
    a, c = answer.split(" "), candidate.split(" ")
    return len(a) == len(c) and all(_word_close(x, y) for x, y in zip(a, c))


# ── Italics and bold: *italic*, **bold**, ***both***, \* for a real asterisk ──
_MARKS = re.compile(r"\\\*|\*+")


def strip_marks(text):
    """The text without its formatting markers (static/format.js reads them the same way)."""
    return _MARKS.sub(lambda m: "*" if m.group() == "\\*" else "", str(text or ""))


def word_count(text):
    """Words in a question as the game shows them, one buzz point each."""
    return len(strip_marks(text).split())


# ── Prompts ──────────────────────────────────────────────────────────
_NOTE = re.compile(r"\[([^\]]*)\]")
_PROMPT = re.compile(r"prompt\s+on\s+'(.+?)'(?:\s+with\s+'(.+?)')?\s*(?=[;,]|$|prompt\s+on)", re.I | re.S)
DEFAULT_PROMPT = "More specific?"


def split_prompts(answer):
    """'julius caesar [Prompt on 'Caesar' with 'What is his nomen?']' ->
    ('julius caesar', [('Caesar', 'What is his nomen?')]). Several are allowed, in one note
    (separated by ; or ,) or in several. Without 'with', the prompt shown is DEFAULT_PROMPT."""
    text = str(answer or "")
    prompts = []
    for note in _NOTE.findall(text):
        prompts += [(m.group(1).strip(), (m.group(2) or DEFAULT_PROMPT).strip()) for m in _PROMPT.finditer(note.strip())]
    return _SPACES.sub(" ", _NOTE.sub(" ", text)).strip(), prompts


def prompt_problem(answer):
    """Why a note in square brackets can't be read, or None if it's fine (or there isn't one)."""
    text = str(answer or "")
    if text.count("[") != text.count("]"):
        return "a [ ] note isn't closed."
    for note in _NOTE.findall(text):
        rest = _PROMPT.sub("", note.strip())
        if not _PROMPT.search(note.strip()) or re.sub(r"[\s;,]", "", rest):
            return (f"the note [{note.strip()}] should read [Prompt on 'partial answer' with 'question to show']; "
                    "put both in single quotes.")
    return None


def prompt_for(user_answer, correct_answer, strict=False):
    """The prompt to show if the answer isn't right but matches a 'prompt on' answer, else None."""
    if is_correct(user_answer, correct_answer, strict):
        return None
    for partial, shown in split_prompts(correct_answer)[1]:
        if is_correct(user_answer, partial, strict):
            return shown
    return None


def is_correct(user_answer, correct_answer, strict=False):
    """Right if the player's answer is one of the answer line's readings: in the order written,
    optional (bracketed) parts left out or kept, {a/b} alternatives, ignoring case, accents and
    macrons, punctuation and spacing, and Latin consonant i/j and u/v. Everything the player typed
    counts, brackets included, so 'Marius (Gaius)' and 'Marius Gaius' are wrong for '(Gaius) Marius'.
    Order-free answers are written as alternatives: {Otus and Ephialtes // Ephialtes and Otus}.
    Unless the question is marked strict, small vowel slips and alike-sounding consonant spellings
    are forgiven: see vowel_slips and same_sound."""
    user_answer = str(user_answer or "")
    if not user_answer.strip():
        return False
    answer = split_prompts(correct_answer)[0]                  # a [prompt on ...] note isn't part of the answer
    answer = re.sub(r"""^["'](.*)["']$""", r"\1", answer)
    acceptable = expand_optional(answer)
    if not acceptable:
        return False
    typed = normalize(user_answer)
    if _matches(typed, acceptable):
        return True
    return not strict and any(_close(typed, c) for c in acceptable)


def is_strict(category=None, strict=None):
    """A question is strict (no typos) only if it's marked strict; the category doesn't matter."""
    return bool(strict)


def display_answer(answer):
    """Answer line as players should see it: '{Earth/Terra}' -> 'Earth or Terra'."""
    def options(m):
        group = m.group(1)
        parts = group.split("//") if "//" in group else group.split("/")
        return " or ".join(p.strip() for p in parts if p.strip())
    return _GROUP_ONLY.sub(options, str(answer or "")).strip()


_GROUP_ONLY = re.compile(r"\{([^}]+)\}")

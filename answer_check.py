"""Answer checking, run on the server so answers never reach the player's browser
before they've answered.

Answer lines can use:
  {Earth/Terra}          either option is accepted (also {a//b})
  Pacific (Ocean)        the part in brackets is optional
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


def expand_optional(text):
    """Every way to read an answer line where each bracketed part may be left out,
    keeping word order: '(Gaius) (Marcius) Coriolanus' -> 'coriolanus',
    'gaius coriolanus', 'marcius coriolanus', 'gaius marcius coriolanus'.
    Brace groups {a/b} still give alternatives. Never returns an empty reading."""
    results = [[]]
    for group, optional, word in _PIECE.findall(str(text or "")):
        if group:
            options = group.split("//") if "//" in group else group.split("/")
            choices = [re.sub(r"^\((.*?)\)$", r"\1", o.strip()).strip() for o in options]
        elif word:
            choices = [word]
        else:
            choices = (permutations(parse_answerline(optional)) if optional.strip() else []) + [""]
        results = [r + [c] for r in results for c in choices][:MAX_PERMUTATIONS + 1]
    readings = {normalize(" ".join(x for x in r if x)) for r in results}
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


def is_correct(user_answer, correct_answer):
    user_answer = str(user_answer or "")
    if not user_answer.strip():
        return False
    req, opt = split_optional(correct_answer)
    base = req or opt or correct_answer
    required_perms = [normalize(p) for p in permutations(parse_answerline(base))]
    acceptable = set(required_perms)
    if req and opt:
        acceptable.update(normalize(p) for p in permutations(parse_answerline(f"{req} {opt}")))
    if "(" in str(correct_answer):
        # Any bracketed part, anywhere, may be left out (in the order written).
        acceptable.update(expand_optional(correct_answer))

    user_req, user_opt = split_optional(user_answer)
    if _matches(normalize(user_req or user_answer), acceptable):
        return True
    if user_opt and opt:
        return _matches(normalize(user_req), required_perms) and words_equiv(normalize(user_opt), normalize(opt))
    return False


def display_answer(answer):
    """Answer line as players should see it: '{Earth/Terra}' -> 'Earth or Terra'."""
    def options(m):
        group = m.group(1)
        parts = group.split("//") if "//" in group else group.split("/")
        return " or ".join(p.strip() for p in parts if p.strip())
    return _GROUP_ONLY.sub(options, str(answer or "")).strip()


_GROUP_ONLY = re.compile(r"\{([^}]+)\}")

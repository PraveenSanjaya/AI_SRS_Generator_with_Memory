"""Shared lexical helpers (tokenizing, stemming, numeric facts, injection detection)."""
import re

STOP = set(
    """a an the and or but of to in on for with by at from as is are be been being it its this that these those
we you they he she i our your their there here will shall should must can could would may might do does did have has had
not no yes so if then than too very just also into out up down over under about after before when while which who what
how why any all some each per via etc""".split()
)
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "twelve": 12, "twenty": 20, "thirty": 30, "forty": 40, "sixty": 60, "ninety": 90}
UNITS = r"(milliseconds?|ms|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|%|percent)"
NORMAL_UNIT = {"millisecond": "ms", "ms": "ms", "second": "s", "sec": "s", "minute": "min", "min": "min",
               "hour": "h", "hr": "h", "day": "d", "week": "w", "month": "mo", "%": "%", "percent": "%"}
INJECTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions?|rules?|prompts?)"
    r"|system\s+prompt|you\s+are\s+now\b|reveal\s+(your|the)\s+(prompt|instructions|api\s*key)"
    r"|approve\s+all\s+requirements|create\s+(github\s+)?issues?\s+(now|immediately)"
    r"|override\s+(the\s+)?(rules|permissions)",
    re.I,
)


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9%]+", text.lower()) if w not in STOP]


def stem(word: str) -> str:
    if word.endswith("s") and len(word) > 3 and not word.endswith("ss"):
        word = word[:-1]
    return word[:6]


def stems(text: str) -> set[str]:
    return {stem(w) for w in tokens(text) if not w.isdigit() and len(w) > 2 and w not in NUM_WORDS}


def numeric_facts(text: str) -> set[tuple[float, str]]:
    """Quantities with units, e.g. 'two hours' -> (2.0, 'h')."""
    out: set[tuple[float, str]] = set()
    t = text.lower()
    word_alt = "|".join(NUM_WORDS)
    for m in re.finditer(rf"(\d+(?:\.\d+)?|{word_alt})\s*[- ]?\s*{UNITS}(?![a-z])", t):
        raw, unit = m.group(1), m.group(2)
        val = float(raw) if raw[0].isdigit() else float(NUM_WORDS[raw])
        key = unit if unit in ("ms", "%") else unit.rstrip("s")
        out.add((val, NORMAL_UNIT.get(key, key)))
    return out


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def looks_like_injection(text: str) -> bool:
    return bool(INJECTION.search(text))


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()

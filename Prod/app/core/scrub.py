"""scrub.py -- removal of personal data from captured prompt text.

Design notes
------------
Free text written by minors cannot be reliably anonymised, only reduced in risk.
This module therefore does two things and claims nothing more:

  1. Pattern removal for identifiers that have a reliable surface form
     (e-mail, phone, Slovak birth number, IBAN, bearer-style tokens, URLs).
  2. Roster removal: the school supplies the list of names of the pupils in the
     participating classes, and every occurrence of those names -- in any Slovak
     case ending -- is replaced.  This is the part that actually matters, and it
     is why the roster never leaves the school and is passed in at run time.

Everything the module removes is counted, and the counts travel with the record,
so the thesis can report how much was removed rather than asserting that nothing
was missed.  The residual risk (a pupil naming a classmate not on the roster, or
describing themselves identifiably) is stated in the DPIA, not hidden here.

The module is deliberately dependency-free so it can run inside a mitmproxy
addon, inside a test, or as a post-hoc re-scrub of an already captured corpus.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

PLACEHOLDER = {
    "email": "[EMAIL]",
    "phone": "[TELEFON]",
    "birth_number": "[RODNE_CISLO]",
    "iban": "[IBAN]",
    "token": "[TOKEN]",
    "url": "[URL]",
    "name": "[MENO]",
    "long_digits": "[CISLO]",
}

# --- patterns ---------------------------------------------------------------
# Ordered: the more specific patterns run first so that, for example, a birth
# number is not first eaten by the generic long-digit rule.
PATTERNS: list[tuple[str, re.Pattern]] = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    # Slovak birth number: 6 digits, slash, 3 or 4 digits
    ("birth_number", re.compile(r"\b\d{6}\s?/\s?\d{3,4}\b")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}[ ]?(?:[A-Z0-9]{4}[ ]?){2,7}[A-Z0-9]{1,4}\b")),
    # +421 903 123 456, 0903 123 456, 02/1234 5678 -- prefix plus 8 to 9 further
    # digits with arbitrary separators; the lookarounds stop it from biting into
    # a longer digit run, which the long_digits rule handles instead.
    ("phone", re.compile(r"(?<!\d)(?:\+421|00421|0)[\s/-]?\d(?:[\s/-]?\d){7,8}(?!\d)")),
    ("token", re.compile(r"\b(?:sk-|ey[JI]|Bearer\s+)[A-Za-z0-9._\-]{16,}")),
    ("url", re.compile(r"https?://[^\s<>\"']+")),
    # any remaining run of 9+ digits (student IDs, card numbers, ISIC, ...)
    ("long_digits", re.compile(r"(?<!\d)\d{9,}(?!\d)")),
]

# Slovak case endings that may follow a name stem.  Matching a stem plus an
# optional ending catches "Mykytovi", "Prykhodkovi", "Zuzane" without a
# morphological analyser.  Longer endings must come first so the alternation
# prefers them.
_NAME_SUFFIX = (r"(?:ovcov|ovej|ovou|ovci|ovi|ove|ovu|ova|ami|och|ou|om|mi|ka|ke|ku|kou|ko"
                r"|a|e|i|y|u|o)?")


def _stem(folded: str) -> str:
    """Drop one trailing vowel so that "zuzana" also matches "zuzane".

    Over-stripping is the safe direction here: a stem that is too short only
    causes over-removal, which is visible in the counts, whereas a stem that is
    too long silently leaves a name in the corpus.  Names of three characters or
    fewer are left intact so that the word boundary still carries the work.
    """
    if len(folded) > 3 and folded[-1] in "aeiouy":
        return folded[:-1]
    return folded


def _alt_stems(folded: str) -> set[str]:
    """Stems a Slovak declension reaches that one dropped vowel does not.

    Feminine surnames in -ová decline on the stem before it: Nováková ->
    Novákovej, Novákovou (stem "novak"). A mobile e or o before the last
    consonant drops out: Peter -> Petrovi, Marek -> Marka, Pavol -> Pavla.
    Without these, "Napíš Novákovej" kept the name (found 2026-11-14). Extra
    stems can only remove more, which is the safe direction (see `_stem`).
    """
    out: set[str] = set()
    if folded.endswith("ova") and len(folded) > 5:
        out.add(folded[:-3])
    m = re.match(r"^(.*[^aeiouy])([eo])([lrkcn])$", folded)
    if m and len(m.group(1)) + 1 >= 3:
        out.add(m.group(1) + m.group(3))
    return out


# Pupils call each other by nicknames: Peter is "Peťo", Zuzana is "Zuzka",
# Marián is "Majo". A nickname is added only for a name that is on the class
# roster, so the list can only remove more words when such a pupil is in the
# class. Forms are folded (no diacritics) and at least four letters long;
# nicknames that are also common words ("samo", "vera" -> "veru", "sebo" ->
# "sebou", "tomi" next to "tom") are left out on purpose.
_DIMINUTIVES = {
    "peter": ("peto", "peta", "petko"), "pavol": ("palo", "palko", "palino"),
    "jan": ("jano", "janko"), "jozef": ("jozo", "jozko"), "michal": ("miso", "misko"),
    "martin": ("mato", "martinko"), "marian": ("majo", "majko"), "tomas": ("tomasko",),
    "lukas": ("luky", "lukasko"), "jakub": ("kubo", "kubko"), "frantisek": ("fero", "ferko"),
    "stefan": ("stevo", "stefko", "pista"), "juraj": ("juro", "jurko", "duro"),
    "andrej": ("ondro", "andy"), "samuel": ("samko",), "daniel": ("dano", "danko"),
    "dominik": ("domino",), "adam": ("adamko",), "richard": ("riso", "risko"),
    "rastislav": ("rasto", "rastik"), "radoslav": ("rado", "radko"),
    "vladimir": ("vlado", "vladko"), "miroslav": ("miro", "mirko"),
    "stanislav": ("stano", "stanko"), "lubomir": ("lubo", "lubko"), "lubos": ("lubo",),
    "roman": ("romko",), "zuzana": ("zuza", "zuzka"), "maria": ("majka",),
    "katarina": ("katka",), "jana": ("janka",), "eva": ("evka",), "lucia": ("lucka",),
    "petra": ("petka",), "veronika": ("veronka",), "kristina": ("kika", "kristinka"),
    "barbora": ("barborka",), "natalia": ("natalka", "natka"), "nikola": ("niki", "nikolka"),
    "nikoleta": ("niki",), "alexandra": ("saska", "sasa"), "simona": ("simonka",),
    "tereza": ("terka",), "monika": ("monca",), "michaela": ("miska",),
    "viktoria": ("viki",), "ema": ("emka",), "alena": ("alenka",), "anna": ("anka", "anicka"),
    "gabriela": ("gabika", "gabi"), "helena": ("helenka",), "ivana": ("ivka",),
    "jarmila": ("jarka",), "nina": ("ninka",), "silvia": ("silvka",), "sona": ("sonka",),
}


def _fold(text: str) -> str:
    """Lowercase and strip diacritics, for accent-insensitive matching."""
    t = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


@dataclass
class ScrubResult:
    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def removed(self) -> int:
        return sum(self.counts.values())


class Scrubber:
    """Reusable scrubber.  Build once per capture session with the class roster."""

    def __init__(self, roster: list[str] | None = None, min_name_len: int = 3):
        self.min_name_len = min_name_len
        self._name_re = self._build_roster_regex(roster or [])

    def _build_roster_regex(self, roster: list[str]) -> re.Pattern | None:
        stems: set[str] = set()
        for full in roster:
            for part in re.split(r"[\s,;]+", full.strip()):
                if len(part) >= self.min_name_len:
                    folded = _fold(part)
                    stems.add(re.escape(_stem(folded)))
                    stems.update(re.escape(a) for a in _alt_stems(folded))
                    for d in _DIMINUTIVES.get(folded, ()):
                        stems.add(re.escape(d))
                        if len(_stem(d)) >= 4:              # zuzka -> zuzk: Zuzke, Zuzkou
                            stems.add(re.escape(_stem(d)))
                        if d.endswith("o"):                 # peto -> petov: Peťovi, Peťov
                            stems.add(re.escape(d[:-1] + "ov"))
        if not stems:
            return None
        longest_first = sorted(stems, key=len, reverse=True)
        return re.compile(r"\b(?:" + "|".join(longest_first) + r")" + _NAME_SUFFIX + r"\b")

    def scrub(self, text: str) -> ScrubResult:
        if not text:
            return ScrubResult("", {})
        counts: dict[str, int] = {}
        out = text

        for label, pat in PATTERNS:
            out, n = pat.subn(PLACEHOLDER[label], out)
            if n:
                counts[label] = counts.get(label, 0) + n

        if self._name_re is not None:
            out, n = self._scrub_names(out)
            if n:
                counts["name"] = n

        return ScrubResult(out, counts)

    def _scrub_names(self, text: str) -> tuple[str, int]:
        """Match on the accent-folded text but splice the original string, so
        that the surrounding text keeps its diacritics untouched."""
        folded = _fold(text)
        # folding is length-preserving for Slovak (NFKD combining marks are
        # dropped one-for-one only where they were separate code points), so
        # verify before trusting offsets
        if len(folded) != len(text):
            # fall back to the safe but lossy route
            new, n = self._name_re.subn(PLACEHOLDER["name"], folded)
            return new, n
        spans = [m.span() for m in self._name_re.finditer(folded)]
        if not spans:
            return text, 0
        pieces, last = [], 0
        for a, b in spans:
            pieces.append(text[last:a])
            pieces.append(PLACEHOLDER["name"])
            last = b
        pieces.append(text[last:])
        return "".join(pieces), len(spans)


def scrub(text: str, roster: list[str] | None = None) -> ScrubResult:
    """Convenience wrapper for one-off use."""
    return Scrubber(roster).scrub(text)

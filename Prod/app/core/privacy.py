"""privacy.py -- what the lesson app removes from free text before it is written.

The consent (Appendix E) promises that names, addresses and contact details are
removed from the text of pupils' questions automatically. The capture layer
(`ai-prompt-monitor/mitm/scrub.py`) does that for intercepted traffic; the lesson
app, which writes the prompts itself, wrote them verbatim (found 2026-11-14).
This module reuses that scrubber, with two changes for lesson text, where
numbers are the subject matter:

  * no "long_digits" rule: "pole s 1000000000 prvkami" or 2^30 = 1073741824 is
    the lesson, not an identifier;
  * a stricter phone rule: only the shapes of Slovak phone numbers (0 + 9 digits,
    or +421 / 00421 + 9 digits, in groups of two or more digits), so an array
    typed as "0 1 2 3 4 5 6 7 8" stays an array.

Names come from the class roster, which the school holds. It is read when the
server starts and is never written anywhere. The model still receives what the
pupil typed (processing by the provider is covered by the DPIA); what is removed
is what the study STORES. Every removal is counted on the event, so the thesis
can report how much was removed instead of asserting that nothing was missed.

Standard library only: in the school kit `scrub.py` sits next to this file, in
the repository it is found in ai-prompt-monitor/mitm.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "ai-prompt-monitor" / "mitm"):
    if (_p / "scrub.py").exists() and str(_p) not in sys.path:
        sys.path.append(str(_p))
import scrub                                                    # noqa: E402

# a candidate: an optional international prefix or a leading 0, then digit groups
# of at least two digits; `_phone` keeps it only when the digit count is a phone's
_PHONE_CANDIDATE = re.compile(
    r"(?<![\d+])(?:(?:\+|00)421[\s/-]?|0)\d{1,4}(?:[\s/-]?\d{2,4}){1,4}(?!\d)")
# a mobile number written without its leading 0, the way people say it aloud:
# "905 123 456", "905123456". Nine digits starting with 9, in groups of three or
# in one piece; a decimal number ("905,123") is not one.
_MOBILE_NO_ZERO = re.compile(r"(?<![\d+,.])9\d{2}(?:[ /-]?\d{3}){2}(?![\d,.]\d)")
_SHARED = [(label, pat) for label, pat in scrub.PATTERNS
           if label not in ("phone", "long_digits")]


def _is_phone(candidate: str) -> bool:
    digits = re.sub(r"\D", "", candidate)
    if digits.startswith("00421"):
        digits = digits[2:]
    return (digits.startswith("421") and len(digits) == 12) or \
           (digits.startswith("0") and len(digits) == 10) or \
           (len(digits) == 9 and digits[0] == "9" and digits[1] in "0145"
            and digits[3:] != "000000")    # 09x0..09x5 are the mobile ranges;
                                           # "900 000 000" is a number of elements


def read_roster(path: str | Path | None) -> list[str]:
    """Names of the pupils. Either one name per line, or the school's own list
    from KODY.cmd, `ZOZNAM-kody-XX.csv` ("kod;meno ziaka" per line, the header
    and codes without a name skipped). Blank lines and # comments are skipped."""
    if not path:
        return []
    names = []
    for ln in Path(path).read_text(encoding="utf-8-sig").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if ";" in ln:
            code, name = (x.strip() for x in ln.split(";", 1))
            if code.lower().startswith("kod") or not name:
                continue                                  # the header, or no name yet
            ln = name
        names.append(ln)
    return names


class LessonScrubber(scrub.Scrubber):
    """`scrub.Scrubber` with the lesson's pattern set (see the module notes)."""

    def scrub(self, text: str) -> scrub.ScrubResult:
        if not text:
            return scrub.ScrubResult("", {})
        counts: dict[str, int] = {}
        out = text
        # e-mail, birth number, IBAN, token and URL first (as in scrub.py), so
        # digits inside a URL or an e-mail are not read as a phone number
        for label, pat in _SHARED:
            out, n = pat.subn(scrub.PLACEHOLDER[label], out)
            if n:
                counts[label] = counts.get(label, 0) + n
        hits = 0

        def phone(m: re.Match) -> str:
            nonlocal hits
            if _is_phone(m.group(0)):
                hits += 1
                return scrub.PLACEHOLDER["phone"]
            return m.group(0)

        out = _PHONE_CANDIDATE.sub(phone, out)
        out = _MOBILE_NO_ZERO.sub(phone, out)
        if hits:
            counts["phone"] = hits
        if self._name_re is not None:
            out, n = self._scrub_names(out)
            if n:
                counts["name"] = n
        return scrub.ScrubResult(out, counts)

    def clean(self, text: str) -> tuple[str, dict]:
        """The text to store and what was removed from it ({} when nothing)."""
        r = self.scrub(text or "")
        return r.text, r.counts

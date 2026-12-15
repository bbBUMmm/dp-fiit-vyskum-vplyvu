"""content.py -- lessons, activity packs, tests and questionnaires, checked at start.

The content stays in files (answer 41): `content/tasks/*.json` (lessons),
`content/activities/*.json` (activity packs), `content/testy/*.txt` (tests T1,
T3, T4 and questionnaires D0 to D4, the only copy), `content/banks/*.json`
(the earlier instruments), `content/prednasky/*.txt` (the teacher's scripts),
and `content/topics.toml`, which ties them to a topic.

Everything is loaded and validated once, at start-up, with the same checks the
kit ran (`testy.load_catalog` validates every test against its specification,
`bank.load_all` every bank, `activities.load_packs` every pack). A broken file
stops the start with its name and line, instead of a lesson.

The CONTENT VERSION is a hash of every content file. It is written into every
record and every class session, so the analysis can tell which version of a
test or a lesson a pupil saw (answer 52: frozen content).
"""
from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import activities as act
import bank
import testy
from pedagogy import Lesson, load_lesson

SUBJECT_LABELS = {"informatika": "Informatika", "matematika": "Matematika",
                  "fyzika": "Fyzika"}
TEST_LABELS = {"T1": "Vstupný test", "T3": "Test na konci hodiny", "T4": "Záverečný test"}


class ContentError(ValueError):
    pass


@dataclass
class Topic:
    id: str
    subject: str
    title: str
    lesson_file: Path | None
    packs: list
    lecture_file: Path | None
    forms: dict = field(default_factory=dict)       # "T1" -> form id

    @property
    def has_lesson(self) -> bool:
        return self.lesson_file is not None

    def lesson(self) -> Lesson:
        """A fresh copy: each class session gets its own task objects."""
        if not self.lesson_file:
            raise ContentError(f"téma {self.id} nemá hodinu")
        return load_lesson(self.lesson_file)


class Content:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise ContentError(f"priečinok s obsahom {self.root} neexistuje")
        # the test parser and the bank loader look for their folders next to
        # themselves in the kit; here they are told where the content is
        testy.ROOTS = (self.root / "testy",)
        bank.BANKS = self.root / "banks"
        try:
            self.catalog = testy.load_catalog()
        except testy.TestError as e:
            raise ContentError(f"testy: {e}") from None
        try:
            self.banks = bank.load_all()
        except (bank.BankError, ValueError) as e:
            raise ContentError(f"banks: {e}") from None
        try:
            self.packs = act.load_packs(self.root / "activities")
        except act.ActivityError as e:
            raise ContentError(f"activities: {e}") from None
        self.topics = self._topics()
        self.version = self._version()

    def _topics(self) -> dict[str, Topic]:
        p = self.root / "topics.toml"
        try:
            raw = tomllib.loads(p.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise ContentError(f"{p}: {e}") from None
        out: dict[str, Topic] = {}
        for t in raw.get("topics", []):
            tid = t["id"]
            lf = (self.root / t["lesson"]) if t.get("lesson") else None
            if lf and not lf.is_file():
                raise ContentError(f"téma {tid}: súbor hodiny {lf} neexistuje")
            lec = (self.root / t["lecture"]) if t.get("lecture") else None
            for pk in t.get("packs", []):
                if pk not in self.packs:
                    raise ContentError(f"téma {tid}: neznámy balík aktivít {pk}")
            top = Topic(tid, t["subject"], t["title"], lf, list(t.get("packs", [])),
                        lec if lec and lec.is_file() else None)
            if lf:
                lesson = load_lesson(lf)                # validated now, not in class
                if lesson.subject != top.subject:
                    raise ContentError(f"téma {tid}: hodina je z predmetu {lesson.subject}")
            for f in self.catalog.values():
                if f.is_test and f.topic == tid:
                    top.forms[f.test] = f.id
            for test in ("T1", "T3", "T4"):
                if test not in top.forms:
                    raise ContentError(f"téma {tid}: chýba test {test} v testy/")
            out[tid] = top
        if not out:
            raise ContentError("topics.toml neobsahuje žiadnu tému")
        return out

    def _version(self) -> str:
        h = hashlib.sha256()
        for p in sorted(self.root.rglob("*")):
            if p.is_file():
                h.update(str(p.relative_to(self.root)).encode("utf-8"))
                h.update(p.read_bytes())
        return h.hexdigest()[:12]

    # --- what a class session may run ------------------------------------------
    def questionnaires(self) -> list[str]:
        """Questionnaires a teacher starts on their own (D0, the entry one).
        D1, D3 and D4 are already inside T1, T3 and T4 (testy.compose adds the
        questionnaire a test names in its head), so they are not offered twice."""
        inside = {(f.head.get("Dotazník") or "").split()[0]
                  for f in self.catalog.values() if f.is_test and f.head.get("Dotazník")}
        return sorted(f.id for f in self.catalog.values()
                      if not f.is_test and f.id not in inside)

    def parts_for(self, topic: Topic, admin: bool = False) -> list[dict]:
        """The parts in the order the teacher runs them: the entry questionnaire
        (D0, once, before the first test), T1, the lesson, T3, T4."""
        out = []
        for q in self.questionnaires():
            f = self.catalog[q]
            out.append(dict(id=q, kind="questionnaire",
                            label=f"Dotazník {q}: {f.title_lines[0].split('·')[-1].strip()}"
                            if f.title_lines else f"Dotazník {q}"))
        for test in ("T1",):
            out.append(self._form_part(topic.forms[test], TEST_LABELS[test]))
        if topic.has_lesson:
            out.append(dict(id="lesson", kind="lesson", label="Hodina"))
        for test in ("T3", "T4"):
            out.append(self._form_part(topic.forms[test], TEST_LABELS[test]))
        if admin:
            for bid, b in sorted(self.banks.items()):
                out.append(dict(id=f"BANK:{bid}", kind="bank", label=f"Pôvodný nástroj: {b.title}"))
        return out

    def _form_part(self, fid: str, label: str) -> dict:
        # what the pupil sits: the test with its questionnaire (D1 in T1, D3 in
        # T3, D4 around T4), counted as the pupil's page counts it
        f = self.catalog[fid]
        b = testy.compose(fid, self.catalog, None)
        return dict(id=fid, kind="test", test=f.test, label=f"{label} ({fid})",
                    items=len(b.items), minutes=round(b.minutes))

    def compose(self, part: str, condition: str | None):
        """(bank, form_info) for a test part, exactly as runner.py composed it."""
        if part.startswith("BANK:"):
            b = self.banks.get(part[5:])
            if b is None:
                raise ContentError(f"neznámy nástroj {part}")
            if any(i.conditions for i in b.items) and not condition:
                raise ContentError(f"{b.title} má otázky, ktoré závisia od podmienky hodiny; "
                                   f"spustite ho v hodine s podmienkou K, G alebo A")
            return b, None
        if part not in self.catalog:
            raise ContentError(f"neznámy test {part}")
        form = self.catalog[part]
        b = testy.compose(part, self.catalog, condition)
        info = dict(id=form.id, test=form.test, subject=form.subject, topic=form.topic,
                    topicTitle=form.topic_title, titleLines=form.title_lines,
                    instructions=form.instructions,
                    points=form.max_points, minutes=b.minutes)
        return b, info

    def topic_of_form(self, fid: str) -> str | None:
        f = self.catalog.get(fid)
        return f.topic if f and f.is_test else None

    def paper_sheet(self, fid: str) -> str:
        f = self.catalog[fid]
        return testy.pupil_sheet(f)

    def lecture(self, topic: Topic) -> str:
        if not topic.lecture_file:
            return ""
        return topic.lecture_file.read_text(encoding="utf-8")

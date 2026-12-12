"""runs.py -- RUNS/: the data of every lesson and test, one JSON file per pupil.

    RUNS/
      prod_run_<School>_<DD-MM-YYYY>_<HH-MM-SS>/   one per school, made when the school's first
                                                    lesson starts: the real collection
      test_run_<School>_<DD-MM-YYYY>_<HH-MM-SS>/   one per test run the researcher switches on
                                                    (Výskum -> Prehľad), for the school or one class
        CLASS_<label>/
          INFORMATICS/   MATHEMATICS/   PHYSICS/
            LESSON_<None|G|A>_<DD-MM-YYYY>_<HH-MM-SS>/   the lesson: None without AI,
                                                         G generative AI, A adaptive AI
            INTRODUCTION_ASSIGNMENT_<...>/               the entry test (T1)
            END_LESSON_ASSIGNMENT_<...>/                 the test at the end of the lesson
                                                         (T3 in the code, T2 on the slides)
            FINAL_ASSIGNMENT_<...>/                      the delayed test (T4 in the code,
                                                         T3 on the slides)
            QUESTIONNAIRE_<...>/                         the questionnaire D0
              <code>.json        one pupil, named by their code (GY-K7M4P-Q.json): every
                                 record of this part and every measure
              _PART.json         the part: class, times, versions, class-level records

WHICH RUN. Decided when the teacher starts the lesson: the test run of the
school (or of that class) if one is switched on, otherwise the school's
production run. A lesson keeps its run until it is closed, even if the test
run is switched off in the meantime. The time in a part folder's name is
when that part was first started.

THE FILES are rewritten from the application's journal (data/schools/*.jsonl,
in the kit's formats, which stays the record): a few seconds after anything
changes, at once when a lesson is closed, and all of them by
`python -m app rebuild-runs`. A pupil without consent has no file; a pupil
who withdraws loses it together with their records.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import events as ev
import metrics
import results
import scoring
from events import pseudonymise

from .web import HttpError, log

SUBJECT_DIRS = {"informatika": "INFORMATICS", "matematika": "MATHEMATICS", "fyzika": "PHYSICS"}
TEST_DIRS = {"T1": "INTRODUCTION_ASSIGNMENT", "T3": "END_LESSON_ASSIGNMENT",
             "T4": "FINAL_ASSIGNMENT"}
LESSON_DIRS = {"K": "LESSON_None", "G": "LESSON_G", "A": "LESSON_A"}
ASSISTANT = {"K": "none", "G": "generative", "A": "adaptive"}
PART_FILE = "_PART.json"
FLUSH_EVERY_S = 5.0
WITHDRAWN = {ev.CONSENT_WITHDRAWN, "withdraw"}     # the markers a withdrawal leaves


def stamp(t: float) -> str:
    """04-12-2026_13-45-23: day, month, year, hours, minutes, seconds, local time.
    Dashes, because a colon is not allowed in a Windows file name."""
    return time.strftime("%d-%m-%Y_%H-%M-%S", time.localtime(t))


def safe(text: str) -> str:
    """A name that works in a folder name everywhere: no diacritics, no spaces."""
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^A-Za-z0-9.\-]+", "_", s).strip("_.")
    return s or "x"


def iso(t) -> str | None:
    """Local time with its offset: readable and never ambiguous."""
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds") if t else None


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue                       # a torn last line
        if isinstance(r, dict):
            out.append(r)
    return out


def write_json(path: Path, doc: dict) -> None:
    """Whole or not at all: whoever opens the file never sees half of it."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class Runs:
    def __init__(self, ctx):
        self.ctx = ctx
        self.root = Path(ctx.cfg.runs_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()          # which run, which folder; what is to be written
        self.writing = threading.Lock()        # one writer at a time
        self.dirty: dict[tuple[str, str], set | None] = {}     # None: every pupil
        self._banks = None
        self._entry: dict = {}                 # per flush: entry-test rows of a class and topic

    # ============================================================== runs
    def target(self, klass):
        """The run a lesson of this class goes to now; None while the school has
        neither a production run nor a test run for it."""
        store = self.ctx.store
        t = store.active_test_run(klass.school)
        if t is not None and t["class_id"] in (None, klass.id):
            return t
        return store.prod_run(klass.school)

    def for_new_session(self, klass):
        with self.lock:
            r = self.target(klass)
            if r is None:                      # the school's first lesson
                r = self._create("prod", klass.school, None, "system")
            self.ensure_class(r, klass)
            return r

    def prod_for(self, school_id: str):
        with self.lock:
            return (self.ctx.store.prod_run(school_id)
                    or self._create("prod", school_id, None, "system"))

    def _create(self, kind: str, school_id: str, class_id: str | None, by: str):
        store = self.ctx.store
        t = time.time()
        base = f"{kind}_run_{safe(self.ctx.cfg.schools[school_id].name)}_{stamp(t)}"
        name, n = base, 1
        while (self.root / name).exists() or store.run_by_folder(name) is not None:
            n += 1
            name = f"{base}_{n}"
        rid = store.run_add(kind, school_id, class_id, name, t, by)
        (self.root / name).mkdir(parents=True, exist_ok=True)
        log("info", "run created", kind=kind, school=school_id, folder=name)
        return store.run(rid)

    def start_test(self, school_id: str, class_id: str | None, by: str):
        cfg = self.ctx.cfg
        if school_id not in cfg.schools:
            raise HttpError(400, "Vyberte školu.")
        if class_id and (class_id not in cfg.classes
                         or cfg.classes[class_id].school != school_id):
            raise HttpError(400, "Táto trieda nie je zo zvolenej školy.")
        with self.lock:
            if self.ctx.store.active_test_run(school_id) is not None:
                raise HttpError(409, "Pre túto školu už testovací beh beží. Najprv ho vypnite.")
            r = self._create("test", school_id, class_id or None, by)
            if class_id:
                self.ensure_class(r, cfg.classes[class_id])
            return r

    def stop_test(self, school_id: str, by: str):
        with self.lock:
            r = self.ctx.store.active_test_run(school_id)
            if r is None:
                raise HttpError(409, "Pre túto školu testovací beh nebeží.")
            self.ctx.store.run_end(r["id"], by)
            return self.ctx.store.run(r["id"])

    def describe(self, r, sessions: int | None = None) -> dict:
        cfg = self.ctx.cfg
        sch = cfg.schools.get(r["school"])
        k = cfg.classes.get(r["class_id"]) if r["class_id"] else None
        return dict(id=r["id"], kind=r["kind"], school=r["school"],
                    schoolName=sch.name if sch else r["school"], classId=r["class_id"],
                    className=k.label if k else r["class_id"], folder=r["folder"],
                    startedAt=r["started_at"], startedBy=r["started_by"],
                    endedAt=r["ended_at"], endedBy=r["ended_by"],
                    on=r["kind"] == "test" and r["ended_at"] is None, sessions=sessions)

    # ============================================================== folders
    def class_dir(self, run, class_id: str) -> Path:
        k = self.ctx.cfg.classes.get(class_id)
        return self.root / run["folder"] / f"CLASS_{safe(k.label if k else class_id)}"

    def ensure_class(self, run, klass) -> Path:
        d = self.class_dir(run, klass.id)
        for sub in SUBJECT_DIRS.values():
            (d / sub).mkdir(parents=True, exist_ok=True)
        return d

    def part_kind(self, condition: str | None, part: str) -> str:
        if part == "lesson":
            return LESSON_DIRS.get(condition or "K", "LESSON_None")
        if part.startswith("BANK:"):
            return f"BANK_{safe(part[5:])}"
        f = self.ctx.content.catalog.get(part)
        if f is not None and f.is_test and f.test in TEST_DIRS:
            return TEST_DIRS[f.test]
        if f is not None and not f.is_test:
            return "QUESTIONNAIRE" if part == "D0" else f"QUESTIONNAIRE_{safe(part)}"
        return f"PART_{safe(part)}"

    def part_dir(self, sid: str, part: str, at: float | None = None,
                 create: bool = True) -> Path | None:
        """The folder of one part of one class session, made the first time the
        part starts and named by that time; the same folder after a pause or a
        restart."""
        store = self.ctx.store
        rel = store.part_folder(sid, part)
        if rel is None:
            if not create:
                return None
            with self.lock:
                rel = store.part_folder(sid, part)
                if rel is None:
                    row = store.session(sid)
                    run = store.run(row["run_id"])
                    if row["class_id"] in self.ctx.cfg.classes:
                        self.ensure_class(run, self.ctx.cfg.classes[row["class_id"]])
                    parent = (self.class_dir(run, row["class_id"])
                              / SUBJECT_DIRS.get(row["subject"], safe(row["subject"]).upper()))
                    base = f"{self.part_kind(row['condition'], part)}_{stamp(at or time.time())}"
                    name, n = base, 1
                    while ((parent / name).exists()
                           or store.folder_taken((parent / name).relative_to(self.root).as_posix())):
                        n += 1
                        name = f"{base}_{n}"
                    rel = (parent / name).relative_to(self.root).as_posix()
                    store.add_part_folder(sid, part, rel)
        d = self.root / rel
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ============================================================== what changed
    def touch(self, sid: str, part: str, pupils) -> None:
        if isinstance(pupils, str):
            pupils = (pupils,)
        with self.lock:
            key = (sid, part)
            if key in self.dirty and self.dirty[key] is None:
                return
            self.dirty.setdefault(key, set()).update(p for p in pupils if p)

    def touch_all(self, sid: str, part: str) -> None:
        with self.lock:
            self.dirty[(sid, part)] = None

    def touch_session(self, sid: str) -> None:
        for r in self.ctx.store.part_folders_of(sid):
            self.touch_all(sid, r["part"])

    def flush(self, sid: str | None = None) -> int:
        """Write what changed (of one class session, or of all). Returns the
        number of pupil files written."""
        with self.lock:
            keys = [k for k in self.dirty if sid is None or k[0] == sid]
            work = [(k, self.dirty.pop(k)) for k in keys]
        if not work:
            return 0
        n = 0
        with self.writing:
            self._entry = {}
            for (s, part), who in work:
                try:
                    n += self._write_part(s, part, who)
                except Exception as e:          # one bad part must not stop the others
                    log("error", "RUNS: part not written", session=s, part=part,
                        error=f"{type(e).__name__}: {e}")
        return n

    def start(self, every_s: float = FLUSH_EVERY_S) -> None:
        def loop():
            while True:
                time.sleep(every_s)
                try:
                    self.flush()
                except Exception as e:            # never kill the server over it
                    log("error", "RUNS writer", error=str(e))

        threading.Thread(target=loop, name="runs-writer", daemon=True).start()

    def rebuild(self) -> dict:
        """Every part folder and every file again, from the journal: after a
        restore, or when RUNS was moved or deleted."""
        store, classes = self.ctx.store, self.ctx.cfg.classes
        for r in store.runs():                     # also a test run nothing ran in yet
            (self.root / r["folder"]).mkdir(parents=True, exist_ok=True)
            if r["class_id"] in classes:
                self.ensure_class(r, classes[r["class_id"]])
        sessions = 0
        for row in store.q("SELECT * FROM sessions ORDER BY created_at"):
            if row["run_id"] is None:              # a class session from before RUNS
                if row["school"] not in self.ctx.cfg.schools:
                    continue
                store.set_session_run(row["id"], self.prod_for(row["school"])["id"])
                row = store.session(row["id"])
            if row["class_id"] in classes:
                self.ensure_class(store.run(row["run_id"]), classes[row["class_id"]])
            for part, t in store.first_starts(row["id"]):
                self.part_dir(row["id"], part, at=t)
            self.touch_session(row["id"])
            sessions += 1
        return dict(sessions=sessions, files=self.flush())

    def forget_pupil(self, school: str, p: str) -> int:
        """After the journal lost a pupil's records: their files go too."""
        code = self.code_of(school, p)
        n = 0
        for r in self.ctx.store.part_folders_of_school(school):
            if code and (self.root / r["folder"] / f"{code}.json").exists():
                self.touch(r["session_id"], r["part"], p)
                n += 1
        self.flush()
        return n

    # --- the pupil's code: the files are named by it -----------------------------------
    def codes_of(self, row) -> dict[str, str]:
        """{pseudonym: code} of the class of a class session. The journal keeps the
        pseudonym; the file carries the code the pupil types (GY-K7M4P-Q)."""
        school = self.ctx.cfg.schools.get(row["school"])
        if school is None:
            return {}
        return {pseudonymise(school.salt, x["code"]): x["code"]
                for x in self.ctx.store.codes_of(row["class_id"], active_only=False)}

    def code_of(self, school_id: str, p: str) -> str | None:
        school = self.ctx.cfg.schools.get(school_id)
        if school is None:
            return None
        for x in self.ctx.store.q("SELECT code FROM codes WHERE school=?", (school_id,)):
            if pseudonymise(school.salt, x["code"]) == p:
                return x["code"]
        return None

    # ============================================================== writing a part
    def banks(self) -> dict:
        if self._banks is None:
            self._banks = results.all_banks()
        return self._banks

    def _write_part(self, sid: str, part: str, who) -> int:
        store = self.ctx.store
        row = store.session(sid)
        if row is None or row["run_id"] is None:
            return 0
        rel = store.part_folder(sid, part)
        if rel is None:
            return 0                  # the part has not started: its folder and files come then
        d = self.root / rel
        d.mkdir(parents=True, exist_ok=True)
        head = self._head(row, part, rel)
        names = self.codes_of(row)
        if part == "lesson":
            docs, extra = self._lesson(row, head, who, d, names)
        else:
            docs, extra = self._test(row, part, head, who, d, names)
        n = 0
        for p, doc in docs.items():
            f = d / f"{names.get(p, p)}.json"
            if doc is None:
                if f.exists():
                    f.unlink()
            else:
                write_json(f, doc)
                n += 1
        pupils = sorted(x.stem for x in d.glob("*.json") if not x.name.startswith("_"))
        write_json(d / PART_FILE, dict(head, pupils=len(pupils),
                                       pupilFiles=[f"{p}.json" for p in pupils],
                                       dataCheck=store.check_of(sid), **extra))
        return n

    def _head(self, row, part: str, rel: str) -> dict:
        cfg, content, store = self.ctx.cfg, self.ctx.content, self.ctx.store
        run = store.run(row["run_id"])
        school = cfg.schools.get(row["school"])
        klass = cfg.classes.get(row["class_id"])
        topic = content.topics.get(row["topic"])
        form = content.catalog.get(part)
        first, last, times = store.part_times(row["id"], part)
        cond = row["condition"]
        return {
            "run": dict(kind=run["kind"], folder=run["folder"], startedAt=iso(run["started_at"])),
            "school": dict(id=row["school"], name=school.name if school else row["school"]),
            "class": dict(id=row["class_id"], label=klass.label if klass else row["class_id"]),
            "subject": row["subject"],
            "topic": dict(id=row["topic"], title=topic.title if topic else row["topic"]),
            "part": dict(id=part,
                         type="LESSON" if part == "lesson" else self.part_kind(cond, part),
                         test=form.test if form is not None and form.is_test else None,
                         folder=rel, startedAt=iso(first),
                         stoppedAt=iso(last) if last and times else None, timesStarted=times),
            "condition": cond,
            "assistant": ASSISTANT.get(cond) if cond else None,
            "period": row["period"],
            "classSession": dict(id=row["id"], createdAt=iso(row["created_at"]),
                                 createdBy=row["created_by"], closedAt=iso(row["closed_at"])),
            "versions": dict(app=row["app_version"], content=row["content_version"]),
            "writtenAt": iso(time.time()),
        }

    @staticmethod
    def _targets(by: dict, who, d: Path, names: dict) -> set:
        if who is None:          # everyone: also a file whose records are gone
            back = {code: p for p, code in names.items()}
            return set(by) | {back.get(x.stem, x.stem) for x in d.glob("*.json")
                              if not x.name.startswith("_")}
        return {p for p in who if p and p != ev.CLASS}

    # --- the lesson ------------------------------------------------------------------
    def _lesson(self, row, head: dict, who, d: Path, names: dict):
        path = self.ctx.data_dir / "schools" / row["school"] / f"events_{row['id']}.jsonl"
        by: dict[str, list] = {}
        for r in read_jsonl(path):
            if r.get("session") == row["id"]:
                by.setdefault(r.get("pseudonym") or "", []).append(r)
        class_records = by.pop(ev.CLASS, [])
        by.pop("", None)
        by.pop("unset", None)
        docs = {}
        for p in self._targets(by, who, d, names):
            evs = by.get(p, [])
            if not any(e.get("kind") not in WITHDRAWN for e in evs):
                docs[p] = None
                continue
            doc = dict(code=names.get(p), pseudonym=p, **head)
            try:
                doc["measures"] = metrics.pupil_metrics(evs)
            except Exception as e:                 # the records are kept even so
                doc["measures"] = None
                doc["measuresError"] = f"{type(e).__name__}: {e}"
            doc["records"] = evs
            docs[p] = doc
        return docs, dict(classRecords=class_records)

    # --- a test or a questionnaire --------------------------------------------------------
    def _test(self, row, part: str, head: dict, who, d: Path, names: dict):
        bank_id = part[5:] if part.startswith("BANK:") else part
        path = (self.ctx.data_dir / "schools" / row["school"]
                / f"odpovede_{row['id']}_{bank_id}.jsonl")
        by: dict[str, list] = {}
        for r in read_jsonl(path):
            if r.get("session") == row["id"] and r.get("bank") == bank_id:
                by.setdefault(r.get("pseudonym") or "", []).append(r)
        by.pop("", None)
        banks = self.banks()
        meta = {i.id: i for i in banks[bank_id].items} if bank_id in banks else {}
        answers = [r for recs in by.values() for r in recs if r.get("ev") == "answer"]
        scored_by, table, err = self._score(answers, banks)
        entry = self._entry_rows(row, part)
        docs = {}
        for p in self._targets(by, who, d, names):
            recs = by.get(p, [])
            if not any(r.get("ev") not in WITHDRAWN for r in recs):
                docs[p] = None
                continue
            items, questionnaire = [], []
            for r, s in scored_by.get(p, []):
                it = meta.get(r.item_id)
                if it is not None and getattr(it, "kind", "") == "psych":
                    questionnaire.append(dict(item=r.item_id, answer=r.raw, seconds=r.seconds,
                                              at=r.timestamp))
                    continue
                items.append(dict(
                    item=r.item_id, answer=r.raw, correct=s.correct, points=s.points,
                    maxPoints=s.max_points, chosen=s.chosen, diagnosis=s.diagnosis or None,
                    pending=s.pending, note=s.note or None, level=s.level or None,
                    skill=s.skill or None, anchor=s.anchor or None, seconds=r.seconds,
                    confidence=r.jol, pasteEvents=r.paste_events, blurSeconds=r.blur_seconds,
                    revisions=r.revisions, at=r.timestamp))
            m = self._measures(table.get(p), items)
            doc = dict(code=names.get(p), pseudonym=p, **head, sitting=self._sitting(recs),
                       measures=m)
            if err:
                doc["measuresError"] = err
            if entry is not None:
                doc["comparedWithEntryTest"] = self._compare(entry.get(p), m)
            doc.update(items=items, questionnaire=questionnaire, records=recs)
            docs[p] = doc
        return docs, dict(itemStats=self._item_stats(scored_by))

    def _score(self, answers: list[dict], banks: dict):
        """results.py's chain on the answers of one part: scored items and the
        pupil table (score, calibration, test-taking effort, integrity)."""
        try:
            responses = results.to_responses(answers, banks)
            scored = scoring.score(responses, banks)
            table = {x["pseudonym"]: x for x in results.pupil_table(responses, scored, banks)}
        except Exception as e:
            return {}, {}, f"{type(e).__name__}: {e}"
        by: dict[str, list] = {}
        for r, s in zip(responses, scored):
            by.setdefault(r.pseudonym, []).append((r, s))
        return by, table, None

    @staticmethod
    def _measures(row: dict | None, items: list[dict]) -> dict:
        m = {k: v for k, v in (row or {}).items() if k not in ("pseudonym", "session", "instrument")}
        if m.get("closed_items"):
            m["closed_share"] = round(m["closed_correct"] / m["closed_items"], 4)
        else:
            m["closed_share"] = None
        m["answered"] = len(items)
        m["dont_know"] = sum(1 for x in items if str(x["answer"]).strip() == "?")
        m["seconds_total"] = round(sum(x["seconds"] or 0 for x in items), 1)
        m["paste_events"] = sum(x["pasteEvents"] or 0 for x in items)
        m["blur_seconds"] = round(sum(x["blurSeconds"] or 0 for x in items), 1)
        m["revisions"] = sum(x["revisions"] or 0 for x in items)
        return m

    @staticmethod
    def _sitting(recs: list[dict]) -> dict:
        start = next((r for r in recs if r.get("ev") == "start"), None)
        finish = next((r for r in reversed(recs) if r.get("ev") == "finish"), None)
        consent = next((r for r in reversed(recs) if r.get("ev") == "consent"), None)
        t0 = start.get("t") if start else None
        t1 = finish.get("t") if finish else None
        return dict(startedAt=iso(t0), finishedAt=iso(t1), finished=finish is not None,
                    durationSeconds=round(t1 - t0, 1) if t0 and t1 else None,
                    itemsInOrder=len(start.get("order") or []) if start else None,
                    answered=len({r.get("item_id") for r in recs if r.get("ev") == "answer"}),
                    resumes=sum(1 for r in recs if r.get("ev") == "resume"),
                    consentVersion=consent.get("version") if consent else None)

    def _entry_rows(self, row, part: str) -> dict | None:
        """For the end test and the final test: the pupils' entry test (T1) of the
        same topic, class and run -- what the pupil knew before ("T3 vs T1")."""
        form = self.ctx.content.catalog.get(part)
        if form is None or not form.is_test or form.test not in ("T3", "T4"):
            return None
        topic = self.ctx.content.topics.get(row["topic"])
        t1 = topic.forms.get("T1") if topic else None
        if not t1:
            return None
        key = (row["class_id"], row["topic"], row["run_id"])
        if key not in self._entry:
            out: dict = {}
            for e in self.ctx.store.entry_parts(row["class_id"], row["topic"], row["run_id"], t1):
                srow = self.ctx.store.session(e["session_id"])
                path = (self.ctx.data_dir / "schools" / srow["school"]
                        / f"odpovede_{srow['id']}_{t1}.jsonl")
                answers = [r for r in read_jsonl(path) if r.get("ev") == "answer"
                           and r.get("session") == srow["id"] and r.get("bank") == t1]
                _, table, _ = self._score(answers, self.banks())
                for p, x in table.items():          # a later sitting wins
                    out[p] = dict(x, folder=e["folder"])
            self._entry[key] = out
        return self._entry[key]

    @staticmethod
    def _compare(entry: dict | None, m: dict) -> dict | None:
        if not entry:
            return None
        es = (round(entry["closed_correct"] / entry["closed_items"], 4)
              if entry.get("closed_items") else None)
        ts = m.get("closed_share")
        return dict(entryFolder=entry["folder"], entryClosedCorrect=entry.get("closed_correct"),
                    entryClosedItems=entry.get("closed_items"), entryShare=es, thisShare=ts,
                    difference=round(ts - es, 4) if es is not None and ts is not None else None)

    @staticmethod
    def _item_stats(scored_by: dict) -> list[dict]:
        acc: dict[str, dict] = {}
        for pairs in scored_by.values():
            for r, s in pairs:
                a = acc.setdefault(r.item_id, dict(item=r.item_id, answered=0, closed=0,
                                                   correct=0, seconds=[]))
                a["answered"] += 1
                if s.correct is not None:
                    a["closed"] += 1
                    a["correct"] += s.correct
                a["seconds"].append(r.seconds)
        out = []
        for a in acc.values():
            secs = sorted(a.pop("seconds"))
            a["correctShare"] = round(a["correct"] / a["closed"], 4) if a["closed"] else None
            a["medianSeconds"] = secs[len(secs) // 2] if secs else None
            out.append(a)
        return sorted(out, key=lambda x: x["item"])

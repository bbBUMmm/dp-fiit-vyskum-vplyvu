"""sessions.py -- class sessions: one class, one topic, one sitting of the class.

A CLASS SESSION is what the teacher creates with "Vytvoriť hodinu" (vision):
one class, one topic, a six-digit code for the board, and the parts the
teacher starts one after another -- the entry test, the lesson, the end test,
a questionnaire, later the delayed test. It replaces the kit's "one window
per lesson and one window per test", which is why the kit needed 30 ports.

The session owns everything that must be the same across its parts:
  * who the pupils are (they log in once, with the session code and their
    personal code -- answer 22, 23);
  * their consent: one decision for the session, applied to the lesson and to
    every test in it, in the order the kit's logs need;
  * the scrubber built from the class's name list.

Each session belongs to one RUN (runs.py), decided when the teacher starts it:
the test run of its school or class if one is switched on, otherwise the
school's production run. Its parts get their folders in RUNS when they first
start; closing the session writes its files at once.

The REGISTRY holds the open sessions in memory, rebuilt at start-up from the
database and the logs: a restart in the middle of a lesson loses nothing, and
each pupil's page logs in again with the codes it holds.
"""
from __future__ import annotations

import secrets
import threading
import time
from pathlib import Path

import consent as cs
import datacheck
import events as ev
import linkage
import privacy
import providers
from events import pseudonymise

from . import seb
from .content import ContentError
from .lesson import LessonRoom
from .lockdown import GuardBook
from .testroom import TestRoom
from .web import HttpError, log

ONLINE_WINDOW = 15.0
LOCKDOWN_MODES = ("browser", "seb", "none")   # "none": no protection at all
T4_AFTER_DAYS = 21
PUPIL_TOKEN_HOURS = 12


def formatted(code: str) -> str:
    """The printed form of a code ("GY-K7M4P-Q") from any typed form."""
    c = linkage.normalise(code or "")
    return f"{c[:2]}-{c[2:7]}-{c[7:]}" if len(c) == 8 else c


class Pupil:
    def __init__(self, pseudonym: str):
        self.pseudonym = pseudonym
        self.devices: set[str] = set()
        self.last_seen = 0.0


class ClassSession:
    def __init__(self, ctx, row):
        self.ctx = ctx
        self.id: str = row["id"]
        self.school_id: str = row["school"]
        self.class_id: str = row["class_id"]
        self.topic_id: str = row["topic"]
        self.subject: str = row["subject"]
        self.condition: str | None = row["condition"]
        self.period: int = row["period"] or 0
        self.join_code: str = row["join_code"]
        self.created_at: float = row["created_at"]
        self.created_by: str = row["created_by"] or ""
        self.closed_at: float | None = row["closed_at"]
        self.part: str | None = row["part"]
        self.part_started_at: float | None = row["part_started_at"]
        self.content_version: str = row["content_version"] or ctx.content.version
        self.app_version: str = row["app_version"] or ctx.version
        self.run_id: int | None = row["run_id"] if "run_id" in row.keys() else None
        if self.run_id is None:                 # a session from before RUNS
            self.run_id = ctx.runs.prod_for(row["school"])["id"]
            ctx.store.set_session_run(self.id, self.run_id)
        self.run = ctx.store.run(self.run_id)
        mode = row["lockdown"] if "lockdown" in row.keys() else None
        self.lockdown: str = mode if mode in LOCKDOWN_MODES else "browser"
        self.guard = GuardBook(on_event=self._guard_event, off=self.lockdown == "none")
        self._seb_keys: dict[str, str] = {}
        self.school = ctx.cfg.schools[self.school_id]
        self.klass = ctx.cfg.classes[self.class_id]
        self.topic = ctx.content.topics[self.topic_id]
        self.lock = threading.RLock()
        self.consent: dict[str, str] = {}
        self.consent_version = cs.view("session", cs.PENDING,
                                       ctx.cfg.log_answer_text)["version"]
        self.paper: set[str] | None = None
        self.refresh_paper()
        self.pupils: dict[str, Pupil] = {}
        self.scrubber = privacy.LessonScrubber(privacy.read_roster(self.klass.roster))
        self.dir = ctx.data_dir / "schools" / self.school_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.context = dict(school=self.school_id, classId=self.class_id,
                            topicId=self.topic_id, appVersion=self.app_version,
                            contentVersion=self.content_version)
        self.lesson: LessonRoom | None = None
        if self.topic.has_lesson and self.condition:
            packs = {k: v for k, v in ctx.content.packs.items() if k in self.topic.packs}
            room = LessonRoom(self, self.topic.lesson(), self.dir / f"events_{self.id}.jsonl",
                              self.context, ctx.provider_for(self.school, self.condition), self.scrubber,
                              packs, ctx.store.activities_of(self.school_id),
                              ctx.cfg.log_answer_text, ctx.budget, self.period)
            room.max_tokens = ctx.cfg.assistant.max_tokens
            self.lesson = room
        self.tests: dict[str, TestRoom] = {}

    # --- identity -----------------------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self.closed_at is None

    # --- the screen lock (lockdown.py, seb.py) ----------------------------------------
    def _guard_event(self, p: str, action: str, reason: str, detail: str) -> None:
        if self.lesson:
            self.lesson.log.emit(ev.LOCKDOWN, p, action=action, reason=reason,
                                 detail=detail, part=self.part)

    def seb_quit_password(self) -> str:
        return seb.quit_password(self.school.salt, self.id)

    def seb_settings(self, origin: str) -> dict:
        return seb.settings_for(origin, self.join_code, self.seb_quit_password())

    def seb_key(self, origin: str) -> str:
        key = self._seb_keys.get(origin)
        if key is None:
            key = self._seb_keys[origin] = seb.config_key(self.seb_settings(origin))
        return key

    def seb_ok(self, req) -> bool:
        """The request comes from Safe Exam Browser running this session's file."""
        try:
            key = self.seb_key(req.origin)
        except ValueError:
            return False
        return seb.proves(key, req.origin, req.url, req.header("X-SafeExamBrowser-ConfigKeyHash"),
                          req.header("X-Seb-Url"), req.header("X-Seb-Ck"))

    def seb_link(self, req) -> str:
        return seb.seb_link(req.origin, self.join_code)

    def pseudonym(self, code: str) -> str:
        return pseudonymise(self.school.salt, code)

    def refresh_paper(self) -> None:
        codes = self.ctx.store.paper_list(self.class_id)
        with self.lock:
            self.paper = None if codes is None else {self.pseudonym(c) for c in codes}
            if self.paper is not None:     # a consent the school has since withdrawn
                for p in list(self.consent):
                    if p not in self.paper:
                        self.consent[p] = cs.NONE

    def check_code(self, raw: str) -> str:
        """The canonical code, or a message the pupil can act on."""
        try:
            code = linkage.verify(raw or "", self.school_id)
        except linkage.CodeError as e:
            raise HttpError(400, str(e), field="code")
        code = formatted(code)
        row = self.ctx.store.code(code)
        if row is None or not row["active"] or row["class_id"] != self.class_id:
            raise HttpError(400, "Tento kód nepatrí do tejto hodiny. Skontroluj kód hodiny "
                                 "na tabuli aj kód na svojej kartičke.", field="code")
        return code

    # --- consent ---------------------------------------------------------------------
    def consent_of(self, p: str) -> str:
        with self.lock:
            st = self.consent.get(p)
            if st is None:
                st = (cs.NONE if self.paper is not None and p not in self.paper
                      else cs.PENDING)
                self.consent[p] = st
            return st

    def recording(self, p: str) -> bool:
        """The logs' gate: only a pupil who said yes is ever written."""
        return self.consent.get(p) == cs.YES

    def consent_view(self, p: str) -> dict:
        return cs.view("session", self.consent_of(p), self.ctx.cfg.log_answer_text)

    def set_consent(self, p: str, choice) -> dict:
        """yes -> the consent record in the lesson and in every open test of this
        pupil, then everything they do; no after a yes -> the markers, and every
        other record of this pupil in this session is deleted at once."""
        with self.lock:
            new, action = cs.transition(self.consent_of(p), choice)
            self.consent[p] = new
        paper = self.paper is not None
        purged = None
        if action == cs.START:
            self.ctx.store.consent_yes(self.id, p, self.consent_version)
            if self.lesson:
                self.lesson.on_consent_start(p, self.consent_version, paper)
            for room in list(self.tests.values()):
                room.on_consent_start(p, self.consent_version, paper)
        elif action == cs.WITHDRAW:
            self.ctx.store.consent_forget(self.id, p)
            self.ctx.store.sitting_forget(self.id, p)
            purged = True
            if self.lesson and self.lesson.on_consent_withdraw(p, self.consent_version) is False:
                purged = False
            for room in list(self.tests.values()):
                if room.on_consent_withdraw(p, self.consent_version) is False:
                    purged = False
        out = self.consent_view(p)
        if purged is not None:
            out["purged"] = purged
        return out

    # --- pupils ----------------------------------------------------------------------
    def login(self, code: str, device: str, user_agent: str) -> tuple[str, bool]:
        p = self.pseudonym(code)
        with self.lock:
            pu = self.pupils.get(p)
            if pu is None:
                pu = self.pupils[p] = Pupil(p)
            if device:
                pu.devices.add(device)
            pu.last_seen = time.time()
        self.consent_of(p)
        self.guard.login(p)               # a second login in this session locks
        resumed = self.lesson.on_login(p, device, user_agent) if self.lesson else False
        return p, resumed

    def seen(self, p: str) -> None:
        pu = self.pupils.get(p)
        if pu:
            pu.last_seen = time.time()

    def announce(self, replayed: int) -> None:
        if self.lesson:
            self.lesson.announce(replayed, self.consent_version, self.paper is not None)

    def last_activity(self) -> float:
        with self.lock:
            seen = [x.last_seen for x in self.pupils.values()]
        return max([self.created_at, self.part_started_at or 0.0] + seen)

    def logout(self, p: str) -> None:
        self.guard.logout(p)
        if self.lesson:
            self.lesson.on_logout(p)

    def pupil_state(self, p: str) -> dict:
        self.seen(p)
        part = self.part if self.is_open else None
        kind = "wait" if not part else ("lesson" if part == "lesson" else "test")
        return dict(sessionId=self.id, part=part, kind=kind, closed=not self.is_open,
                    subject=self.subject, topic=self.topic.title, topicId=self.topic_id,
                    className=self.klass.label,
                    assistant=bool(self.lesson and self.condition in ("G", "A")
                                   and part == "lesson"),
                    consent=self.consent_of(p), lockdown=self.lockdown,
                    guard=self.guard.view(p))

    # --- parts -----------------------------------------------------------------------
    def allowed_parts(self, admin: bool) -> list[dict]:
        return self.ctx.content.parts_for(self.topic, admin=admin)

    def test_room(self, part: str) -> TestRoom:
        with self.lock:
            room = self.tests.get(part)
            if room is None:
                try:
                    bank, info = self.ctx.content.compose(part, self.condition)
                except ContentError as e:
                    raise HttpError(400, str(e))
                room = TestRoom(self, part, bank, info,
                                self.dir / f"odpovede_{self.id}_{bank.bank_id}.jsonl",
                                self.scrubber, self.context, self.ctx.store, self.school_id)
                self.tests[part] = room
            return room

    def t4_warning(self, part: str) -> str | None:
        """The delayed test is planned 21 days after the end test (answer 28: a
        warning, not a refusal)."""
        if part != self.topic.forms.get("T4"):
            return None
        t3 = self.ctx.store.first_part_time(self.class_id, self.topic.forms["T3"], self.run_id)
        if t3 is None:
            return ("Táto trieda ešte nemala test na konci hodiny (T3) z tejto témy. "
                    "Záverečný test sa píše asi tri týždne po ňom.")
        due = t3 + T4_AFTER_DAYS * 86400
        if time.time() < due:
            return ("Záverečný test je naplánovaný 21 dní po teste na konci hodiny, teda od "
                    + time.strftime("%d. %m. %Y", time.localtime(due)) + ".")
        return None

    def set_part(self, part: str | None, actor: str, admin: bool) -> None:
        if not self.is_open:
            raise HttpError(409, "Hodina je už ukončená.")
        if part is not None:
            ids = {p["id"] for p in self.allowed_parts(admin)}
            if part not in ids:
                raise HttpError(400, "Túto časť nemožno v tejto hodine spustiť.")
            if part != "lesson":
                self.test_room(part)           # composed and validated before anyone sees it
        with self.lock:
            previous = self.part
            self.ctx.store.set_part(self.id, part, actor)
            self.part = part
            self.part_started_at = time.time()
        if part == "lesson" and previous != "lesson" and self.lesson:
            self.lesson.part_started()
        elif previous == "lesson" and part != "lesson" and self.lesson:
            # the pupils leave the lesson page: the solution shown there goes with it
            self.lesson.hide_solution(reason="part")
        runs = self.ctx.runs
        if part is not None:
            runs.part_dir(self.id, part, at=self.part_started_at)
            runs.touch_all(self.id, part)        # also what was recorded before it started
        if previous is not None and previous != part:
            runs.touch_all(self.id, previous)    # its times in the files

    def close(self, actor: str) -> dict:
        with self.lock:
            if not self.is_open:
                return self.ctx.store.check_of(self.id) or {}
            self.ctx.store.close_session(self.id)
            self.closed_at = time.time()
            self.part = None
        self.guard.release()
        out = self.run_check()
        # the lesson's files in RUNS, final and with the data check, before the reply
        self.ctx.runs.touch_session(self.id)
        self.ctx.runs.flush(self.id)
        return out

    # --- the same-day data check (answer 37) -------------------------------------------
    def files(self) -> list[Path]:
        out = []
        lf = self.dir / f"events_{self.id}.jsonl"
        if lf.exists():
            out.append(lf)
        out += sorted(self.dir.glob(f"odpovede_{self.id}_*.jsonl"))
        return out

    def run_check(self) -> dict:
        rep = datacheck.Report()
        for f in self.files():
            if f.name.startswith("events_"):
                datacheck.check_lesson(f, rep)
            else:
                datacheck.check_test(f, rep)
        report = dict(errors=rep.errors, warnings=rep.warnings, notes=rep.notes,
                      files=[f.name for f in self.files()])
        self.ctx.store.save_check(self.id, rep.ok, report)
        return dict(ok=rep.ok, report=report)

    # --- crash recovery ----------------------------------------------------------------
    def replay(self) -> int:
        yes = set(self.ctx.store.consents_of(self.id))
        withdrawn: set[str] = set()
        n = 0
        if self.lesson:
            k, y, w = self.lesson.replay()
            n += k
            yes |= y
            withdrawn |= w
        for f in sorted(self.dir.glob(f"odpovede_{self.id}_*.jsonl")):
            part = self._part_of_file(f)
            if part is None:
                log("warn", "test log without a known part", file=f.name)
                continue
            try:
                room = self.test_room(part)
            except HttpError:
                continue
            k, y, w = room.replay()
            n += k
            yes |= y
            withdrawn |= w
        if self.part and self.part != "lesson":
            self.test_room(self.part)
        with self.lock:
            for p in yes - withdrawn:
                self.consent[p] = cs.YES
            for p in withdrawn:
                self.consent[p] = cs.NO
            if self.paper is not None:
                for p in list(self.consent):
                    if p not in self.paper:
                        self.consent[p] = cs.NONE
        return n

    def _part_of_file(self, f: Path) -> str | None:
        bank_id = f.stem[len(f"odpovede_{self.id}_"):]
        if bank_id in self.ctx.content.catalog:
            return bank_id
        if bank_id in self.ctx.content.banks:
            return f"BANK:{bank_id}"
        return None

    # --- what the teacher sees -------------------------------------------------------------
    def summary(self) -> dict:
        return dict(id=self.id, school=self.school_id, classId=self.class_id,
                    className=self.klass.label, topicId=self.topic_id,
                    topic=self.topic.title, subject=self.subject, condition=self.condition,
                    period=self.period, joinCode=self.join_code, createdAt=self.created_at,
                    createdBy=self.created_by, closedAt=self.closed_at, part=self.part,
                    partStartedAt=self.part_started_at, hasLesson=self.lesson is not None,
                    contentVersion=self.content_version, appVersion=self.app_version,
                    lockdown=self.lockdown,
                    run=dict(id=self.run["id"], kind=self.run["kind"],
                             folder=self.run["folder"]))

    def overview(self, admin: bool) -> dict:
        now = time.time()
        with self.lock:
            pupils = list(self.pupils.values())
        return dict(
            session=self.summary(),
            parts=self.allowed_parts(admin),
            pupils=dict(joined=len(pupils),
                        online=sum(1 for x in pupils if now - x.last_seen < ONLINE_WINDOW),
                        multiDevice=sum(1 for x in pupils if len(x.devices) > 1)),
            lesson=self.lesson.overview() if self.lesson else None,
            tests=[r.progress() for r in self.tests.values()],
            guard=dict(self.guard.overview(), mode=self.lockdown,
                       sebQuitPassword=self.seb_quit_password() if self.lockdown == "seb" else None),
            check=self.ctx.store.check_of(self.id))

    def purge_pupil(self, p: str) -> dict:
        """Admin deletion after a withdrawal request: everything of this pupil
        in this session, markers kept."""
        out = {}
        with self.lock:
            self.consent[p] = cs.NO
            self.pupils.pop(p, None)
        self.guard.forget(p)
        if self.lesson:
            out["lesson"] = self.lesson.purge(p)
        for part, room in self.tests.items():
            out[part] = room.purge(p)
        return out


class Registry:
    """The open class sessions, and the pupils' tokens (memory only)."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.lock = threading.RLock()
        self.open: dict[str, ClassSession] = {}
        self.tokens: dict[str, dict] = {}

    def load(self) -> int:
        n = 0
        for row in self.ctx.store.open_sessions():
            try:
                s = ClassSession(self.ctx, row)
                k = s.replay()
                s.announce(k)
                n += k
            except (KeyError, ContentError) as e:
                # a class or topic removed from the configuration: the session
                # cannot run; its data stay on disk and in the export
                log("error", "open session cannot be loaded", session=row["id"], error=str(e))
                continue
            self.open[s.id] = s
        return n

    # --- creation ---------------------------------------------------------------------------
    def _join_code(self) -> str:
        used = self.ctx.store.open_join_codes()
        for _ in range(1000):
            c = f"{secrets.randbelow(10 ** 6):06d}"
            if c not in used and c[0] != "0":
                return c
        raise HttpError(503, "Nepodarilo sa vytvoriť kód hodiny. Skúste znova.")

    def create(self, class_id: str, topic_id: str, condition: str | None,
               actor: str, lockdown: str = "browser") -> ClassSession:
        cfg, content = self.ctx.cfg, self.ctx.content
        klass = cfg.classes[class_id]
        topic = content.topics[topic_id]
        if not topic.has_lesson:
            condition = None
        if lockdown not in LOCKDOWN_MODES:
            raise HttpError(400, "Neznámy spôsob zabezpečenia hodiny.")
        with self.lock:
            # checked here, under the lock: two clicks at once must not open two
            if any(x.class_id == class_id for x in self.open.values()):
                raise HttpError(409, "Táto trieda už má otvorenú hodinu. Najprv ju ukončite.")
            sid = (time.strftime("%Y%m%d-%H%M%S") + f"-{class_id}-{topic_id}-"
                   + secrets.token_hex(2))
            # the run is decided now: a test run switched on later does not take it
            run = self.ctx.runs.for_new_session(klass)
            period = 0
            if condition:
                period = (self.ctx.store.topic_period(class_id, topic_id, run["id"])
                          or self.ctx.store.lesson_subjects_before(class_id, topic.subject,
                                                                   run["id"]) + 1)
            row = dict(id=sid, school=klass.school, class_id=class_id, topic=topic_id,
                       subject=topic.subject, condition=condition, period=period,
                       join_code=self._join_code(), created_at=time.time(),
                       created_by=actor, closed_at=None, part=None, part_started_at=None,
                       app_version=self.ctx.version, content_version=content.version,
                       run_id=run["id"], lockdown=lockdown)
            self.ctx.store.insert_session(row)
            s = ClassSession(self.ctx, row)
            self.open[sid] = s
        s.announce(0)
        return s

    def get(self, sid: str) -> ClassSession:
        s = self.open.get(sid)
        if s is None:
            raise HttpError(404, "Hodina neexistuje alebo už je ukončená.")
        return s

    def by_join_code(self, join_code: str) -> ClassSession | None:
        jc = "".join(ch for ch in (join_code or "") if ch.isdigit())
        with self.lock:
            for s in self.open.values():
                if s.join_code == jc:
                    return s
        return None

    def close(self, sid: str, actor: str) -> dict:
        s = self.get(sid)
        out = s.close(actor)
        with self.lock:
            # the pupils' tokens stay until they expire: their pages then hear
            # "the lesson ended" (409, closed) instead of "log in again"
            self.open.pop(sid, None)
        return out

    def janitor(self, now: float | None = None) -> list[str]:
        """Close class sessions nobody has used for `auto_close_hours` (a lesson
        the teacher forgot to close would block its class). The data check runs
        as on a normal close; the audit log says who closed it: the system."""
        hours = self.ctx.cfg.auto_close_hours
        if not hours or hours <= 0:
            return []
        now = now or time.time()
        stale = [s for s in list(self.open.values()) if now - s.last_activity() > hours * 3600]
        closed = []
        for s in stale:
            try:
                out = self.close(s.id, "system")
            except HttpError:
                continue
            self.ctx.store.audit("system", None, "session_auto_closed", s.id,
                                 {"idleHours": round((now - s.last_activity()) / 3600, 1),
                                  "checkOk": out.get("ok")}, "")
            log("info", "session auto-closed", session=s.id)
            closed.append(s.id)
        return closed

    # --- pupils' tokens ------------------------------------------------------------------------
    def issue_pupil_token(self, s: ClassSession, p: str, device: str) -> str:
        tok = secrets.token_urlsafe(32)
        with self.lock:
            self.tokens[tok] = dict(sid=s.id, p=p, device=device,
                                    exp=time.time() + PUPIL_TOKEN_HOURS * 3600)
            if len(self.tokens) > 20000:
                now = time.time()
                for t, sub in list(self.tokens.items()):
                    if sub["exp"] < now:
                        self.tokens.pop(t, None)
        return tok

    def pupil(self, token: str) -> tuple[ClassSession, str, str]:
        sub = self.tokens.get(token or "")
        if not sub or sub["exp"] < time.time():
            raise HttpError(401, "Prihlásenie vypršalo. Zadaj kódy znova.")
        s = self.open.get(sub["sid"])
        if s is None:
            raise HttpError(409, "Hodina sa skončila. Ďakujeme.", closed=True)
        return s, sub["p"], sub["device"]

    def drop_pupil_token(self, token: str) -> None:
        with self.lock:
            self.tokens.pop(token, None)

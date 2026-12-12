"""testroom.py -- one test (or questionnaire) inside one class session.

This is `assessment/runner.py` (Store, Sitting and the test handlers) moved
from "one process per test form" to "one object per class session and part".
The items, their order, the checks of every answer, the records and their
fields are the runner's, so `results.py`, `scoring.py`, `effort.py`,
`integrity.py` and `datacheck.py` read the files without change.

What is different, and why:
  * The pupil does not type a code here. They logged in to the class session
    once; the session knows who they are (answer 23).
  * Consent is the session's decision. When a pupil says yes, every sitting
    they have open records the consent, its held-back start and the answers
    so far -- exactly the runner's sequence; a withdrawal leaves the marker
    and deletes the sitting's records.
  * One code, one sitting, also ACROSS sessions: a pupil who finished F1-T1 in
    one class session cannot sit F1-T1 again in another (answer 29). For a
    pupil who agreed this is held in the database; for one who did not,
    nothing is stored, and the rule holds within the session.
  * One sitting, one computer: a second device with the same code is refused
    while the first is active; after two minutes of silence it may take over
    (a crashed laptop), as in the runner.

Nothing here talks to a model. The assistant is unreachable by construction:
this module imports neither providers.py nor pedagogy.py.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import consent
from events import writer_for

from .web import HttpError

TAKEOVER_AFTER_S = 120      # an abandoned sitting may be resumed on another machine


class Sitting:
    """One pupil, one instrument, one occasion. Held in memory; the log is truth."""

    def __init__(self, pseudonym: str, bank_id: str, order: list[str], device: str):
        self.pseudonym = pseudonym
        self.bank_id = bank_id
        self.order = order
        self.answers: dict[str, dict] = {}
        self.shown_at: dict[str, float] = {}
        self.started = time.time()
        self.last_seen = time.time()
        self.finished = False
        self.device = device
        self.start_rec: dict | None = None    # written when the pupil says yes
        self.lock = threading.RLock()

    def next_item(self) -> str | None:
        for i in self.order:
            if i not in self.answers:
                return i
        return None


def _public(it) -> dict:
    """What the browser may know about an item of the test section. Never the key."""
    if not getattr(it, "part_meta", None):
        return {}
    return dict(
        kind=it.kind, part=it.part_meta, skip=True,
        scale=it.scale or None,
        fields=[dict(label=f.get("label", ""), unit=f.get("unit", ""), kind=f.get("kind"))
                for f in it.fields] or None,
        stimulus=it.stimulus or None)


def _check_answer(it, raw: str) -> str | None:
    """A message for the pupil if the answer cannot be stored as given (test
    section only); None when it is fine. "?" is an explicit "I don't know"."""
    if raw.strip() == "?":
        return None
    fmt = it.format
    if fmt in ("mr", "choice", "multi"):
        try:
            picked = [int(x) for x in raw.split(",") if x.strip()]
        except ValueError:
            return "Neplatná voľba."
        if not picked or any(not 0 <= p < len(it.options) for p in picked):
            return "Neplatná voľba."
        if fmt == "choice" and len(picked) != 1:
            return "Vyber jednu možnosť."
    elif fmt in ("scale", "number"):
        try:
            v = int(raw.strip())
        except ValueError:
            return "Zadaj celé číslo."
        lo, hi, step = it.scale.get("min", 0), it.scale.get("max", 0), it.scale.get("step", 1)
        if not lo <= v <= hi or (v - lo) % step:
            return f"Zadaj číslo od {lo} do {hi}."
    elif fmt == "short":
        try:
            vals = json.loads(raw)
        except ValueError:
            return "Odpoveď sa nepodarilo prečítať."
        if (not isinstance(vals, list) or len(vals) != len(it.fields)
                or not all(isinstance(v, str) for v in vals)):
            return "Odpoveď sa nepodarilo prečítať."
        if not any(v.strip() for v in vals):
            return "Vyplň aspoň jedno políčko, alebo zvoľ „Neviem“."
    return None


class TestRoom:
    def __init__(self, session, part: str, bank, form_info: dict | None, path: Path,
                 scrubber, context: dict, store, school: str):
        self.session = session                       # sessions.ClassSession
        self.part = part
        self.bank = bank
        self.form_info = form_info
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.scrubber = scrubber
        self.context = dict(context)
        self.store = store
        self.school = school
        self.condition = session.condition
        self.items = {i.id: i for i in bank.items}
        self.order = [i.id for i in bank.items if i.applies_to(self.condition)]
        self.sittings: dict[str, Sitting] = {}
        self.lock = threading.RLock()            # the sittings map only; never held over I/O
        self._writer = writer_for(self.path)     # group commit, shared with nothing else
        # the form id the answers are filed under: the runner used bank_id
        self.bank_id = bank.bank_id

    # --- the record ---------------------------------------------------------------
    def _line(self, obj: dict) -> str:
        return json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), **obj,
                           **self.context}, ensure_ascii=False)

    def _append(self, *objs: dict) -> None:
        """Written and synced before return (the runner's guarantee); RUNS is
        told whose file to rewrite."""
        self._writer.append([self._line(o) for o in objs])
        self.session.ctx.runs.touch(self.session.id, self.part,
                                    [o.get("pseudonym") for o in objs])

    def _record(self, s: Sitting, obj: dict) -> None:
        """The consent gate: a sitting is written only after the pupil's yes."""
        if self.session.consent_of(s.pseudonym) == consent.YES:
            self._append(obj)

    def _purge_file(self, pseudonym: str) -> bool:
        """Delete one pupil's records of this sitting, except the withdrawal marker."""
        with self._writer.exclusive():
            if not self.path.exists():
                return True
            kept = []
            for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    kept.append(line)
                    continue
                if (r.get("pseudonym") == pseudonym and r.get("session") == self.session.id
                        and r.get("bank") == self.bank_id and r.get("ev") != "withdraw"):
                    continue
                kept.append(line)
            tmp = self.path.with_name(self.path.name + ".tmp")
            try:
                with tmp.open("w", encoding="utf-8") as f:
                    f.write("".join(x + "\n" for x in kept))
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self.path)
            except OSError:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                return False
        self.session.ctx.runs.touch(self.session.id, self.part, pseudonym)
        return True

    def replay(self) -> tuple[int, set, set]:
        """Rebuild the sittings of this session and form from the log."""
        if not self.path.exists():
            return 0, set(), set()
        n, yes, withdrawn = 0, set(), set()
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("session") != self.session.id or r.get("bank") != self.bank_id:
                continue
            p = r.get("pseudonym")
            if not p:
                continue
            s = self.sittings.get(p)
            if r.get("ev") == "consent":
                yes.add(p)
                withdrawn.discard(p)
            elif r.get("ev") == "withdraw":
                withdrawn.add(p)
                yes.discard(p)
            elif r.get("ev") in ("start", "resume") and s is None:
                order = [i for i in r.get("order", self.order) if i in self.items] or self.order
                s = Sitting(p, self.bank_id, order, device="")
                s.started = float(r.get("t", time.time()))
                s.last_seen = 0.0                      # resumable at once after a restart
                s.start_rec = {k: v for k, v in r.items() if k != "timestamp"}
                self.sittings[p] = s
            elif r.get("ev") == "answer" and s is not None:
                s.answers[r["item_id"]] = r
            elif r.get("ev") == "finish" and s is not None:
                s.finished = True
            n += 1
        return n, yes, withdrawn

    # --- consent, decided by the session -------------------------------------------
    def on_consent_start(self, p: str, version: str, paper_list: bool) -> None:
        s = self.sittings.get(p)
        if s is None:
            return
        with s.lock:
            base = dict(pseudonym=p, session=self.session.id, bank=self.bank_id,
                        version=version, t=time.time())
            recs = [dict(ev="consent", paper_list=paper_list, scope="session", **base),
                    s.start_rec or dict(ev="start", pseudonym=p, bank=self.bank_id,
                                        session=self.session.id, order=s.order, t=time.time())]
            recs += [s.answers[iid] for iid in s.order if iid in s.answers]
            if s.finished:
                recs.append(dict(ev="finish", pseudonym=p, session=self.session.id,
                                 bank=self.bank_id, answered=len(s.answers), t=time.time()))
            self._append(*recs)
            if s.finished:
                self.store.sitting_finished(self.session.run_id, self.school, p, self.part,
                                            self.session.id)
            else:
                self.store.sitting_started(self.session.run_id, self.school, p, self.part,
                                           self.session.id)

    def on_consent_withdraw(self, p: str, version: str) -> bool | None:
        s = self.sittings.get(p)
        if s is None:
            return None
        self._append(dict(ev="withdraw", pseudonym=p, session=self.session.id,
                          bank=self.bank_id, version=version, t=time.time()))
        return self._purge_file(p)

    def purge(self, p: str) -> bool:
        """Admin deletion after a withdrawal: the marker stays, the rest goes."""
        if self.path.exists():
            self._append(dict(ev="withdraw", pseudonym=p, session=self.session.id,
                              bank=self.bank_id, by="admin", t=time.time()))
        ok = self._purge_file(p)
        with self.lock:
            self.sittings.pop(p, None)
        return ok

    # --- the pupil's page --------------------------------------------------------------
    def info(self) -> dict:
        b = self.bank
        out = dict(title=b.title, items=len(self.order), session=self.session.id,
                   part=self.part, minutes=b.minutes,
                   jol=any(self.items[i].jol for i in self.order))
        if self.form_info:
            # the condition is not shown: the page looks the same in K, G and A
            out.update(section="testy", form=self.form_info)
        return out

    def start(self, p: str, device: str) -> dict:
        recording = self.session.consent_of(p) == consent.YES
        if recording and p not in self.sittings:
            row = self.store.sitting(self.session.run_id, self.school, p, self.part)
            if row and row["finished"] and row["session_id"] != self.session.id:
                raise HttpError(409, "Tento test už bol s týmto kódom dokončený "
                                     "na inej hodine.", done=True)
        with self.lock:                       # decide; the writing happens below
            prev = self.sittings.get(p)
            if prev and prev.finished:
                raise HttpError(409, "Tento test už máš dokončený. Počkaj na pokyn učiteľa.",
                                done=True)
            if prev:
                idle = time.time() - prev.last_seen
                if prev.device and device and prev.device != device \
                        and idle < TAKEOVER_AFTER_S:
                    # one code, one sitting: the layer that catches a pupil entering
                    # someone else's VALID code while that pupil is still working
                    raise HttpError(409, "Tento test je s tvojím kódom otvorený na inom "
                                         "počítači. Ak si to ty, pokračuj tam; ak nie, "
                                         "skontroluj svoju kartičku a zavolaj učiteľa.")
                prev.device = device or prev.device
                prev.last_seen = time.time()
                s, new = prev, False
            else:
                s = Sitting(p, self.bank_id, list(self.order), device)
                s.start_rec = dict(ev="start", pseudonym=p, bank=self.bank_id,
                                   instrument=self.bank.instrument, session=self.session.id,
                                   condition=self.condition, order=s.order, t=time.time())
                self.sittings[p] = s
                new = True
        with s.lock:
            if not new:
                self._record(s, dict(ev="resume", pseudonym=p, bank=self.bank_id,
                                     session=self.session.id, answered=len(s.answers),
                                     order=s.order, t=time.time()))
                return dict(total=len(s.order), answered=len(s.answers), resumed=True)
            if recording:
                self._append(dict(ev="consent", pseudonym=p, session=self.session.id,
                                  bank=self.bank_id, version=self.session.consent_version,
                                  paper_list=self.session.paper is not None, scope="session",
                                  t=time.time()), s.start_rec)
                self.store.sitting_started(self.session.run_id, self.school, p, self.part,
                                           self.session.id)
        return dict(total=len(s.order), answered=0, resumed=False)

    def _mine(self, p: str, device: str) -> Sitting:
        s = self.sittings.get(p)
        if s is None:
            raise HttpError(409, "Test ešte nezačal. Načítaj stránku znova.", restart=True)
        if s.device and device and s.device != device:
            if time.time() - s.last_seen < TAKEOVER_AFTER_S:
                raise HttpError(409, "Tento test máš otvorený na inom počítači.")
            s.device = device
        s.last_seen = time.time()
        return s

    def ping(self, p: str, device: str) -> dict:
        self._mine(p, device)
        return {"ok": True}

    def item(self, p: str, device: str) -> dict:
        s = self._mine(p, device)
        with s.lock:
            nid = s.next_item()
            if nid is None:
                if not s.finished:
                    s.finished = True
                    self._record(s, dict(ev="finish", pseudonym=p, session=self.session.id,
                                         bank=self.bank_id, answered=len(s.answers),
                                         t=time.time()))
                    if self.session.consent_of(p) == consent.YES:
                        self.store.sitting_finished(self.session.run_id, self.school, p,
                                                    self.part, self.session.id)
                return dict(done=True, answered=len(s.answers))
            it = self.items[nid]
            s.shown_at.setdefault(nid, time.time())
            return dict(done=False, index=len(s.answers) + 1, total=len(s.order),
                        item=dict(id=it.id, stem=it.stem, format=it.format,
                                  options=it.options, jol=it.jol, max_points=it.max_points,
                                  rubric_hint=("Odpovedz vlastnými slovami."
                                               if it.is_open else ""),
                                  **_public(it)))

    def answer(self, p: str, device: str, b: dict) -> dict:
        s = self._mine(p, device)
        iid = b.get("item_id")
        with s.lock:
            # only the item that is on the screen may be answered: anything else is
            # a stale tab or a forged request, and both would put a response time
            # of zero into the effort analysis
            if iid != s.next_item():
                raise HttpError(400, "táto položka nie je na rade")
            it = self.items[iid]
            raw = str(b.get("raw", ""))[:8000]
            if not raw.strip():
                raise HttpError(400, "prázdna odpoveď")
            skip = self.form_info is not None and raw.strip() == "?"
            if self.form_info is not None:
                msg = _check_answer(it, raw)
                if msg:
                    raise HttpError(400, msg)
            jol = b.get("jol")
            if jol is not None:
                try:
                    jol = int(jol)
                except (TypeError, ValueError):
                    raise HttpError(400, "istota musí byť číslo 0 až 100")
                if not 0 <= jol <= 100:
                    raise HttpError(400, "istota musí byť 0 až 100")
            if it.jol and jol is None and not skip:
                raise HttpError(400, "Nastav, nakoľko si si istý/á.")
            if not it.jol or skip:
                jol = None                             # never on a questionnaire
            shown = s.shown_at.get(iid, time.time())
            removed = {}
            if self.scrubber is not None and it.is_open and not skip:
                raw, removed = self.scrubber.clean(raw)
            try:
                paste_events = max(0, int(b.get("paste_events", 0)))
                blur = round(max(0.0, float(b.get("blur_seconds", 0.0))), 2)
                revisions = max(0, int(b.get("revisions", 0)))
            except (TypeError, ValueError):
                raise HttpError(400, "neplatné údaje odpovede")
            rec = dict(ev="answer", pseudonym=p, session=self.session.id,
                       bank=self.bank_id, instrument=self.bank.instrument,
                       condition=self.condition, item_id=iid, raw=raw,
                       **({"scrubbed": removed} if removed else {}),
                       seconds=round(max(0.0, time.time() - shown), 2), jol=jol,
                       paste_events=paste_events, blur_seconds=blur, revisions=revisions,
                       t=time.time())
            self._record(s, rec)      # written before the reply: a crash after it
            s.answers[iid] = rec      # still has the answer
        return dict(ok=True)

    # --- what the teacher sees ---------------------------------------------------------
    def progress(self) -> dict:
        now = time.time()
        with self.lock:
            ss = list(self.sittings.values())
        return dict(part=self.part, title=self.bank.title, items=len(self.order),
                    started=len(ss), finished=sum(1 for s in ss if s.finished),
                    active=sum(1 for s in ss if not s.finished
                               and now - s.last_seen < 60),
                    grid=[dict(id=s.pseudonym[:4],
                               answered=len(s.answers), total=len(s.order),
                               finished=s.finished,
                               online=now - s.last_seen < 60)
                          for s in sorted(ss, key=lambda x: x.pseudonym)])

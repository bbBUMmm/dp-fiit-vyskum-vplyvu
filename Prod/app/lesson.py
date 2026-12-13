"""lesson.py -- the lesson of one class session, in condition K, G or A.

This is `exercise-client/server.py` (Classroom + the lesson handlers) moved
from "one process per lesson" to "one object per class session". The
pedagogy, the event kinds and their fields are unchanged, and the
experimental claim is unchanged: the three conditions differ in exactly two
places, both in `ask`:

    K : the assistant refuses at the server; the attempt is logged
    G : messages = history + user text                    (no system prompt)
    A : messages = system prompt + knowledge state + history + user text,
        the reply passes the output guard, and the worked solution is behind
        the self-explanation gate

What is new, and only around the lesson, never inside it:
  * every record also tells RUNS which pupil's file to rewrite (LessonLog);
  * the assistant answers only while the class session's part is the lesson
    (answer 27: while a test runs it is off for the whole session);
  * the assistant's budget (budget.py);
  * every record carries the school, class, topic and versions (events.py
    `context`);
  * consent is decided once per class session (sessions.py) and this room's
    log asks the session whether a pupil may be written.
  * every prompt is written with its text, also one the assistant never gets
    (PROMPT_UNANSWERED: K, outside the lesson, empty, too long, unknown task,
    too soon, locked, or delivered late by the page after a network outage);
  * every answer is written with the text the pupil saw (`replyText`: the
    model's reply, the filter's crisis or refusal text, the limit or failure
    text, the gate's feedback), and the model's own text when the output
    filter or A's guard changed it (`modelText`); in A also the hint level and
    the mastery the reply was written for. RUNS: CHATS/<code>.txt per pupil.
"""
from __future__ import annotations

import csv
import io
import re
import threading
import time
from datetime import datetime, timezone

import activities as act
import events as ev
import metrics
import peqi_live
from events import EventLog
from pedagogy import (KnowledgeState, auto_check, build_messages, build_messages_generic,
                      check_self_explanation, guard_output, hint_level_for, next_task,
                      overlap, reply_features, side_tasks)

from .budget import LIMIT_TEXT
from .web import HttpError, log


class LessonLog(EventLog):
    """The kit's EventLog, which also tells RUNS (runs.py) whose file changed:
    on every record that is written and after every purge."""

    def __init__(self, *args, on_change=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.on_change = on_change

    def emit(self, kind: str, pseudonym: str, force: bool = False, **fields) -> dict:
        rec = super().emit(kind, pseudonym, force=force, **fields)
        if self.on_change and (force or self.allow is None or pseudonym == ev.CLASS
                               or self.allow(pseudonym)):
            self.on_change(pseudonym)
        return rec

    def purge(self, pseudonym: str, keep: tuple[str, ...] = ()) -> bool:
        ok = super().purge(pseudonym, keep)
        if self.on_change:
            self.on_change(pseudonym)
        return ok

MAX_PROMPT = 4000
UNAVAILABLE_TEXT = "Asistent je práve nedostupný. Skús pokračovať sám a povedz to učiteľovi."
ASK_MIN_INTERVAL = 1.0          # seconds between two prompts of one pupil
CONNECTED_WINDOW = 15.0         # seconds since the last request that count as online
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _int(v, lo: int, hi: int, default: int = 0) -> int:
    try:
        x = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _client_id(b: dict) -> str | None:
    """The page's own id of a prompt: a prompt the page delivers again after a
    network outage is then written once."""
    v = str(b.get("clientId") or "")
    return v if CLIENT_ID.fullmatch(v) else None


def _client_time(v) -> str | None:
    """When the pupil asked, by the clock of their device (milliseconds since
    1970); None when it is not a plausible time."""
    try:
        t = float(v) / 1000.0
    except (TypeError, ValueError):
        return None
    if not 1.5e9 < t < time.time() + 86400:
        return None
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


class PupilState:
    """One pupil's state in this lesson. The log is the record; on a restart
    the state is rebuilt from it (`LessonRoom.replay`)."""

    def __init__(self, pseudonym: str, skills: list[str]):
        self.pseudonym = pseudonym
        self.state = KnowledgeState(skills)
        self.completed: set[str] = set()
        self.skipped: set[str] = set()
        self.explained: set[str] = set()
        self.turns: list[dict] = []
        self.replies: list[str] = []      # this episode's replies, memory only
        self.current: str | None = None
        self.shown_at = 0.0
        self.first_idea_logged = False
        self.first_key_logged = False
        self.devices: set[str] = set()
        self.last_seen = 0.0
        self.asking = False
        self.last_ask = 0.0
        self.asked = 0                    # prompts sent in this session (budget)
        self.client_ids: set[str] = set()     # the page's ids of the prompts written
        self.login_info: dict | None = None   # held back until consent is yes
        self.lock = threading.RLock()


class LessonRoom:
    def __init__(self, session, lesson, log_path, context: dict, provider,
                 scrubber, packs: dict, school_activities: list[dict],
                 log_answer_text: bool, budget, period: int):
        self.session = session                      # sessions.ClassSession
        self.lock = threading.RLock()
        self.condition = session.condition
        self.lesson = lesson
        self.tasks = lesson.tasks
        self.by_id = {t.id: t for t in self.tasks}
        self.side = side_tasks(self.tasks)
        for t in self.tasks:          # K and G walk only the main sequence
            t.scaffold_for_only = t.id in self.side
        self.main = [t.id for t in self.tasks if t.id not in self.side]
        runs = session.ctx.runs
        self.log = LessonLog(log_path, salt="unused-here", session=session.id,
                             condition=self.condition, period=period, context=context,
                             on_change=lambda p: runs.touch(session.id, "lesson", p))
        self.log.allow = session.recording
        self.provider = provider
        if hasattr(self.provider, "subject"):   # the offline stub; assistant.Layered
            self.provider.subject = lesson.subject
        # the child-safety filters of G and A (assistant.Setup); None in old tests
        self.safety = getattr(session.ctx, "assistant_setup", None)
        self.provider_name = getattr(provider, "name", "?")
        # the counter's model: the configured one; a rehearsal (stub, echo) by its name
        self.usage_model = (getattr(provider, "model", None) or self.provider_name
                            if self.provider_name not in ("stub", "echo") else self.provider_name)
        self.pupils: dict[str, PupilState] = {}
        self.log_answer_text = log_answer_text
        self.scrubber = scrubber
        self.budget = budget
        self.max_tokens = 300
        self.started = time.time()
        self.phase = "uvod"
        self.live = act.Live(packs)
        for a in school_activities:                     # the school's own library
            try:
                self.live.add(dict(a, pack="skola"), adhoc=False)
            except act.ActivityError:
                continue
        self.latencies: list[int] = []

    # --- pupils ---------------------------------------------------------------
    def state_for(self, p: str) -> PupilState:
        with self.lock:
            s = self.pupils.get(p)
            if s is None:
                s = PupilState(p, self.lesson.skills)
                self.pupils[p] = s
            return s

    def touch(self, p: str) -> PupilState:
        s = self.state_for(p)
        s.last_seen = time.time()
        return s

    def on_login(self, p: str, device: str, user_agent: str) -> bool:
        s = self.state_for(p)
        ua = (user_agent or "").lower()
        with s.lock:
            resumed = bool(s.completed or s.current)
            if device:
                s.devices.add(device)
            s.last_seen = time.time()
            # written now only if the pupil already said yes; otherwise held
            # until they do (`on_consent_start`) -- the login is data about them too
            s.login_info = dict(
                device=device,
                mobile=any(k in ua for k in ("mobile", "android", "iphone", "ipad")),
                resumed=resumed, devices=len(s.devices))
            self.log.emit(ev.LOGIN, p, **s.login_info)
        return resumed

    def on_consent_start(self, p: str, version: str, paper_list: bool) -> None:
        self.log.emit(ev.CONSENT, p, version=version, scope="session", paperList=paper_list)
        s = self.state_for(p)
        if s.login_info:
            self.log.emit(ev.LOGIN, p, **s.login_info)

    def on_consent_withdraw(self, p: str, version: str) -> bool:
        self.log.emit(ev.CONSENT_WITHDRAWN, p, force=True, version=version)
        return self.log.purge(p, keep=(ev.CONSENT_WITHDRAWN,))

    def on_logout(self, p: str) -> None:
        self.log.emit(ev.LOGOUT, p)

    # --- crash recovery ----------------------------------------------------------
    def replay(self) -> tuple[int, set, set]:
        """Rebuild every pupil's state from the log. Returns the number of events
        and the pupils the log says agreed and withdrew."""
        n, yes, withdrawn = 0, set(), set()
        for e in self.log.read():
            if e.get("session") != self.log.session:
                continue
            if e.get("condition") != self.condition:
                raise RuntimeError(f"{self.log.path}: relácia {self.log.session} má záznamy "
                                   f"v podmienke {e.get('condition')}, nie {self.condition}")
            n += 1
            kind, p = e.get("kind"), e.get("pseudonym")
            if p == ev.CLASS:
                if kind == ev.PHASE and e.get("phase") in act.PHASES:
                    self.phase = e["phase"]
                elif kind == ev.ACTIVITY_DEFINED and isinstance(e.get("definition"), dict):
                    try:
                        self.live.add(e["definition"], adhoc=False)
                    except act.ActivityError:
                        pass
                continue
            if not p:
                continue
            if kind == ev.CONSENT:
                yes.add(p)
                withdrawn.discard(p)
            elif kind == ev.CONSENT_WITHDRAWN:
                withdrawn.add(p)
                yes.discard(p)
            s = self.state_for(p)
            tid = e.get("taskId")
            if kind == ev.ATTEMPT and self.condition == "A" and e.get("skill"):
                s.state.update(e["skill"], bool(e.get("correct")))
            elif kind == ev.TASK_COMPLETED and tid:
                s.completed.add(tid)
            elif kind == ev.TASK_SKIPPED and tid:
                s.completed.add(tid)
                s.skipped.add(tid)
            elif kind == ev.ADAPTIVE_DECISION and e.get("action") == "skip_mastered" \
                    and e.get("task_id"):
                s.completed.add(e["task_id"])
            elif kind == ev.SOLUTION_UNLOCKED and tid:
                s.explained.add(tid)
            elif kind == ev.LOGIN and e.get("device"):
                s.devices.add(e["device"])
            elif kind == ev.PROMPT_SENT:
                s.asked += 1
            if kind in (ev.PROMPT_SENT, ev.PROMPT_UNANSWERED) and e.get("clientId"):
                s.client_ids.add(e["clientId"])
        return n, yes, withdrawn

    def announce(self, replayed: int, consent_version: str, paper_list: bool) -> None:
        """The kit's `server_start` record, once per start of this lesson's room:
        which model and lesson, how much was replayed. The fidelity record of the
        lesson needs it, and the data check knows the kind."""
        self.log.emit(ev.SERVER_START, ev.CLASS, provider=self.provider_name,
                      model=getattr(self.provider, "model", None),
                      lessonId=self.lesson.lesson_id, subject=self.lesson.subject,
                      replayedEvents=replayed, activities=len(self.live.library),
                      logAnswerText=bool(self.log_answer_text),
                      consentVersion=consent_version, consentList=paper_list,
                      lockdown=getattr(self.session, "lockdown", None))

    # --- what the pupil's page needs ----------------------------------------------
    def config(self) -> dict:
        return {
            "condition": self.condition,
            "session": self.log.session,
            "topic": self.lesson.topic,
            "subject": self.lesson.subject,
            "lessonId": self.lesson.lesson_id,
            "assistantEnabled": self.condition in ("G", "A"),
            "adaptive": self.condition == "A",
            "nTasks": len(self.main),
        }

    def next(self, p: str) -> dict:
        """Hand out the next exercise. In condition A the choice is adaptive."""
        s = self.touch(p)
        log = self.log
        with s.lock:
            kind = None
            if self.condition == "A":
                d = next_task(self.tasks, s.state, s.completed)
                log.emit(ev.ADAPTIVE_DECISION, p, **d.as_dict(), mastery_all=s.state.summary())
                while d.action == "skip_mastered" and d.task_id:
                    s.completed.add(d.task_id)
                    d = next_task(self.tasks, s.state, s.completed)
                    log.emit(ev.ADAPTIVE_DECISION, p, **d.as_dict(),
                             mastery_all=s.state.summary())
                task_id, hint_level = d.task_id, d.hint_level
                kind = {"insert_scaffold": "scaffold", "harder": "harder"}.get(d.action)
            else:
                # K and G walk the fixed sequence: the exercises are identical, the
                # ORDER is part of the manipulation and must not adapt here
                remaining = [t for t in self.tasks
                             if t.id not in s.completed and not t.scaffold_for_only]
                task_id = remaining[0].id if remaining else None
                hint_level = 1

            done_main = sum(1 for t in self.main if t in s.completed)
            if task_id is None:
                s.current = None
                return {"done": True, "total": len(self.main), "completed": done_main,
                        "skipped": len(s.skipped & set(self.main))}
            t = self.by_id[task_id]
            s.current, s.shown_at = t.id, time.time()
            s.turns, s.replies = [], []                  # new task, new thread
            s.first_idea_logged = s.first_key_logged = False
            index = (self.main.index(t.id) + 1) if t.id in self.main \
                else min(done_main + 1, len(self.main))
            log.emit(ev.TASK_SHOWN, p, taskId=t.id, skill=t.skill,
                     hintLevel=hint_level, index=index, total=len(self.main))
            return {"done": False, "taskId": t.id, "prompt": t.prompt, "skill": t.skill,
                    "skillLabel": self.lesson.skill_labels.get(t.skill, ""),
                    "hintLevel": hint_level, "kind": kind,
                    "explained": t.id in s.explained,
                    "index": index, "total": len(self.main), "completed": done_main}

    def _task(self, b: dict):
        t = self.by_id.get(str(b.get("taskId") or ""))
        if t is None:
            raise HttpError(400, "neznáma úloha")
        return t

    def _first_idea(self, s: PupilState, t, trigger: str, draft: str) -> None:
        """The pupil's own draft at their first move on a task -- the operational
        form of "prvé nápady pri odpovedi". Logged once per episode."""
        if s.first_idea_logged or s.current != t.id:
            return
        s.first_idea_logged = True
        draft = draft or ""
        extra = {}
        if self.log_answer_text:
            extra["draftText"], removed = self.scrubber.clean(draft[:4000])
            if removed:
                extra["scrubbed"] = removed
        self.log.emit(ev.FIRST_IDEA, s.pseudonym, taskId=t.id, trigger=trigger,
                      draftChars=len(draft.strip()), draftWords=len(draft.split()),
                      msSinceShown=int((time.time() - s.shown_at) * 1000)
                      if s.shown_at else None, **extra)

    def event(self, p: str, b: dict) -> dict:
        """Client-side signals the network cannot see. Only CLIENT_KINDS are
        accepted, so a browser cannot put a fake prompt into the research log."""
        s = self.touch(p)
        kind = b.get("kind")
        if kind not in ev.CLIENT_KINDS:
            raise HttpError(400, "neznámy druh udalosti")
        tid = str(b.get("taskId") or "") or None
        with s.lock:
            if kind == ev.FIRST_KEYSTROKE:
                if s.first_key_logged or tid != s.current:
                    return {"ok": True, "dedup": True}
                s.first_key_logged = True
                self.log.emit(kind, p, taskId=tid)
            elif kind == ev.COPY:
                src = b.get("source") if b.get("source") in (
                    "assistant", "task", "answer", "activity", "other") else "other"
                self.log.emit(kind, p, taskId=tid, source=src,
                              chars=_int(b.get("chars"), 0, 100000))
            else:
                tgt = b.get("target") if b.get("target") in (
                    "answer", "prompt", "explanation", "activity", "other") else "other"
                self.log.emit(kind, p, taskId=tid, target=tgt,
                              chars=_int(b.get("chars"), 0, 100000),
                              fromAssistant=bool(b.get("fromAssistant")))
        return {"ok": True}

    def attempt(self, p: str, b: dict) -> dict:
        """A genuine attempt. Feeds BKT and the attempt-before-help ratio."""
        s = self.touch(p)
        t = self._task(b)
        answer = str(b.get("answer") or "")
        correct = bool(b.get("correct"))
        conf = b.get("confidence")
        conf = _int(conf, 0, 100) if conf is not None else None
        with s.lock:
            self._first_idea(s, t, "attempt", answer)
            mastery = round(s.state.update(t.skill, correct), 4) \
                if self.condition == "A" else None
            extra = {}
            if self.log_answer_text:
                extra["answerText"], removed = self.scrubber.clean(answer[:4000])
                if removed:
                    extra["scrubbed"] = removed
            self.log.emit(ev.ATTEMPT, p, taskId=t.id, skill=t.skill,
                          correct=correct, confidence=conf,
                          answerChars=len(answer), answerWords=len(answer.split()),
                          autoCorrect=auto_check(t, answer),
                          assistantOverlap=overlap(answer, s.replies),
                          pastedFromAssistant=bool(b.get("pastedFromAssistant")),
                          mastery=mastery, **extra)
            if correct:
                s.completed.add(t.id)
                self.log.emit(ev.TASK_COMPLETED, p, taskId=t.id, skill=t.skill, mastery=mastery)
        # autoCorrect is never returned: telling the pupil whether they were right
        # is feedback the protocol does not allow
        return {"ok": True, "correct": correct, "mastery": mastery}

    def skip(self, p: str, b: dict) -> dict:
        """An honest way out of a task."""
        s = self.touch(p)
        t = self._task(b)
        with s.lock:
            s.completed.add(t.id)
            s.skipped.add(t.id)
            self.log.emit(ev.TASK_SKIPPED, p, taskId=t.id, skill=t.skill,
                          msSinceShown=int((time.time() - s.shown_at) * 1000)
                          if s.current == t.id and s.shown_at else None)
        return {"ok": True}

    def ask(self, p: str, b: dict, lesson_running: bool) -> dict:
        """The assistant. This is where the three conditions actually differ.

        Every prompt that gets here is written with its text: PROMPT_SENT when the
        assistant gets it, PROMPT_UNANSWERED with the reason when it does not. What
        follows a PROMPT_SENT (reply, filter, limit, error, guard) carries its
        `promptId`."""
        s = self.touch(p)
        if b.get("undelivered"):
            return self.late(p, b)
        if self.condition == "K":
            # not merely hidden in the UI: the endpoint refuses, so a pupil who
            # finds it cannot use it, and the attempt is recorded
            self.log.emit(ev.GUARD_VIOLATION, p, reason="assistant_requested_in_control")
            self.unanswered(p, b, "no_assistant")
            raise HttpError(403, "Na tejto hodine asistent nie je.")
        if not lesson_running:
            # a test or a pause: the assistant must be unreachable (answer 27)
            self.log.emit(ev.GUARD_VIOLATION, p, reason="assistant_requested_outside_lesson")
            self.unanswered(p, b, "outside_lesson")
            raise HttpError(403, "Asistent je dostupný len počas hodiny, nie počas testu.")
        user_text = str(b.get("prompt") or "").strip()
        if not user_text:
            self.unanswered(p, b, "empty")
            raise HttpError(400, "prázdna správa")
        if len(user_text) > MAX_PROMPT:
            self.unanswered(p, b, "too_long")
            raise HttpError(400, "Správa je príliš dlhá. Skráť ju, prosím.")
        # a prompt without a known task must never fall through to the generic
        # message list: one stale taskId and a pupil in A would be in G
        t = self.by_id.get(str(b.get("taskId") or ""))
        if t is None:
            self.unanswered(p, b, "unknown_task")
            raise HttpError(400, "neznáma úloha")
        cid = _client_id(b)

        with s.lock:
            now = time.time()
            if s.asking or now - s.last_ask < ASK_MIN_INTERVAL:
                self.unanswered(p, b, "busy")
                raise HttpError(429, "Počkaj na odpoveď asistenta.")
            self._first_idea(s, t, "prompt", str(b.get("draft") or ""))
            level = peqi_live.classify(user_text)
            # the scrubbed text is what is stored AND what leaves this server; only
            # the PEQI label above reads the raw text, in memory
            stored, removed = self.scrubber.clean(user_text)
            if cid:
                s.client_ids.add(cid)
            pid = self.log.emit(ev.PROMPT_SENT, p, taskId=t.id, promptText=stored,
                                promptChars=len(user_text), turn=len(s.turns) // 2 + 1,
                                peqiLevel=level, peqiWeight=peqi_live.WEIGHTS.get(level),
                                **({"clientId": cid} if cid else {}),
                                **({"scrubbed": removed} if removed else {}))["eventId"]
            hit = self.safety.screen_input(user_text) if self.safety else None
            if hit:
                # a crisis gets the helplines, a blocked topic the refusal; no model
                # call, not counted in the limits, not resent as history
                s.last_ask = now
                self.log.emit(ev.SAFETY, p, taskId=t.id, stage="input", action=hit.kind,
                              category=hit.category, promptId=pid, replyText=hit.reply)
                self._count("blocked")
                return {"text": hit.reply, "safety": hit.kind}
            s.asked += 1
            limit = self.budget.check(s.asked - 1) if self.budget else None
            if limit:
                self.log.emit(ev.PROVIDER_ERROR, p, taskId=t.id, detail=limit, promptId=pid,
                              replyText=LIMIT_TEXT)
                self._count("limited")
                return {"text": LIMIT_TEXT, "degraded": True}
            adapted = {}                            # what A wrote this reply for
            if self.condition == "A":
                # the hint level comes from the knowledge state, never from the browser
                hint = hint_level_for(s.state.mastery(t.skill))
                adapted = dict(hintLevel=hint, mastery=round(s.state.mastery(t.skill), 4))
                msgs = build_messages(self.lesson.topic, t, s.state, hint, s.turns, stored,
                                      subject=self.lesson.subject, grade=self.lesson.grade)
            else:
                msgs = build_messages_generic(s.turns, stored)
            s.asking, s.last_ask = True, now       # set last: a failure above cannot lock out

        try:
            # outside the lock: a model reply may take seconds
            reply = self.provider.complete(msgs, max_tokens=self.max_tokens)
        finally:
            with s.lock:
                s.asking = False

        with s.lock:
            if reply.error:
                self.log.emit(ev.PROVIDER_ERROR, p, taskId=t.id, detail=reply.error,
                              promptId=pid, replyText=UNAVAILABLE_TEXT)
                self._count("failed")
                return {"text": UNAVAILABLE_TEXT, "degraded": True}
            if self.budget:
                self.budget.count(self.usage_model, self.condition, getattr(reply, "usage", None))
            text, guarded = reply.text, False
            declined = getattr(reply, "safety", None)        # the model's own decline
            if declined:
                self.log.emit(ev.SAFETY, p, taskId=t.id, stage="model", action="refusal",
                              category=declined.partition(":")[2] or "?", promptId=pid)
            if self.safety and not declined:
                text, cut = self.safety.screen_output(text)
                if cut:
                    self.log.emit(ev.SAFETY, p, taskId=t.id, stage="output",
                                  action="link_removed" if cut == "link" else "replaced",
                                  category=cut, originalChars=len(reply.text), promptId=pid)
            if self.condition == "A":
                g = guard_output(text, t.answer)
                if not g.passed:
                    # a system prompt is a request, not a constraint; the rate at
                    # which it fails is a number the thesis has to report
                    self.log.emit(ev.GUARD_VIOLATION, p, taskId=t.id,
                                  violations=g.violations, originalChars=len(text),
                                  promptId=pid)
                    guarded = True
                text = g.text
            s.turns.append({"role": "user", "content": stored})   # resent next turn
            s.turns.append({"role": "assistant", "content": text})
            s.replies.append(text)
            self.latencies.append(reply.latency_ms)
            del self.latencies[:-500]                     # the dashboard reads the last 50
            usage = getattr(reply, "usage", None)          # tokens: Claude only
            stop = getattr(reply, "stop", None)            # why the model stopped: Claude only
            # the text as the pupil saw it, not scrubbed: the model only ever got
            # scrubbed text; the model's own text too when a filter or the guard
            # changed it, for the check that nothing slipped past them
            self.log.emit(ev.ASSISTANT_REPLY, p, taskId=t.id, replyChars=len(text),
                          latencyMs=reply.latency_ms, model=reply.model, guarded=guarded,
                          replyFeatures=reply_features(text, t.answer), promptId=pid,
                          replyText=text, **adapted,
                          **({"modelText": reply.text} if reply.text != text else {}),
                          **({"stopReason": stop} if stop else {}),
                          **({"tokens": usage} if usage else {}))
        return {"text": text}

    def unanswered(self, p: str, b: dict, reason: str, **extra) -> None:
        """A prompt the assistant does not get is still the pupil's prompt: written
        with its text (scrubbed, as every prompt), why it was not answered, and the
        live PEQI label, for the manual coding (RUNS: _PROMPTS.json, _PROMPTS.txt).
        No metric reads PROMPT_UNANSWERED: PEQI and the rest stay as they were.

        reason: no_assistant (K), outside_lesson, empty, too_long, unknown_task,
        busy (the previous one is still being answered), locked (lockdown.py),
        offline (the page could not send it then and delivered it later)."""
        s = self.touch(p)
        text = str(b.get("prompt") or "").strip()
        stored, removed = self.scrubber.clean(text) if text else ("", {})
        level = peqi_live.classify(text) if text else None
        cid = _client_id(b)
        with s.lock:
            if cid:
                s.client_ids.add(cid)
            self.log.emit(ev.PROMPT_UNANSWERED, p,
                          taskId=str(b.get("taskId") or "")[:40] or None,
                          promptText=stored, promptChars=len(text), reason=reason,
                          peqiLevel=level, peqiWeight=peqi_live.WEIGHTS.get(level),
                          **({"clientId": cid} if cid else {}),
                          **({"scrubbed": removed} if removed else {}), **extra)

    def late(self, p: str, b: dict) -> dict:
        """A prompt the page could not send when the pupil asked it (no network),
        delivered later only to be written: never answered, in any part of the
        session, also from a locked pupil. Written once: a prompt whose page id is
        already written (it did reach the server before the connection broke) is
        not written again."""
        s = self.touch(p)
        cid = _client_id(b)
        with s.lock:
            if cid and cid in s.client_ids:
                return {"logged": False, "duplicate": True}
            at = _client_time(b.get("askedAt"))
            self.unanswered(p, b, "offline", **({"askedAt": at} if at else {}))
        return {"logged": True}

    def _count(self, kind: str) -> None:
        """The admin's counter; it must never break a pupil's question."""
        if self.budget:
            try:
                self.budget.note(kind, self.usage_model, self.condition)
            except Exception as e:                   # noqa: BLE001
                log("error", "assistant counter", error=str(e))

    def solution(self, p: str, b: dict) -> dict:
        """Asking for the solution is help-seeking behaviour: logged in every
        condition. Only A has the gate; K and G see it at the end of the lesson."""
        s = self.touch(p)
        t = self._task(b)
        with s.lock:
            self.log.emit(ev.SOLUTION_REQUESTED, p, taskId=t.id)
            if self.condition != "A":
                return {"mode": "later"}
            if t.id in s.explained:
                return {"mode": "unlocked", "solution": t.solution or t.answer}
        return {"mode": "gate"}

    def explain(self, p: str, b: dict) -> dict:
        """The self-explanation gate. Only condition A has one."""
        s = self.touch(p)
        t = self._task(b)
        text = str(b.get("text") or "")[:4000]
        with s.lock:
            if self.condition != "A":
                s.explained.add(t.id)
                return {"accepted": True, "reason": ""}
            res = check_self_explanation(text)
            stored, removed = self.scrubber.clean(text)
            self.log.emit(ev.SELF_EXPLANATION, p, taskId=t.id, accepted=res.accepted,
                          checks=res.checks, text=stored, chars=len(text),
                          replyText=res.reason, **({"scrubbed": removed} if removed else {}))
            out = {"accepted": res.accepted, "reason": res.reason}
            if res.accepted:
                s.explained.add(t.id)
                self.log.emit(ev.SOLUTION_UNLOCKED, p, taskId=t.id)
                out["solution"] = t.solution or t.answer
        return out

    def telemetry(self, p: str, b: dict) -> dict:
        """Interaction counters since the last beat; never any content."""
        self.touch(p)
        win = 10 * 60 * 1000
        fields = dict(clicks=_int(b.get("clicks"), 0, 5000),
                      keys=_int(b.get("keys"), 0, 50000),
                      focusLoss=_int(b.get("focusLoss"), 0, 500),
                      hiddenMs=_int(b.get("hiddenMs"), 0, win),
                      activeMs=_int(b.get("activeMs"), 0, win),
                      idleMs=_int(b.get("idleMs"), 0, win))
        if any(fields.values()):
            self.log.emit(ev.INTERACTION, p, taskId=str(b.get("taskId") or "") or None,
                          view=str(b.get("view") or "")[:20], phase=self.phase, **fields)
        return {"ok": True}

    def pulse(self, p: str) -> dict:
        self.touch(p)
        return {"activity": self.live.pulse(), "phase": self.phase, "now": time.time(),
                "me": p[:4]}

    def activity(self, p: str) -> dict:
        self.touch(p)
        v = self.live.view_for(p)
        if v is None:
            return {"activity": None}
        if v.pop("first_view"):
            self.log.emit(ev.ACTIVITY_VIEW, p, activityId=v["activity"]["id"],
                          version=v["version"], activityType=v["activity"]["type"],
                          phase=self.phase)
        return v

    def activity_respond(self, p: str, b: dict) -> dict:
        self.touch(p)
        aid = str(b.get("activityId") or "")
        version = _int(b.get("version"), 0, 10 ** 9)
        resp = b.get("response")
        try:
            checked = self.live.respond(p, aid, version, resp if isinstance(resp, dict) else {})
        except act.ActivityError as e:
            raise HttpError(400, str(e))
        logged = {k: v for k, v in checked.items() if k != "text"}
        if checked.get("text"):
            logged["textChars"] = len(checked["text"])
            if self.log_answer_text:
                logged["text"], removed = self.scrubber.clean(checked["text"])
                if removed:
                    logged["scrubbed"] = removed
        self.log.emit(ev.ACTIVITY_RESPONSE, p, activityId=aid, version=version,
                      activityType=self.live.library[aid]["type"], phase=self.phase,
                      latencyMs=checked.get("latency_ms"),
                      **{k: v for k, v in logged.items() if k != "latency_ms"})
        return {"ok": True, "mine": checked}

    def activity_engage(self, p: str, b: dict) -> dict:
        self.touch(p)
        self.log.emit(ev.ACTIVITY_ENGAGEMENT, p,
                      activityId=str(b.get("activityId") or "")[:40],
                      version=_int(b.get("version"), 0, 10 ** 9),
                      steps=_int(b.get("steps"), 0, 10000),
                      plays=_int(b.get("plays"), 0, 1000),
                      msVisible=_int(b.get("msVisible"), 0, 3 * 3600 * 1000),
                      predictions=_int(b.get("predictions"), 0, 1000),
                      predictionsCorrect=_int(b.get("predictionsCorrect"), 0, 1000))
        return {"ok": True}

    # --- what the teacher may see ----------------------------------------------------
    def progress_label(self, s: PupilState) -> str:
        if s.current is None and s.completed and self._finished(s):
            return "hotovo"
        if s.current in self.main:
            return f"Ú{self.main.index(s.current) + 1}"
        return "medzikrok" if s.current else "—"

    def _finished(self, s: PupilState) -> bool:
        return all(t in s.completed for t in self.main)

    def overview(self) -> dict:
        """Technical counts only, as in the kit: who is connected and where in
        the task sequence (by pseudonym prefix), the phase, the model's health.
        Never a prompt, never the consent choice."""
        now = time.time()
        with self.lock:
            sess = list(self.pupils.values())
        counts = dict(pupils=len(sess),
                      online=sum(1 for s in sess if now - s.last_seen < CONNECTED_WINDOW),
                      finished=sum(1 for s in sess if self._finished(s)),
                      multi_device=sum(1 for s in sess if len(s.devices) > 1))
        hist = {f"Ú{i + 1}": 0 for i in range(len(self.main))}
        hist["medzikrok"] = 0
        hist["hotovo"] = 0
        grid = []
        for s in sorted(sess, key=lambda x: x.pseudonym):
            label = self.progress_label(s)
            if label in hist:
                hist[label] += 1
            grid.append(dict(id=s.pseudonym[:4], task=label,
                             online=now - s.last_seen < CONNECTED_WINDOW))
        c = self.log.counts
        lat = sorted(self.latencies[-50:])
        return dict(
            lesson=dict(topic=self.lesson.topic, subject=self.lesson.subject,
                        lessonId=self.lesson.lesson_id, status=self.lesson.status,
                        condition=self.condition, session=self.log.session,
                        period=self.log.period, provider=self.provider_name,
                        started=self.started, now=now, phase=self.phase,
                        phases=[dict(id=p, label=act.PHASE_LABELS[p]) for p in act.PHASES],
                        nTasks=len(self.main)),
            counts=counts, progress=hist, grid=grid,
            health=dict(events=sum(c.values()), prompts=c.get(ev.PROMPT_SENT, 0),
                        replies=c.get(ev.ASSISTANT_REPLY, 0),
                        provider_errors=c.get(ev.PROVIDER_ERROR, 0),
                        guard_violations=c.get(ev.GUARD_VIOLATION, 0),
                        latency_ms_median=lat[len(lat) // 2] if lat else None),
            live=self.live_state(),
            history=self.live.history[-12:])

    def live_state(self) -> dict | None:
        with self.live.lock:
            cur = self.live.current
            if not cur:
                return None
            return dict(cur, activity=self.live.library[cur["id"]],
                        results=self.live.results())

    def library(self) -> dict:
        with self.live.lock:
            packs: dict[str, list] = {}
            for a in self.live.library.values():
                packs.setdefault(a.get("pack", "vlastne"), []).append(a)
        titles = {k: v["title"] for k, v in self.live.packs.items()}
        titles.setdefault("vlastne", "Vytvorené počas hodiny")
        titles.setdefault("skola", "Aktivity školy")
        return {"packs": [dict(pack=k, title=titles.get(k, k), activities=v)
                          for k, v in packs.items()],
                "subject": self.lesson.subject,
                "types": [dict(id=t, label=act.TYPE_LABELS[t]) for t in act.TYPES],
                "phases": [dict(id=p, label=act.PHASE_LABELS[p]) for p in act.PHASES]}

    def set_phase(self, ph: str) -> dict:
        if ph not in act.PHASES:
            raise HttpError(400, "neznáma fáza")
        self.phase = ph
        self.log.emit(ev.PHASE, ev.CLASS, phase=ph)
        return {"ok": True, "phase": ph}

    def start_activity(self, aid: str) -> dict:
        try:
            cur = self.live.start(aid)
        except act.ActivityError as e:
            raise HttpError(400, str(e))
        a = self.live.library[aid]
        self.log.emit(ev.ACTIVITY_STARTED, ev.CLASS, activityId=aid, version=cur["version"],
                      activityType=a["type"], pack=a.get("pack"), phase=self.phase)
        return {"ok": True, "live": self.live_state()}

    def reveal(self) -> dict:
        try:
            cur = self.live.reveal()
        except act.ActivityError as e:
            raise HttpError(400, str(e))
        res = self.live.results(public=True)
        self.log.emit(ev.ACTIVITY_REVEALED, ev.CLASS, activityId=cur["id"],
                      version=cur["version"], n=res.get("n"), viewers=res.get("viewers"),
                      correctShare=res.get("correct_share"))
        return {"ok": True, "live": self.live_state()}

    def close_activity(self) -> dict:
        closed = self.live.close()
        if closed:
            self.log.emit(ev.ACTIVITY_CLOSED, ev.CLASS, activityId=closed["id"],
                          version=closed["version"])
        return {"ok": True}

    def create_activity(self, definition: dict, start: bool) -> dict:
        try:
            a = self.live.add(definition, adhoc=True)
        except act.ActivityError as e:
            raise HttpError(400, str(e))
        # the definition is logged, so the analysis knows exactly what was asked
        self.log.emit(ev.ACTIVITY_DEFINED, ev.CLASS, activityId=a["id"], definition=a)
        out = {"ok": True, "activity": a}
        if start:
            out.update(self.start_activity(a["id"]))
        return out

    def metrics_rows(self) -> list[dict]:
        return metrics.compute(self.log.read())

    def metrics_csv(self) -> str:
        rows = self.metrics_rows()
        buf = io.StringIO()
        cols: list[str] = []
        for row in rows:
            cols += [k for k in row if k not in cols]
        w = csv.DictWriter(buf, fieldnames=cols or ["pseudonym"])
        w.writeheader()
        for row in rows:
            w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in cols})
        return buf.getvalue()

    def purge(self, p: str) -> bool:
        """Delete one pupil's records here (admin deletion after a withdrawal)."""
        self.log.emit(ev.CONSENT_WITHDRAWN, p, force=True, by="admin")
        ok = self.log.purge(p, keep=(ev.CONSENT_WITHDRAWN,))
        with self.lock:
            self.pupils.pop(p, None)
        return ok

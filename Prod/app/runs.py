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
              _PROMPTS.json      a lesson: every prompt of every pupil, also those the
              _PROMPTS.txt       assistant never got, with what became of them; the
                                 .txt to read, the .json for a program (with the replies)
          CHATS/
            <code>.txt           one pupil's conversations with the assistant in every
            <code>.json          lesson of the class in this run: each prompt with the
                                 answer the pupil saw, the model's own text where a
                                 filter or A's guard changed it, and around them the
                                 tasks, answers and the solutions the teacher showed;
                                 .txt to read, .json for a program
            _INDEX.txt           the class at a glance: per pupil the prompts, replies
                                 and the safety interventions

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
from collections import Counter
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
    write_text(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")


def write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# ======================================================================== prompts
# Every prompt of a lesson in one list, to read and to code by hand later: also
# the prompts the assistant never got (lesson.py `unanswered`).
PROMPTS_JSON, PROMPTS_TXT = "_PROMPTS.json", "_PROMPTS.txt"
NOT_RECEIVED = {
    "no_assistant": "neprijatá: na hodine bez AI (K) asistent nie je",
    "outside_lesson": "neprijatá: mimo hodiny (test alebo iná časť)",
    "empty": "neprijatá: prázdna správa",
    "too_long": "neprijatá: príliš dlhá správa",
    "unknown_task": "neprijatá: neznáma úloha",
    "activity_closed": "neprijatá: aktivita už skončila",
    "animation": "neprijatá: počas animácie asistent nie je aktívny",
    "answered": "neprijatá: úloha alebo aktivita už bola odovzdaná (asistent zamknutý do ďalšej)",
    "busy": "neprijatá: asistent ešte odpovedal na predchádzajúcu otázku",
    "locked": "neprijatá: žiak bol zamknutý",
    "offline": "neodoslaná pre výpadok spojenia, stránka ju doručila neskôr",
}
# the pupil's own rating of their final answer to a task (lesson.py RATINGS)
RATING_TEXT = {        # "Som si istý/á, že moja odpoveď je…" and the button
    "sure_correct": "som si istý/á, že moja odpoveď je správna",
    "unsure": "váham sa odpovedať",
    "sure_wrong": "som si istý/á, že moja odpoveď je nesprávna",
}
OUTCOMES = {                    # outcome -> the summary line of _PROMPTS.txt
    "answered": "zodpovedané", "blocked": "zablokované filtrom",
    "limit": "nad limit asistenta", "error": "chyba asistenta",
    "no_reply_recorded": "bez záznamu odpovede", "not_received": "asistent nedostal",
    "undelivered": "neodoslané (výpadok spojenia)"}
_AFTER = (ev.ASSISTANT_REPLY, ev.SAFETY, ev.PROVIDER_ERROR, ev.GUARD_VIOLATION)
_LEVELS = ("L0", "L1", "L2", "L3", "L4", "X")


def prompt_items(by: dict[str, list], names: dict[str, str]) -> list[dict]:
    """Every prompt of the lesson, of every pupil in the journal, with what became
    of it. By pupil code, then time: one conversation in one piece."""
    items = [it for p, evs in by.items() for it in pupil_prompts(evs, names.get(p) or p)]
    items.sort(key=lambda x: (str(x["code"]), x["time"] or ""))
    for n, it in enumerate(items, 1):
        it["n"] = n
    return items


def pupil_prompts(evs: list[dict], code: str) -> list[dict]:
    """One pupil's prompts in one lesson, in the journal's order, each with what
    became of it and what the pupil was shown back. PROMPT_SENT reached the
    assistant: what followed is joined by its `promptId` (in a journal from
    before `promptId`: the pupil's records up to the reply, the filter, the limit
    or the error). PROMPT_UNANSWERED never did: `reason` says why."""
    items: list[dict] = []
    sent: dict[str, dict] = {}
    waiting = None                        # the pupil's prompt still without its end
    for e in evs:
        k = e.get("kind")
        if k in (ev.PROMPT_SENT, ev.PROMPT_UNANSWERED):
            it = _prompt_item(e, code, k == ev.PROMPT_SENT)
            items.append(it)
            if k == ev.PROMPT_SENT:
                sent[e.get("eventId")] = waiting = it
        elif k in _AFTER:
            if e.get("promptId"):
                it = sent.get(e["promptId"])
            elif k == ev.GUARD_VIOLATION and not e.get("violations"):
                continue                  # the assistant asked for in K or in a test
            else:
                it = waiting
            if it is not None and _follow(it, e) and it is waiting:
                waiting = None
    for it in items:
        it["outcomeText"] = _outcome_text(it)
    return items


def _local(ts) -> str | None:
    try:
        return ev._ts(str(ts)).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return None


def _prompt_item(e: dict, code: str, reached: bool) -> dict:
    reason = None if reached else str(e.get("reason") or "?")
    return {
        "n": 0,
        "time": _local(e.get("timestamp")),
        "askedAt": _local(e["askedAt"]) if e.get("askedAt") else None,
        "code": code,
        "taskId": e.get("taskId"),
        # a prompt about the live activity on the screens instead of a task
        "activityId": e.get("activityId"),
        "activityVersion": e.get("activityVersion"),
        "activityType": e.get("activityType"),
        "activityTitle": e.get("activityTitle"),
        "activityQuestion": e.get("activityQuestion"),
        "turn": e.get("turn"),
        "text": e.get("promptText") or "",
        "chars": e.get("promptChars"),
        "removed": e.get("scrubbed") or None,
        "peqiLive": e.get("peqiLevel"),
        "reachedAssistant": reached,
        "outcome": ("no_reply_recorded" if reached
                    else "undelivered" if reason == "offline" else "not_received"),
        "detail": reason,
        "flags": [],
        "eventId": e.get("eventId"),
        "reply": None,              # what the pupil was shown back (_reply)
        "guardViolations": None,    # A's guard replaced the model's text: why
        "outputFilter": None,       # the output filter changed the model's text: why
        "modelDeclined": None,      # the model declined by itself: its category
    }


def _reply(e: dict, source: str) -> dict:
    """What the pupil saw after a prompt. source: model (the assistant's reply,
    after the filter and A's guard), input_filter (the crisis or refusal text,
    no model call), app (the limit or the failure text). `text` None: a journal
    from before the texts were written."""
    r = {"source": source, "text": e.get("replyText"), "time": _local(e.get("timestamp"))}
    if source == "model":
        r.update(chars=e.get("replyChars"), latencyMs=e.get("latencyMs"), model=e.get("model"),
                 hintLevel=e.get("hintLevel"), mastery=e.get("mastery"),
                 stopReason=e.get("stopReason"), tokens=e.get("tokens"),
                 modelText=e.get("modelText"))
    return r


def _follow(it: dict, e: dict) -> bool:
    """What became of a prompt that reached the assistant. True: its last record."""
    k = e.get("kind")
    if k == ev.ASSISTANT_REPLY:
        it["outcome"] = "answered"
        if e.get("guarded") and "guarded" not in it["flags"]:
            it["flags"].append("guarded")
        it["reply"] = _reply(e, "model")
        return True
    if k == ev.SAFETY and e.get("stage") == "input":
        it["outcome"] = "blocked"
        it["detail"] = "crisis" if e.get("action") == "crisis" else str(e.get("category") or "?")
        it["reply"] = _reply(e, "input_filter")
        return True
    if k == ev.PROVIDER_ERROR:
        d = str(e.get("detail") or "")
        it["outcome"], it["detail"] = ("limit" if d.startswith("limit_") else "error"), d or None
        it["reply"] = _reply(e, "app")
        return True
    if k == ev.GUARD_VIOLATION:
        flag, it["guardViolations"] = "guarded", list(e.get("violations") or [])
    elif e.get("stage") == "model":
        flag, it["modelDeclined"] = "declined", str(e.get("category") or "?")
    else:
        flag, it["outputFilter"] = "filtered", str(e.get("category") or "?")
    if flag not in it["flags"]:
        it["flags"].append(flag)
    return False


def _outcome_text(it: dict) -> str:
    o, d = it["outcome"], it["detail"]
    if o == "answered":
        notes = {"guarded": "strážca nahradil hotové riešenie", "declined": "model odmietol",
                 "filtered": "filter upravil odpoveď"}
        extra = "; ".join(notes[f] for f in it["flags"] if f in notes)
        return "zodpovedaná" + (f" ({extra})" if extra else "")
    if o == "blocked":
        return ("zablokovaná filtrom: krízová správa, žiak dostal linky pomoci" if d == "crisis"
                else f"zablokovaná filtrom: zakázaná téma ({d})")
    if o == "limit":
        return f"bez odpovede: nad limit asistenta ({d})"
    if o == "error":
        return "bez odpovede: chyba asistenta"
    if o == "no_reply_recorded":
        return "bez záznamu odpovede"
    return NOT_RECEIVED.get(d, f"neprijatá ({d})")


def _about(it: dict) -> list[str]:
    """What a prompt was about, in words: the task, or the live activity."""
    if it.get("activityId"):
        title = it.get("activityTitle")
        out = [f"aktivita {it['activityId']}" + (f" „{title}“" if title else "")]
        if it.get("turn"):
            out.append(f"{it['turn']}. otázka k aktivite")
        return out
    out = [f"úloha {it['taskId']}"] if it.get("taskId") else []
    if it.get("turn"):
        out.append(f"{it['turn']}. otázka k úlohe")
    return out


def _otazky(n: int) -> str:
    return f"{n} " + ("otázka" if n == 1 else "otázky" if 2 <= n <= 4 else "otázok")


def prompts_doc(head: dict, items: list[dict]) -> dict:
    return dict(head, prompts=len(items), pupils=len({it["code"] for it in items}),
                byOutcome=dict(Counter(it["outcome"] for it in items)),
                byPeqiLive=dict(Counter(it["peqiLive"] or "-" for it in items)),
                items=items)


def prompts_text(head: dict, items: list[dict]) -> str:
    """The same list to read: header, counts, then every pupil's prompts in order."""
    part, cls = head.get("part") or {}, head.get("class") or {}
    topic, school = head.get("topic") or {}, head.get("school") or {}
    cond = head.get("condition")
    pupils = len({it["code"] for it in items})
    out = [
        "OTÁZKY ŽIAKOV ASISTENTOVI",
        "Všetky otázky tejto hodiny, aj tie, ktoré asistent nedostal. Súbor sa prepisuje",
        "zo záznamu hodiny, ručné hodnotenie rob v kópii. To isté pre program: _PROMPTS.json.",
        "Odpovede asistenta celé: CHATS/<kód žiaka>.txt v priečinku triedy.",
        "",
        f"hodina:     {Path(str(part.get('folder') or '')).name}",
        f"beh:        {(head.get('run') or {}).get('folder')}",
        f"škola:      {school.get('name')} · trieda {cls.get('label')} · {head.get('subject')}",
        f"téma:       {topic.get('id')} {topic.get('title')}",
        "podmienka:  " + {"K": "K (bez AI)", "G": "G (generatívna AI)",
                          "A": "A (adaptívna AI)"}.get(cond, str(cond)),
        f"zapísané:   {head.get('writtenAt')}",
        "",
        f"spolu:      {_otazky(len(items))} od {pupils} {'žiaka' if pupils == 1 else 'žiakov'}",
    ]
    if items:
        oc = Counter(it["outcome"] for it in items)
        out.append("            " + ", ".join(f"{OUTCOMES.get(k, k)} {v}" for k, v in oc.items()))
        lv = Counter(it["peqiLive"] or "-" for it in items)
        out.append("PEQI živo:  " + " · ".join(f"{k} {lv[k]}" for k in _LEVELS if lv[k])
                   + (f" · bez úrovne {lv['-']}" if lv["-"] else ""))
    code = None
    for it in items:
        if it["code"] != code:
            code = it["code"]
            mine = sum(1 for x in items if x["code"] == code)
            out += ["", "=" * 76, f"{code}   ({_otazky(mine)})", "=" * 76]
        bits = [f"#{it['n']}", (it["time"] or "")[11:19]]
        if it["askedAt"]:
            bits.append(f"(položená {it['askedAt'][11:19]})")
        bits += _about(it)
        bits += [f"PEQI {it['peqiLive'] or '–'}", it["outcomeText"]]
        out += ["", "  ".join(bits), it["text"] or "(prázdna)"]
    return "\n".join(out) + "\n"


# ======================================================================== chats
# One file per pupil: their conversations with the assistant in every lesson of
# the class in this run, as the pupil saw them, with what they did around them.
# To read (did anything slip past the filters and A's guard; how A tutored) and
# for a program. Built from the lesson journals, like every file here.
CHATS_DIR, CHATS_INDEX = "CHATS", "_INDEX.txt"
ACTIVITY_LABELS = {"poll": "rýchla otázka", "predict": "predpoveď", "order": "zoraď kroky",
                   "animation": "animácia", "handson": "praktická úloha", "reflect": "reflexia"}
CONDITION_TEXT = {"K": "K (bez AI)", "G": "G (generatívna AI)", "A": "A (adaptívna AI)"}
# what a conversation file reads from a lesson journal; the rest (clicks, focus,
# activities) stays in the pupil's file of the lesson
CHAT_KINDS = frozenset({ev.CONSENT, ev.TASK_SHOWN, ev.ADAPTIVE_DECISION, ev.ATTEMPT,
                        ev.TASK_SKIPPED, ev.SOLUTION_REQUESTED, ev.SELF_EXPLANATION,
                        ev.SOLUTION_VIEW, ev.PROMPT_SENT, ev.PROMPT_UNANSWERED, *_AFTER})
JOURNALS_KEPT = 48              # other lessons' journals kept parsed between flushes
_RULE = "=" * 76


def _pl(n: int, one: str, few: str, many: str) -> str:
    return f"{n} " + (one if n == 1 else few if 2 <= n <= 4 else many)


def _hm(ts) -> str:
    return str(ts or "")[11:19]


def _day(ts) -> str:
    ts = str(ts or "")
    return f"{ts[8:10]}.{ts[5:7]}.{ts[0:4]}" if len(ts) >= 10 else "?"


def _indent(text, pad: str = "    ") -> list[str]:
    return [pad + x if x.strip() else "" for x in str(text).splitlines()] or [""]


def chat_lesson(head: dict, evs: list[dict], code: str, tasks: dict,
                models: list[str], tasks_note: str | None = None) -> dict:
    """One lesson of one pupil: the lesson, how the pupil used the assistant, and
    the timeline in the journal's order: the tasks shown, every prompt with what
    the pupil saw back, the answers and the solutions the teacher showed."""
    items = {it["eventId"]: it for it in pupil_prompts(evs, code)}
    timeline: list[dict] = []
    seen: set = set()
    activities: set = set()               # the showings of live activities asked about
    decision = None                       # A's choice of the next task
    for e in evs:
        k, t, tid = e.get("kind"), _local(e.get("timestamp")), e.get("taskId")
        if k in (ev.PROMPT_SENT, ev.PROMPT_UNANSWERED):
            if e.get("eventId") in items:
                it = items[e["eventId"]]
                shown = (it.get("activityId"), it.get("activityVersion"))
                if it.get("activityId") and shown not in activities:
                    activities.add(shown)
                    timeline.append(dict(type="activity", time=t, activityId=shown[0],
                                         version=shown[1], kind=it.get("activityType"),
                                         title=it.get("activityTitle"),
                                         question=it.get("activityQuestion")))
                timeline.append(dict(type="prompt", **it))
        elif k == ev.ADAPTIVE_DECISION:
            if e.get("action") == "skip_mastered":
                timeline.append(dict(type="skipped_mastered", time=t, taskId=e.get("task_id"),
                                     mastery=e.get("mastery"), reason=e.get("reason")))
            elif e.get("task_id"):
                decision = e
        elif k == ev.TASK_SHOWN:
            task = tasks.get(tid)
            x = dict(type="task", time=t, taskId=tid, index=e.get("index"),
                     total=e.get("total"), hintLevel=e.get("hintLevel"), again=tid in seen,
                     adaptive=None, mastery=None, reason=None, statement=None, answer=None)
            if decision is not None and decision.get("task_id") == tid:
                x.update(adaptive=decision.get("action"), mastery=decision.get("mastery"),
                         reason=decision.get("reason"))
            decision = None
            if tid not in seen and task is not None:
                x.update(statement=task.prompt, answer=task.answer)
            seen.add(tid)
            timeline.append(x)
        elif k == ev.ATTEMPT:
            timeline.append(dict(type="attempt", time=t, taskId=tid, answer=e.get("answerText"),
                                 chars=e.get("answerChars"), correct=e.get("correct"),
                                 rating=e.get("rating"), confidence=e.get("confidence"),
                                 autoCorrect=e.get("autoCorrect")))
        elif k == ev.TASK_SKIPPED:
            timeline.append(dict(type="task_skipped", time=t, taskId=tid))
        elif k == ev.SOLUTION_REQUESTED:
            timeline.append(dict(type="solution_requested", time=t, taskId=tid))
        elif k == ev.SOLUTION_VIEW:
            timeline.append(dict(type="solution_view", time=t, taskId=tid,
                                 currentTask=e.get("currentTask")))
        elif k == ev.SELF_EXPLANATION:
            timeline.append(dict(type="explanation", time=t, taskId=tid, text=e.get("text"),
                                 accepted=e.get("accepted"), feedback=e.get("replyText")))
    prompts = [x for x in timeline if x["type"] == "prompt"]
    asked = sorted(x["time"] for x in prompts if x["time"])
    part = head.get("part") or {}
    return dict(
        classSession=(head.get("classSession") or {}).get("id"), subject=head.get("subject"),
        topic=head.get("topic"), condition=head.get("condition"),
        assistant=head.get("assistant"), lessonFolder=part.get("folder"),
        startedAt=part.get("startedAt"), stoppedAt=part.get("stoppedAt"),
        versions=head.get("versions"), models=models, tasksNote=tasks_note,
        use=dict(prompts=len(prompts),
                 replies=sum(1 for x in prompts if x["outcome"] == "answered"),
                 firstPrompt=asked[0] if asked else None,
                 lastPrompt=asked[-1] if asked else None,
                 byOutcome=dict(Counter(x["outcome"] for x in prompts)),
                 tasksShown=len(seen),
                 activityPrompts=sum(1 for x in prompts if x.get("activityId"))),
        timeline=timeline)


def _interventions(it: dict) -> list[str]:
    """What the safety layers did to one prompt or its reply, in words."""
    out = []
    if it["outcome"] == "blocked":
        out.append(it["outcomeText"])
    if "declined" in it["flags"]:
        out.append(f"model odmietol ({it.get('modelDeclined') or '?'})")
    if "filtered" in it["flags"]:
        cat = it.get("outputFilter")
        out.append("filter odstránil odkaz" if cat == "link"
                   else f"filter nahradil odpoveď ({cat or '?'})")
    if "guarded" in it["flags"]:
        v = it.get("guardViolations")
        out.append("strážca nahradil hotové riešenie" + (f" ({', '.join(v)})" if v else ""))
    return out


def chat_doc(code: str, pseudonym: str, base: dict, lessons: list[dict]) -> dict:
    """The pupil's file: the prompts numbered through all lessons, and every
    intervention of the safety layers listed up front."""
    n, interventions = 0, []
    for lesson in lessons:
        for x in lesson["timeline"]:
            if x["type"] == "prompt":
                n += 1
                x["n"] = n
                notes = _interventions(x)
                if notes:
                    interventions.append(dict(n=n, time=x["time"], subject=lesson["subject"],
                                              topic=(lesson["topic"] or {}).get("id"),
                                              notes=notes))
    return dict(code=code, pseudonym=pseudonym, **base, prompts=n,
                replies=sum(lesson["use"]["replies"] for lesson in lessons),
                interventions=interventions, lessons=lessons)


def _span(lesson: dict) -> str:
    a, b = lesson.get("startedAt"), lesson.get("stoppedAt")
    if not a:
        return "hodina nezačala"
    end = "beží" if not b else _hm(b) if b[:10] == a[:10] else f"{_day(b)} {_hm(b)}"
    return f"{_day(a)} {_hm(a)} – {end}"


def _use_line(lesson: dict) -> str:
    u = lesson["use"]
    if lesson["condition"] == "K":
        return "asistent na hodine nebol" + (
            f"; pokusy použiť ho: {u['prompts']}" if u["prompts"] else "")
    if not u["prompts"]:
        return "asistent nepoužitý"
    when = (f" ({_hm(u['firstPrompt'])[:5]}–{_hm(u['lastPrompt'])[:5]})"
            if u["firstPrompt"] else "")
    return (f"asistent: {_otazky(u['prompts'])}{when}: "
            + ", ".join(f"{OUTCOMES.get(k, k)} {v}" for k, v in u["byOutcome"].items()))


def _prompt_lines(it: dict, cond: str) -> list[str]:
    bits = [f"#{it.get('n') or '?'}", _hm(it["time"])]
    if it["askedAt"]:
        at = it["askedAt"]
        bits.append(f"(položená {_hm(at) if at[:10] == str(it['time'])[:10] else _day(at) + ' ' + _hm(at)})")
    bits += _about(it)
    bits.append(f"PEQI {it['peqiLive'] or '–'}")
    out = ["", "  ".join(bits), "  ŽIAK:", *_indent(it["text"] or "(prázdna)")]
    r = it.get("reply")
    if r is None:
        return out + [f"  -> {it['outcomeText']}"]
    if r["source"] != "model":
        out.append(f"  APLIKÁCIA {_hm(r['time'])}, nie model — {it['outcomeText']}; žiak videl:")
    else:
        meta = []
        if r.get("latencyMs") is not None:
            meta.append(f"{r['latencyMs'] / 1000:.1f} s".replace(".", ","))
        if cond == "A" and r.get("hintLevel"):
            meta.append(f"nápoveda {r['hintLevel']} z 4")
        if cond == "A" and r.get("mastery") is not None:
            meta.append(f"zvládnutie {r['mastery']:.2f}".replace(".", ","))
        notes = _interventions(it)
        if r.get("stopReason") == "max_tokens":
            notes.append("odpoveď useknutá (limit dĺžky)")
        head = f"  ASISTENT {_hm(r['time'])}" + (f" ({' · '.join(meta)})" if meta else "")
        out.append(head + (" — " + "; ".join(notes) + "; žiak videl:" if notes else ":"))
    out += (_indent(r["text"]) if r["text"] is not None
            else ["    (text odpovede sa v tejto verzii aplikácie ešte neukladal)"])
    if r.get("modelText"):
        out += ["  MODEL PÔVODNE NAPÍSAL (žiak to nevidel):", *_indent(r["modelText"])]
    return out


def _entry_lines(x: dict, cond: str) -> list[str]:
    typ, hm = x["type"], _hm(x.get("time"))
    if typ == "prompt":
        return _prompt_lines(x, cond)
    if typ == "task":
        first = f"úloha {x['taskId']}" + (f" ({x['index']} z {x['total']})"
                                          if x.get("index") and x.get("total") else "")
        bits = [first, hm] + (["znova"] if x.get("again") else [])
        if cond == "A":
            if x.get("hintLevel"):
                bits.append(f"nápoveda {x['hintLevel']} z 4")
            bits += {"insert_scaffold": ["medzikrok"],
                     "harder": ["náročnejšia varianta"]}.get(x.get("adaptive"), [])
        head = "--- " + " · ".join(bits) + " "
        out = ["", head + "-" * max(3, 76 - len(head))]
        if cond == "A" and x.get("reason"):
            out.append(f"    výber úlohy: {x['reason']}")
        if x.get("statement"):
            out += _indent(x["statement"])
        if x.get("answer"):
            out.append(f"    (správna odpoveď: {x['answer']})")
        return out
    if typ == "activity":
        what = ACTIVITY_LABELS.get(x.get("kind"), "aktivita")
        head = (f"--- aktivita na obrazovkách · {what} · {x.get('activityId')} · "
                f"{hm} ")
        out = ["", head + "-" * max(3, 76 - len(head))]
        if x.get("title"):
            out.append(f"    {x['title']}")
        if x.get("question"):
            out += _indent(x["question"])
        return out
    if typ == "attempt":
        if x.get("rating") in RATING_TEXT:
            tail = "žiak označil: " + RATING_TEXT[x["rating"]]
        else:                                    # a record from before the three choices
            tail = "žiak označil: " + ("správne" if x.get("correct") else "nesprávne")
            if x.get("confidence") is not None:
                tail += f", istota {x['confidence']} %"
        if x.get("autoCorrect") is not None:
            tail += ("; kontrola aplikácie (žiak ju nevidí): "
                     + ("správne" if x["autoCorrect"] else "nesprávne"))
        if x.get("answer") is None:
            return ["", f"  · {hm}  odpoveď žiaka ({_pl(x.get('chars') or 0, 'znak', 'znaky', 'znakov')}"
                        f", text sa neukladá) — {tail}"]
        return ["", f"  · {hm}  odpoveď žiaka — {tail}:", *_indent(x["answer"] or "(prázdna)")]
    if typ == "task_skipped":
        return ["", f"  · {hm}  žiak úlohu preskočil"]
    if typ == "skipped_mastered":
        return ["", f"  · {hm}  úloha {x['taskId']} vynechaná, žiak ju už zvláda"
                    + (f" ({x['reason']})" if x.get("reason") else "")]
    if typ == "solution_view":
        on = x.get("currentTask")
        return ["", f"  · {hm}  učiteľ ukázal triede riešenie úlohy {x['taskId']}"
                    + (f" (žiak bol pri úlohe {on})" if on and on != x["taskId"] else "")]
    if typ == "solution_requested":
        return ["", f"  · {hm}  žiak si vypýtal riešenie"
                    + ("" if cond == "A" else " (uvidí ho na konci hodiny)")]
    if typ == "explanation":
        res = "prijaté, riešenie odomknuté" if x.get("accepted") else "neprijaté"
        out = ["", f"  · {hm}  vysvetlenie žiaka pred riešením — brána: {res}",
               *_indent(x.get("text") or "(prázdne)")]
        if x.get("feedback") and not x.get("accepted"):
            out.append(f"    brána odpovedala: {x['feedback']}")
        return out
    return []


def chat_text(doc: dict) -> str:
    """The pupil's file to read: who, the lessons, the interventions, then every
    lesson's timeline."""
    code, cls, school = doc["code"], doc.get("class") or {}, doc.get("school") or {}
    out = [
        "KONVERZÁCIE ŽIAKA S ASISTENTOM",
        "Všetky otázky žiaka asistentovi a všetky odpovede tak, ako ich žiak videl, zo všetkých",
        "hodín tejto triedy v tomto behu; kde odpoveď zmenil filter alebo strážca, aj pôvodný",
        "text modelu. Okolo nich úlohy, odpovede žiaka a vysvetlenia. Súbor sa prepisuje zo",
        f"záznamu hodín, poznámky rob v kópii. To isté pre program: {code}.json.",
        "",
        f"žiak:       {code}",
        f"škola:      {school.get('name')} · trieda {cls.get('label')}",
        f"beh:        {(doc.get('run') or {}).get('folder')}",
        f"zapísané:   {doc.get('writtenAt')}",
        f"spolu:      {_otazky(doc['prompts'])}, "
        f"{_pl(doc['replies'], 'odpoveď', 'odpovede', 'odpovedí')} asistenta",
        "",
        "HODINY",
    ]
    for i, lesson in enumerate(doc["lessons"], 1):
        topic = lesson["topic"] or {}
        out += [f"  {i}. {_span(lesson)}  {lesson['subject']} · {topic.get('id')} "
                f"{topic.get('title')} · {CONDITION_TEXT.get(lesson['condition'], lesson['condition'])}",
                f"     {_use_line(lesson)}"]
    out += ["", "ZÁSAHY OCHRANY (filter, strážca riešení, odmietnutie modelom)"]
    out += ([f"  #{x['n']}  {_hm(x['time'])}  {x['subject']}: " + "; ".join(x["notes"])
             for x in doc["interventions"]] or ["  žiadne"])
    for i, lesson in enumerate(doc["lessons"], 1):
        topic, cond = lesson["topic"] or {}, lesson["condition"]
        out += ["", _RULE, f"{i}. {str(lesson['subject']).upper()} · {topic.get('id')} "
                           f"{topic.get('title')}",
                f"   podmienka:  {CONDITION_TEXT.get(cond, cond)}",
                f"   hodina:     {_span(lesson)}",
                f"   priečinok:  {lesson['lessonFolder'] or '—'}"]
        if cond != "K":
            out.append(f"   model:      {', '.join(lesson['models']) or '—'}")
        out.append(f"   {_use_line(lesson)}")
        if lesson.get("tasksNote"):
            out.append(f"   zadania:    {lesson['tasksNote']}")
        out.append(_RULE)
        if not lesson["timeline"]:
            out += ["", "  (na tejto hodine žiak nemal úlohu ani otázku)"]
        for x in lesson["timeline"]:
            out += _entry_lines(x, cond)
    return "\n".join(out) + "\n"


def chats_index(base: dict, docs: list[dict]) -> str:
    """The class at a glance: one line per pupil, then every intervention."""
    cls, school = base.get("class") or {}, base.get("school") or {}
    out = [
        f"KONVERZÁCIE S ASISTENTOM · TRIEDA {cls.get('label')}",
        f"{school.get('name')} · beh {(base.get('run') or {}).get('folder')} · "
        f"zapísané {base.get('writtenAt')}",
        "Jeden súbor na žiaka: <kód>.txt na čítanie, <kód>.json pre program.",
        "",
        f"{'žiak':<14}{'otázky':>7}{'odpovede':>10}{'zásahy':>8}  hodiny: predmet podmienka otázky",
    ]
    for d in docs:
        lessons = " · ".join(f"{x['subject']} {x['condition']} {x['use']['prompts']}"
                             for x in d["lessons"])
        out.append(f"{d['code']:<14}{d['prompts']:>7}{d['replies']:>10}"
                   f"{len(d['interventions']):>8}  {lessons}")
    hits = [(d["code"], x) for d in docs for x in d["interventions"]]
    out += ["", f"spolu: {_pl(len(docs), 'žiak', 'žiaci', 'žiakov')}, "
                f"{_otazky(sum(d['prompts'] for d in docs))}, "
                f"{_pl(sum(d['replies'] for d in docs), 'odpoveď', 'odpovede', 'odpovedí')}, "
                f"zásahy ochrany: {len(hits)}"]
    if hits:
        out += ["", "ZÁSAHY OCHRANY"]
        out += [f"  {c}  #{x['n']}  {_day(x['time'])} {_hm(x['time'])}  {x['subject']}: "
                + "; ".join(x["notes"]) for c, x in hits]
    return "\n".join(out) + "\n"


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
        self._chats_done: set = set()          # per flush: conversation files already written
        self._journals: dict = {}              # path -> (stat, chat records by pupil, class records)
        self._tasks: dict = {}                 # (content version, topic) -> {task id: Task}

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
            self._entry, self._chats_done = {}, set()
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
        items = prompt_items(by, names)          # all pupils' prompts, whoever changed
        write_json(d / PROMPTS_JSON, prompts_doc(head, items))
        write_text(d / PROMPTS_TXT, prompts_text(head, items))
        try:
            chats = self._chats(row, by, class_records, who, names)
        except Exception as e:                     # the lesson's own files are written even so
            chats = None
            log("error", "RUNS: conversations not written", session=row["id"],
                error=f"{type(e).__name__}: {e}")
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
        return docs, dict(classRecords=class_records, prompts=len(items),
                          promptFiles=[PROMPTS_JSON, PROMPTS_TXT], chatsFolder=chats)

    # --- the conversations: CLASS_<label>/CHATS/ ------------------------------------------
    def _chats(self, row, by: dict, class_records: list, who, names: dict) -> str:
        """Rewrite the conversation files of these pupils (None: of everyone) and
        the class's index, from the journals of every lesson of the class in this
        run. Returns the folder, relative to RUNS."""
        store, content = self.ctx.store, self.ctx.content
        run = store.run(row["run_id"])
        d = self.class_dir(run, row["class_id"]) / CHATS_DIR
        d.mkdir(parents=True, exist_ok=True)
        lessons = []                             # (head, records by pupil, models, tasks, note)
        for srow in store.q("SELECT * FROM sessions WHERE run_id=? AND class_id=? "
                            "ORDER BY created_at", (row["run_id"], row["class_id"])):
            if srow["id"] == row["id"]:
                recs = {p: [e for e in evs if e.get("kind") in CHAT_KINDS]
                        for p, evs in by.items()}
                starts = [e for e in class_records if e.get("kind") == ev.SERVER_START]
            else:
                recs, starts = self._chat_journal(srow)
            if not any(recs.values()):
                continue
            head = self._head(srow, "lesson", store.part_folder(srow["id"], "lesson"))
            started = next((f"{x.get('provider')} {x.get('model') or ''}".strip()
                            for x in reversed(starts)), None)
            v = srow["content_version"]
            note = (f"z aktuálneho obsahu (verzia {content.version}); hodina bežala na verzii {v}"
                    if v and v != content.version else None)
            lessons.append((head, recs, started, self._lesson_tasks(srow["topic"]), note))
        pupils = {p for _, recs, *_ in lessons for p, evs in recs.items() if evs}
        if who is None:
            back = {code: p for p, code in names.items()}
            targets = pupils | {back.get(x.stem, x.stem) for x in d.glob("*.json")
                                if not x.name.startswith("_")}
        else:
            targets = {p for p in who if p and p != ev.CLASS}
        top = self._head(row, "lesson", "")
        base = dict(run=top["run"], school=top["school"], **{"class": top["class"]},
                    writtenAt=top["writtenAt"])
        docs = {}
        for p in pupils | targets:
            mine = []
            for head, recs, started, tasks, note in lessons:
                evs = recs.get(p) or []
                if evs:
                    models = sorted({e["model"] for e in evs if e.get("kind") == ev.ASSISTANT_REPLY
                                     and e.get("model")}) or ([started] if started else [])
                    mine.append(chat_lesson(head, evs, names.get(p) or p, tasks, models, note))
            docs[p] = chat_doc(names.get(p) or p, p, base, mine) if mine else None
        for p in targets:
            if (d, p) in self._chats_done:
                continue
            self._chats_done.add((d, p))
            name = names.get(p) or p
            if docs.get(p) is None:
                for f in (d / f"{name}.json", d / f"{name}.txt"):
                    if f.exists():
                        f.unlink()
            else:
                write_json(d / f"{name}.json", docs[p])
                write_text(d / f"{name}.txt", chat_text(docs[p]))
        write_text(d / CHATS_INDEX, chats_index(base, sorted(
            (x for x in docs.values() if x is not None), key=lambda x: str(x["code"]))))
        return d.relative_to(self.root).as_posix()

    def _chat_journal(self, srow) -> tuple[dict, list]:
        """Another lesson's records a conversation file needs, by pupil, and its
        server starts; parsed again only when the journal changed."""
        path = self.ctx.data_dir / "schools" / srow["school"] / f"events_{srow['id']}.jsonl"
        try:
            st = path.stat()
        except OSError:
            return {}, []
        sig = (st.st_mtime_ns, st.st_size)
        hit = self._journals.get(path)
        if hit is not None and hit[0] == sig:
            return hit[1], hit[2]
        recs: dict[str, list] = {}
        starts: list = []
        for r in read_jsonl(path):
            if r.get("session") != srow["id"]:
                continue
            p, k = r.get("pseudonym") or "", r.get("kind")
            if p == ev.CLASS:
                if k == ev.SERVER_START:
                    starts.append(r)
            elif p and p != "unset" and k in CHAT_KINDS:
                recs.setdefault(p, []).append(r)
        self._journals.pop(path, None)
        self._journals[path] = (sig, recs, starts)
        while len(self._journals) > JOURNALS_KEPT:
            self._journals.pop(next(iter(self._journals)))
        return recs, starts

    def _lesson_tasks(self, topic_id: str) -> dict:
        """The tasks of a topic's lesson, for their wording in the conversations."""
        key = (self.ctx.content.version, topic_id)
        if key not in self._tasks:
            topic = self.ctx.content.topics.get(topic_id)
            try:
                self._tasks[key] = ({t.id: t for t in topic.lesson().tasks}
                                    if topic is not None and topic.has_lesson else {})
            except Exception:                      # noqa: BLE001 -- the wording is optional
                self._tasks[key] = {}
        return self._tasks[key]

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

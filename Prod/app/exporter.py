"""exporter.py -- what leaves the server, the data check, deleting a pupil.

EXPORT (admin): one ZIP per choice of runs -- every production run (the
study, the default), every run, or one run (runs.py). For each run, its
folder exactly as in RUNS (one JSON file per pupil and part), and beside it
_ANALYSIS/ with what the analysis pipeline reads: the raw logs exactly as
written (answer 44), the issued codes, the list of signed consents (codes
only), the class sessions, the lesson measures (metrics.py), the scored tests
(results.py: scored.csv, pupils.csv, coding.csv for the two coders) and the
data check. Never a name: the application has none.

DATA CHECK: datacheck.py, the kit's same-afternoon check, on the logs of one
run or of one class session.

DELETION after a withdrawal request (answer 38): by code. Every record of the
pupil in every session of the school is deleted, and their files in RUNS;
the withdrawal marker stays (pseudonym and time), as in the kit.
"""
from __future__ import annotations

import csv
import io
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path

import datacheck
import linkage
import metrics
import results
from events import pseudonymise

from .web import HttpError


def school_dir(ctx, school: str) -> Path:
    return ctx.data_dir / "schools" / school


def run_files(ctx, run) -> list[Path]:
    """The raw logs of the class sessions of one run."""
    out: list[Path] = []
    for srow in ctx.store.sessions_of_run(run["id"]):
        d = school_dir(ctx, srow["school"])
        lf = d / f"events_{srow['id']}.jsonl"
        if lf.exists():
            out.append(lf)
        out += sorted(d.glob(f"odpovede_{srow['id']}_*.jsonl"))
    return out


def check_run(ctx, run) -> dict:
    files = run_files(ctx, run)
    if not files:
        return dict(ok=True, errors=[], warnings=[], notes=["zatiaľ žiadne záznamy"])
    rep = datacheck.Report()
    for f in files:
        if f.name.startswith("events_"):
            datacheck.check_lesson(f, rep)
        else:
            datacheck.check_test(f, rep)
    return dict(ok=rep.ok, errors=rep.errors, warnings=rep.warnings, notes=rep.notes)


def _csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    cols: list[str] = []
    for r in rows:
        cols += [k for k in r if k not in cols]
    w = csv.DictWriter(buf, fieldnames=cols or ["empty"])
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})
    return buf.getvalue()


def runs_for(ctx, which: str) -> list:
    rows = ctx.store.runs()
    if which == "prod":
        return [r for r in rows if r["kind"] == "prod"]
    if which == "all":
        return list(rows)
    try:
        r = ctx.store.run(int(which))
    except ValueError:
        r = None
    if r is None:
        raise HttpError(404, "Taký beh neexistuje.")
    return [r]


def export_zip(ctx, which: str = "prod") -> tuple[bytes, dict]:
    """which: 'prod' (every production run), 'all', or a run's id."""
    cfg, store = ctx.cfg, ctx.store
    runs = runs_for(ctx, which)
    for r in runs:                       # the files as they are this moment
        for srow in store.sessions_of_run(r["id"]):
            ctx.runs.touch_session(srow["id"])
    ctx.runs.flush()
    stats: dict = {"runs": {}}
    with tempfile.TemporaryDirectory() as tmp:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("CITAJ-MA.txt", _readme(ctx, runs))
            for r in runs:
                top = r["folder"]
                base = ctx.runs.root / top
                n = 0
                if base.is_dir():
                    for f in sorted(base.rglob("*")):
                        rel = f.relative_to(base).as_posix()
                        if f.is_file() and not f.name.startswith("."):
                            z.write(f, f"{top}/{rel}")
                            n += 1
                        elif f.is_dir() and not any(f.iterdir()):
                            z.writestr(f"{top}/{rel}/", "")       # the empty subject folders
                an = f"{top}/_ANALYSIS"
                logs = run_files(ctx, r)
                for f in logs:
                    z.write(f, f"{an}/{f.name}")
                classes = [k for k in cfg.classes.values() if k.school == r["school"]
                           and r["class_id"] in (None, k.id)]
                codes = []
                for k in classes:
                    codes += [x["code"] for x in store.codes_of(k.id, active_only=False)]
                    listed = store.paper_list(k.id)
                    if listed is not None:
                        z.writestr(f"{an}/suhlasy-{k.id}.txt",
                                   "".join(c + "\n" for c in sorted(listed)))
                z.writestr(f"{an}/kody.txt", "".join(c + "\n" for c in codes))
                z.writestr(f"{an}/triedy.csv", _csv([
                    dict(class_id=k.id, label=k.label, codes=len(store.codes_of(k.id)))
                    for k in classes]))
                sess = [dict(x) for x in store.sessions_of_run(r["id"])]
                for x in sess:
                    x["parts"] = ";".join(f"{p['part']}@{_iso(p['started_at'])}"
                                          for p in store.parts_of(x["id"]))
                    x["folders"] = ";".join(f["folder"] for f in store.part_folders_of(x["id"]))
                    x["created_at"], x["closed_at"] = _iso(x["created_at"]), _iso(x["closed_at"])
                    x["part_started_at"] = _iso(x["part_started_at"])
                    x.pop("deviation", None)
                z.writestr(f"{an}/hodiny.csv", _csv(sess))
                lesson_events = []
                for f in logs:
                    if f.name.startswith("events_"):
                        lesson_events += _read_jsonl(f)
                rows = metrics.compute(lesson_events)
                z.writestr(f"{an}/metriky-hodin.csv", _csv(rows))
                answers = [str(f) for f in logs if f.name.startswith("odpovede_")]
                summary = None
                if answers:
                    out = Path(tmp) / str(r["id"])
                    summary = results.run(answers, out)
                    for f in sorted(out.iterdir()):
                        z.write(f, f"{an}/vysledky/{f.name}")
                chk = check_run(ctx, r)
                z.writestr(f"{an}/kontrola.txt", _check_text(chk))
                stats["runs"][top] = dict(files=n, logs=len(logs), sessions=len(sess),
                                          lessonRows=len(rows), tests=summary,
                                          checkOk=chk["ok"])
        return buf.getvalue(), stats


def _readme(ctx, runs) -> str:
    return (
        "Export dát výskumu (bez mien)\n"
        "=============================\n"
        f"vytvorený: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"verzia aplikácie: {ctx.version}, verzia obsahu: {ctx.content.version}\n"
        f"behy: {', '.join(r['folder'] for r in runs) or 'žiadny'}\n\n"
        "Každý beh je priečinok ako v RUNS:\n"
        "  CLASS_<trieda>/<PREDMET>/<časť>_<dátum>_<čas>/<kód žiaka>.json\n"
        "      jeden žiak v jednej časti: všetky jeho záznamy a všetky ukazovatele\n"
        "  .../_PART.json      časť: trieda, časy, verzie, záznamy celej triedy\n"
        "  .../_PROMPTS.txt    hodina: všetky otázky žiakov asistentovi, aj tie, ktoré\n"
        "                      asistent nedostal, s tým, čo sa s nimi stalo (na čítanie\n"
        "                      a ručné hodnotenie); _PROMPTS.json to isté pre program\n"
        "  CLASS_<trieda>/CHATS/<kód žiaka>.txt\n"
        "      konverzácie žiaka s asistentom zo všetkých hodín triedy: kedy a na ktorej\n"
        "      hodine, každá otázka a odpoveď tak, ako ju žiak videl, pôvodný text modelu,\n"
        "      ak ho zmenil filter alebo strážca, zásahy ochrany navrchu; <kód>.json to isté\n"
        "      pre program; _INDEX.txt prehľad triedy\n"
        "  časti: LESSON_None|G|A (hodina bez AI, s generatívnou, s adaptívnou AI),\n"
        "         INTRODUCTION_ASSIGNMENT (vstupný test), END_LESSON_ASSIGNMENT (test\n"
        "         na konci hodiny), FINAL_ASSIGNMENT (záverečný test), QUESTIONNAIRE (D0)\n\n"
        "  _ANALYSIS/ (pre analytický skript):\n"
        "  events_<hodina>.jsonl            záznam hodiny (formát exercise-client)\n"
        "  odpovede_<hodina>_<test>.jsonl   odpovede v teste (formát runner.py)\n"
        "  kody.txt                         vydané kódy (bez mien)\n"
        "  suhlasy-<trieda>.txt             kódy s podpísaným súhlasom\n"
        "  triedy.csv, hodiny.csv           triedy a hodiny s časťami, časmi a priečinkami\n"
        "  metriky-hodin.csv                procesné ukazovatele (metrics.py)\n"
        "  vysledky/                        skórované testy (results.py); otvorené\n"
        "                                   odpovede čakajú na dvoch hodnotiteľov\n"
        "  kontrola.txt                     kontrola dát (datacheck.py)\n\n"
        "Pseudonym = sha256(soľ školy | kód)[:16]. Soľ v exporte nie je.\n")


def _check_text(chk: dict) -> str:
    lines = [f"  .            {n}" for n in chk["notes"]]
    lines += [f"  UPOZORNENIE  {w}" for w in chk["warnings"]]
    lines += [f"  CHYBA        {e}" for e in chk["errors"]]
    lines.append("")
    lines.append(("V PORIADKU" if chk["ok"] else "TREBA OPRAVIŤ")
                 + f" — chyby: {len(chk['errors'])}, upozornenia: {len(chk['warnings'])}")
    return "\n".join(lines) + "\n"


def _iso(t) -> str:
    """UTC with an explicit Z, like the logs' timestamps: never ambiguous."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else ""


def _read_jsonl(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def withdraw_code(ctx, raw: str) -> dict:
    """Delete every record of the pupil with this code, in every session of the
    school. The withdrawal markers stay. Returns counts, never the code."""
    try:
        code = linkage.verify(raw or "")
    except linkage.CodeError as e:
        raise HttpError(400, str(e))
    school = ctx.cfg.schools.get(code[:2])
    # the pseudonym is computed from the canonical code, as everywhere
    if school is None:
        raise HttpError(400, "Kód nie je zo žiadnej školy v konfigurácii.")
    p = pseudonymise(school.salt, code)
    touched = 0
    open_ids = set()
    for s in list(ctx.registry.open.values()):
        if s.school_id == school.id:
            open_ids.add(s.id)
            res = s.purge_pupil(p)
            touched += len(res)
    d = school_dir(ctx, school.id)
    removed = 0
    for f in sorted(d.glob("*.jsonl")) if d.is_dir() else []:
        if any(f.name.startswith(f"{k}_{sid}") for sid in open_ids
               for k in ("events", "odpovede")):
            continue
        recs = _read_jsonl(f)
        mine = [r for r in recs if r.get("pseudonym") == p]
        if not mine:
            continue
        marker = _marker(mine[-1], p)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(marker, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        removed += datacheck.purge_withdrawn(f)
        touched += 1
    ctx.store.forget_pupil(school.id, p)
    pupil_files = ctx.runs.forget_pupil(school.id, p)
    return dict(files=touched, removedRecords=removed, pupilFiles=pupil_files)


def _marker(last: dict, p: str) -> dict:
    now = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    if "ev" in last:            # a test log
        return dict(timestamp=now, ev="withdraw", pseudonym=p, session=last.get("session"),
                    bank=last.get("bank"), by="admin", t=time.time())
    return dict(timestamp=now, kind="consent_withdrawn", session=last.get("session"),
                pseudonym=p, condition=last.get("condition"), period=last.get("period"),
                by="admin")

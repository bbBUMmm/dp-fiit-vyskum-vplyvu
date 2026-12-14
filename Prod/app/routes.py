"""routes.py -- every endpoint, who may call it, and what it checks.

    /api/p/...   pupils      header X-Token (from /api/p/login)
    /api/t/...   staff       header X-Auth  (from /api/t/login): teacher, viewer, admin
    /api/a/...   admin       viewer may read, only admin may change
    /healthz     liveness for the container and the proxy

Roles (answer 15, 25, 34):
  * teacher -- own classes, own subjects: codes, class sessions, parts, the
    lesson dashboard and, if configuration allows, the metrics (answer 33);
  * viewer  -- the supervisor: sees everything, changes nothing;
  * admin   -- the researcher: everything, plus the consent lists, deleting
    a pupil's data, the test runs (runs.py), the export, the audit log.
Every change by staff goes into the audit log, with the address it came from.
"""
from __future__ import annotations

import secrets
import time

import consent as cs
import linkage
import qr

from . import auth, exporter, seb
from .sessions import formatted
from .web import HttpError, Response, Router


def build_router(ctx) -> Router:
    r = Router()
    reg, cfg, store, content = ctx.registry, ctx.cfg, ctx.store, ctx.content

    # ======================================================================
    # helpers
    # ======================================================================
    def staff(req, write: bool = False):
        tok = req.header("X-Auth")
        if not tok:
            raise HttpError(401, "Prihláste sa.")
        sub = store.token_get(auth.token_hash(tok))
        if not sub:
            raise HttpError(401, "Prihlásenie vypršalo. Prihláste sa znova.")
        user = cfg.users.get(sub.get("user"))
        if user is None:
            raise HttpError(401, "Tento účet už neexistuje.")
        if write and user.role == "viewer":
            raise HttpError(403, "Tento účet môže len prezerať.")
        return user

    def admin(req, write: bool = False):
        u = staff(req, write)
        if u.role == "admin" or (u.role == "viewer" and not write):
            return u
        raise HttpError(403, "Len pre výskumníka.")

    def can_view_class(u, cid: str) -> bool:
        return u.role in ("admin", "viewer") or cid in u.classes

    def can_teach(u, cid: str, subject: str) -> bool:
        return u.role == "admin" or (u.role == "teacher" and cid in u.classes
                                     and subject in u.subjects)

    def audit(u, action: str, target: str = "", req=None, **detail) -> None:
        store.audit(u.code if u else None, u.role if u else None, action, target, detail,
                    req.ip if req else "")

    def session_of(req, u, write: bool = False):
        s = reg.get(req.params["sid"])
        if u.role == "teacher" and not (s.class_id in u.classes and s.subject in u.subjects):
            raise HttpError(403, "Táto hodina nie je vašej triedy alebo vášho predmetu.")
        if write and u.role == "viewer":
            raise HttpError(403, "Tento účet môže len prezerať.")
        return s

    def lesson_of(s):
        if s.lesson is None:
            raise HttpError(409, "Táto hodina nemá cvičenia (téma má len testy).")
        return s.lesson

    def body(req) -> dict:
        return req.json()

    # ======================================================================
    # health
    # ======================================================================
    @r.get("/healthz")
    def health(req):
        store.one("SELECT 1")
        return {"ok": True, "version": ctx.version, "content": content.version,
                "db": store.version(), "openSessions": len(reg.open),
                "uptimeS": int(time.time() - ctx.started)}

    @r.get("/api/version")
    def version(req):
        return {"version": ctx.version, "content": content.version}

    # ======================================================================
    # pupils
    # ======================================================================
    def seb_required(req, s):
        """A session protected by Safe Exam Browser hears only SEB running its file."""
        if s.lockdown == "seb" and not s.seb_ok(req):
            raise HttpError(403, "Táto hodina beží len v aplikácii Safe Exam Browser. "
                                 "Otvor ju tlačidlom nižšie alebo zavolaj učiteľa.",
                            seb=True, sebUrl=s.seb_link(req), sebDownload=seb.SEB_DOWNLOAD)

    def pupil(req, enforce: bool = True):
        """The pupil of the request. `enforce`: a locked pupil (lockdown.py) gets 423
        -- everything that records work or shows new work is refused until the
        teacher unlocks; polling, consent and logout still answer."""
        s, p, device = reg.pupil(req.header("X-Token"))
        s.seen(p)
        seb_required(req, s)
        if enforce and s.guard.is_locked(p):
            raise locked(s, p)
        return s, p, device

    def locked(s, p) -> HttpError:
        return HttpError(423, "Si zamknutý/á. Zavolaj učiteľa, odomkne ťa.",
                         locked=True, guard=s.guard.view(p))

    def pupil_or_closed(req, enforce: bool = True):
        """For the pages' polling: a lesson that ended is a state, not an error."""
        try:
            return pupil(req, enforce)
        except HttpError as e:
            if e.extra.get("closed"):
                return None
            raise

    @r.post("/api/p/login")
    def p_login(req):
        ip = req.ip
        if not ctx.limiter.hit(f"pl:{ip}", 900, 600):
            raise HttpError(429, "Priveľa prihlásení z tejto siete. Počkaj chvíľu.")
        if ctx.limiter.blocked(f"pf:{ip}", 60, 600):
            raise HttpError(429, "Priveľa nesprávnych kódov. Počkaj pár minút a zavolaj učiteľa.")
        b = body(req)
        s = reg.by_join_code(str(b.get("joinCode") or ""))
        if s is None:
            ctx.limiter.hit(f"pf:{ip}", 60, 600)
            raise HttpError(400, "Hodina s takým kódom práve nebeží. Skontroluj kód hodiny "
                                 "na tabuli.", field="joinCode")
        if not s.school.allows(ip):
            raise HttpError(403, "Do tejto hodiny sa dá prihlásiť len zo školskej siete "
                                 "(zo školského počítača).")
        seb_required(req, s)
        try:
            code = s.check_code(str(b.get("code") or ""))
        except HttpError:
            ctx.limiter.hit(f"pf:{ip}", 60, 600)
            raise
        device = "".join(ch for ch in str(b.get("device") or "") if ch.isalnum())[:40]
        p, resumed = s.login(code, device, req.user_agent)
        tok = reg.issue_pupil_token(s, p, device)
        return {"token": tok, "resumed": resumed, "consent": s.consent_view(p),
                "state": s.pupil_state(p)}

    @r.post("/api/p/guard")
    def p_guard(req):
        """The page's heartbeat and what it noticed (lockdown.py). Answers the lock
        state; after the end of the session: released."""
        got = pupil_or_closed(req, enforce=False)
        if got is None:
            return {"released": True, "closed": True, "locked": False}
        s, p, _ = got
        out = s.guard.beat(p, body(req))
        out.update(released=not s.is_open, mode=s.lockdown, part=s.part)
        return out

    @r.get("/api/p/state")
    def p_state(req):
        got = pupil_or_closed(req, enforce=False)
        if got is None:
            return {"closed": True, "kind": "closed", "part": None}
        s, p, _ = got
        return s.pupil_state(p)

    @r.post("/api/p/consent")
    def p_consent(req):
        s, p, _ = pupil(req, enforce=False)
        choice = body(req).get("choice")
        if choice is None:
            return s.consent_view(p)
        try:
            return s.set_consent(p, choice)
        except cs.ConsentError as e:
            raise HttpError(e.status, str(e))

    @r.post("/api/p/logout")
    def p_logout(req):
        s, p, _ = pupil(req, enforce=False)
        s.logout(p)
        reg.drop_pupil_token(req.header("X-Token"))
        return {"ok": True}

    # --- the lesson ---------------------------------------------------------------------
    def in_lesson(s):
        if s.part != "lesson":
            raise HttpError(409, "Hodina práve nebeží (učiteľ spustil inú časť).",
                            part=s.part)

    @r.get("/api/p/lesson/config")
    def pl_config(req):
        s, p, _ = pupil(req, enforce=False)
        return dict(lesson_of(s).config(), part=s.part)

    @r.get("/api/p/lesson/pulse")
    def pl_pulse(req):
        got = pupil_or_closed(req, enforce=False)
        if got is None:
            return {"activity": None, "part": None, "closed": True}
        s, p, _ = got
        out = lesson_of(s).pulse(p) if s.lesson else {"activity": None}
        out.update(part=s.part, closed=not s.is_open)
        return out

    def lesson_post(name: str, method):
        def handler(req):
            s, p, _ = pupil(req)
            room = lesson_of(s)
            in_lesson(s)
            return method(room, p, body(req))
        r.add("POST", f"/api/p/lesson/{name}", handler)

    lesson_post("next", lambda room, p, b: room.next(p))
    lesson_post("event", lambda room, p, b: room.event(p, b))
    lesson_post("attempt", lambda room, p, b: room.attempt(p, b))
    lesson_post("skip", lambda room, p, b: room.skip(p, b))
    lesson_post("activity/respond", lambda room, p, b: room.activity_respond(p, b))
    lesson_post("activity/engage", lambda room, p, b: room.activity_engage(p, b))

    @r.post("/api/p/lesson/ask")
    def pl_ask(req):
        # every prompt is written (lesson.py `ask`), also a locked pupil's, which
        # is refused only after that; a prompt the page delivers late after a
        # network outage is written and never answered, locked or not
        s, p, _ = pupil(req, enforce=False)
        room, b = lesson_of(s), body(req)
        if not b.get("undelivered") and s.guard.is_locked(p):
            room.unanswered(p, b, "locked")
            raise locked(s, p)
        return room.ask(p, b, lesson_running=(s.part == "lesson"))

    @r.post("/api/p/lesson/telemetry")
    def pl_telemetry(req):
        # counters may arrive just after the teacher switched parts (page leave)
        s, p, _ = pupil(req, enforce=False)
        return lesson_of(s).telemetry(p, body(req))

    @r.get("/api/p/lesson/solution")
    def pl_solution(req):
        """The worked solution the teacher shows the class right now, if any."""
        s, p, _ = pupil(req)
        if s.part != "lesson":
            return {"solution": None}
        return lesson_of(s).solution_for(p)

    @r.get("/api/p/lesson/activity")
    def pl_activity(req):
        s, p, _ = pupil(req)
        room = lesson_of(s)
        if s.part != "lesson":
            return {"activity": None}
        return room.activity(p)

    # --- the tests ------------------------------------------------------------------------
    def test_of(s, b: dict | None = None):
        if not s.part or s.part == "lesson":
            raise HttpError(409, "Test práve nebeží.", part=s.part)
        if b is not None and b.get("part") and b.get("part") != s.part:
            raise HttpError(409, "Učiteľ spustil inú časť.", part=s.part)
        return s.test_room(s.part)

    @r.get("/api/p/test/info")
    def pt_info(req):
        s, p, _ = pupil(req, enforce=False)
        return dict(test_of(s).info(), part=s.part)

    @r.post("/api/p/test/start")
    def pt_start(req):
        s, p, device = pupil(req)
        b = body(req)
        room = test_of(s, b)
        out = room.start(p, device)
        out.update(part=s.part, consent=s.consent_view(p))
        return out

    @r.post("/api/p/test/item")
    def pt_item(req):
        s, p, device = pupil(req)
        b = body(req)
        return test_of(s, b).item(p, device)

    @r.post("/api/p/test/answer")
    def pt_answer(req):
        s, p, device = pupil(req)
        b = body(req)
        return test_of(s, b).answer(p, device, b)

    @r.post("/api/p/test/ping")
    def pt_ping(req):
        got = pupil_or_closed(req, enforce=False)
        if got is None:
            return {"ok": True, "part": None, "changed": True, "closed": True}
        s, p, device = got
        b = body(req)
        if not s.part or s.part == "lesson" or (b.get("part") and b["part"] != s.part):
            return {"ok": True, "part": s.part, "changed": True}
        s.test_room(s.part).ping(p, device)
        return {"ok": True, "part": s.part, "changed": False}

    # ======================================================================
    # staff: login and what they may see
    # ======================================================================
    @r.post("/api/t/login")
    def t_login(req):
        ip = req.ip
        if not ctx.limiter.hit(f"tl:{ip}", 60, 900):
            raise HttpError(429, "Priveľa pokusov o prihlásenie. Skúste o niekoľko minút.")
        b = body(req)
        code = str(b.get("code") or "").strip().upper()[:40]
        pw = str(b.get("password") or "")[:200]
        if ctx.limiter.blocked(f"tf:{code}", 10, 900):
            raise HttpError(429, "Priveľa neúspešných pokusov pre tento kód. Skúste o 15 minút.")
        u = cfg.users.get(code)
        if u is None:
            auth.dummy_verify(pw)
            ok = False
        else:
            ok = auth.verify_password(pw, u.password_hash)
        if not ok:
            ctx.limiter.hit(f"tf:{code}", 10, 900)
            store.audit(code or None, None, "login_failed", "", {}, ip)
            raise HttpError(401, "Nesprávny kód alebo heslo.")
        ctx.limiter.reset(f"tf:{code}")
        tok = auth.new_token()
        store.token_put(auth.token_hash(tok), {"user": u.code}, cfg.token_hours)
        audit(u, "login", req=req)
        return {"token": tok, "user": u.public()}

    @r.post("/api/t/logout")
    def t_logout(req):
        u = staff(req)
        store.token_drop(auth.token_hash(req.header("X-Auth")))
        audit(u, "logout", req=req)
        return {"ok": True}

    def school_runs(school_id, tid: str) -> bool:
        sch = cfg.schools.get(school_id) if school_id else None
        return sch is None or sch.runs_topic(tid)

    def topics_for(u) -> list[dict]:
        # a teacher sees the topics of their subjects that their school runs
        # ([[schools]] topics in config.toml); the admin and the viewer see all
        out = []
        for t in content.topics.values():
            if u.role in ("admin", "viewer") or (t.subject in u.subjects
                                                 and school_runs(u.school, t.id)):
                out.append(dict(id=t.id, subject=t.subject, title=t.title,
                                hasLesson=t.has_lesson, forms=t.forms,
                                parts=content.parts_for(t, admin=(u.role == "admin"))))
        return out

    @r.get("/api/t/me")
    def t_me(req):
        u = staff(req)
        return {"user": u.public(),
                "can": {"write": u.role != "viewer", "admin": u.role == "admin",
                        "viewer": u.role == "viewer",
                        "metrics": u.role in ("admin", "viewer")
                        or cfg.metrics_visible_to_teachers,
                        "qr": cfg.show_qr},
                "topics": topics_for(u),
                "publicUrl": cfg.public_url, "version": ctx.version,
                "contentVersion": content.version}

    def class_row(u, cid: str) -> dict:
        k = cfg.classes[cid]
        sch = cfg.schools[k.school]
        open_s = [s.summary() for s in reg.open.values() if s.class_id == cid
                  and (u.role != "teacher" or s.subject in u.subjects)]
        recent = [dict(id=x["id"], topicId=x["topic"], subject=x["subject"],
                       condition=x["condition"], createdAt=x["created_at"],
                       closedAt=x["closed_at"], createdBy=x["created_by"])
                  for x in store.sessions_of(cid, 20)
                  if u.role != "teacher" or x["subject"] in u.subjects]
        # the run a new lesson of this class goes to now: its delayed tests due
        target = ctx.runs.target(k)
        rid = target["id"] if target is not None else None
        # the topics a new lesson of this class may have: the school's topics
        # (and, for a teacher, of their subjects)
        topics = [t.id for t in content.topics.values() if sch.runs_topic(t.id)
                  and (u.role != "teacher" or t.subject in u.subjects)]
        due = []
        for t in content.topics.values():
            if rid is None or t.id not in topics:
                continue
            t3 = store.first_part_time(cid, t.forms["T3"], rid)
            t4 = store.first_part_time(cid, t.forms["T4"], rid)
            if t3 and not t4:
                due.append(dict(topicId=t.id, form=t.forms["T4"], t3At=t3,
                                dueAt=t3 + 21 * 86400))
        return dict(id=cid, label=k.label, school=sch.id, schoolName=sch.name,
                    codes=len(store.codes_of(cid)), open=open_s, recent=recent, t4Due=due,
                    topics=topics,
                    testRun=bool(target is not None and target["kind"] == "test"))

    @r.get("/api/t/classes")
    def t_classes(req):
        u = staff(req)
        ids = [c for c in cfg.classes if can_view_class(u, c)]
        return {"classes": [class_row(u, c) for c in ids]}

    # --- codes (answer 24) ------------------------------------------------------------------
    def class_for(req, u, write: bool):
        cid = req.params["cid"]
        if cid not in cfg.classes:
            raise HttpError(404, "Trieda neexistuje.")
        if not can_view_class(u, cid):
            raise HttpError(403, "Toto nie je vaša trieda.")
        if write and u.role == "viewer":
            raise HttpError(403, "Tento účet môže len prezerať.")
        return cfg.classes[cid]

    @r.get("/api/t/classes/{cid}/codes")
    def t_codes(req):
        u = staff(req)
        k = class_for(req, u, False)
        sch = cfg.schools[k.school]
        return {"classId": k.id, "label": k.label, "school": sch.id, "schoolName": sch.name,
                "codes": [dict(code=x["code"], createdAt=x["created_at"])
                          for x in store.codes_of(k.id)]}

    @r.post("/api/t/classes/{cid}/codes")
    def t_codes_new(req):
        u = staff(req, write=True)
        k = class_for(req, u, True)
        try:
            n = int(body(req).get("count") or 0)
        except (TypeError, ValueError):
            n = 0
        if not 1 <= n <= 60:
            raise HttpError(400, "Počet kódov musí byť 1 až 60.")
        existing = store.all_codes()
        new: list[str] = []
        while len(new) < n:
            # seeded from the operating system's randomness, not from the clock
            for c in linkage.issue(k.school, n * 2, seed=secrets.randbits(128)):
                if c not in existing and c not in new:
                    new.append(c)
                if len(new) == n:
                    break
        store.add_codes(k.school, k.id, new, u.code)
        audit(u, "codes_issued", k.id, req, count=n)
        return {"codes": new}

    # --- class sessions ---------------------------------------------------------------------
    @r.post("/api/t/sessions")
    def t_session_new(req):
        u = staff(req, write=True)
        b = body(req)
        cid = str(b.get("classId") or "")
        tid = str(b.get("topic") or "")
        if cid not in cfg.classes:
            raise HttpError(400, "Vyberte triedu.")
        if tid not in content.topics:
            raise HttpError(400, "Vyberte tému.")
        topic = content.topics[tid]
        if not can_teach(u, cid, topic.subject):
            raise HttpError(403, "Hodinu z tohto predmetu v tejto triede vytvoriť nemôžete.")
        if not cfg.school_of_class(cid).runs_topic(tid):
            raise HttpError(403, "Táto téma nie je pre školu tejto triedy pripravená.")
        if not store.codes_of(cid):
            raise HttpError(409, "Trieda ešte nemá kódy žiakov. Najprv ich vytvorte a vytlačte.")
        # the teacher picks the way of teaching when starting the lesson; it is
        # stored with the session and written into every record of the lesson
        cond = None
        if topic.has_lesson:
            cond = b.get("condition")
            if cond not in ("K", "G", "A"):
                raise HttpError(400, "Vyberte spôsob hodiny: bez AI (K), s chatbotom (G) "
                                     "alebo s asistentom (A).")
        # and how the pupils' screens are locked (lockdown.py): in any browser, only
        # in Safe Exam Browser (school computers with SEB installed), or not at all
        lock = b.get("lockdown") or "browser"
        s = reg.create(cid, tid, cond, u.code, lockdown=lock)
        audit(u, "session_created", s.id, req, classId=cid, topic=tid, condition=cond,
              lockdown=lock)
        return s.overview(admin=(u.role == "admin"))

    @r.get("/api/t/sessions/{sid}")
    def t_session(req):
        u = staff(req)
        sid = req.params["sid"]
        if sid in reg.open:
            return session_of(req, u).overview(admin=(u.role == "admin"))
        row = store.session(sid)
        if row is None:
            raise HttpError(404, "Hodina neexistuje.")
        if u.role == "teacher" and not (row["class_id"] in u.classes
                                         and row["subject"] in u.subjects):
            raise HttpError(403, "Táto hodina nie je vašej triedy alebo vášho predmetu.")
        run = store.run(row["run_id"])
        return {"session": dict(id=row["id"], classId=row["class_id"],
                                className=cfg.classes[row["class_id"]].label
                                if row["class_id"] in cfg.classes else row["class_id"],
                                topicId=row["topic"], subject=row["subject"],
                                condition=row["condition"], createdAt=row["created_at"],
                                closedAt=row["closed_at"], joinCode=None,
                                run=dict(id=run["id"], kind=run["kind"], folder=run["folder"])
                                if run else None),
                "closed": True,
                "parts": [dict(part=p["part"], startedAt=p["started_at"],
                               stoppedAt=p["stopped_at"]) for p in store.parts_of(sid)],
                "check": store.check_of(sid)}

    @r.post("/api/t/sessions/{sid}/part")
    def t_part(req):
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        b = body(req)
        part = b.get("part") or None
        if part and str(part).startswith("BANK:") and u.role != "admin":
            raise HttpError(403, "Pôvodné nástroje spúšťa len výskumník.")
        warning = s.t4_warning(part) if part else None
        if warning and not b.get("confirm"):
            # not an error: nothing changed, the teacher is asked to confirm
            return {"needConfirm": True, "warning": warning}
        s.set_part(part, u.code, admin=(u.role == "admin"))
        audit(u, "part", s.id, req, part=part, warning=warning)
        return s.overview(admin=(u.role == "admin"))

    @r.post("/api/t/sessions/{sid}/close")
    def t_close(req):
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        out = reg.close(s.id, u.code)
        audit(u, "session_closed", s.id, req, checkOk=out.get("ok"))
        return out

    @r.post("/api/t/sessions/{sid}/unlock")
    def t_unlock(req):
        """Let locked pupils back: `ids` (from the overview) or `all`."""
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        b = body(req)
        if b.get("all") is True:
            ids = None
        else:
            ids = [str(x)[:10] for x in (b.get("ids") or []) if isinstance(x, str)]
            if not ids:
                raise HttpError(400, "Vyberte žiaka, ktorého chcete odomknúť.")
        n = s.guard.unlock(ids, u.code)
        audit(u, "pupils_unlocked", s.id, req, count=n, all=ids is None)
        return {"unlocked": n, "guard": s.guard.overview()}

    # ======================================================================
    # Safe Exam Browser: the session's configuration file and the quit page
    # ======================================================================
    @r.get("/seb/{name}")
    def seb_file(req):
        name = req.params["name"]
        if name == "koniec":
            # SEB quits when it loads this address (quitURL); an ordinary browser shows it
            return Response.text(SEB_QUIT_PAGE, "text/html; charset=utf-8")
        if not name.endswith(".seb"):
            raise HttpError(404, "nenájdené")
        s = reg.by_join_code(name[:-4])
        if s is None or s.lockdown != "seb":
            raise HttpError(404, "Hodina s takým kódom práve nebeží v Safe Exam Browseri.")
        try:
            data = seb.file_bytes(s.seb_settings(req.origin))
        except ValueError:
            raise HttpError(400, "Adresa servera sa nedá použiť pre Safe Exam Browser.")
        return Response.file_bytes(data, "application/seb", f"hodina-{s.join_code}.seb")

    @r.get("/api/t/sessions/{sid}/check")
    def t_check(req):
        u = staff(req)
        sid = req.params["sid"]
        if sid in reg.open:
            return session_of(req, u).run_check()
        row = store.session(sid)
        if row is None:
            raise HttpError(404, "Hodina neexistuje.")
        if u.role == "teacher" and row["class_id"] not in u.classes:
            raise HttpError(403, "Toto nie je vaša trieda.")
        return store.check_of(sid) or {}

    # --- the lesson dashboard (the kit's teacher panel) ----------------------------------------
    @r.get("/api/t/sessions/{sid}/library")
    def t_library(req):
        u = staff(req)
        return lesson_of(session_of(req, u)).library()

    @r.post("/api/t/sessions/{sid}/phase")
    def t_phase(req):
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        out = lesson_of(s).set_phase(str(body(req).get("phase") or ""))
        return out

    @r.post("/api/t/sessions/{sid}/task/release")
    def t_task_release(req):
        """{taskId}: launch one of the lesson's mandatory tasks (U1-U8). Only while
        the lesson runs: launched during a test, it would greet the pupils as
        they enter the lesson, before the teacher said a word."""
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        room = lesson_of(s)
        if s.part != "lesson":
            raise HttpError(409, "Povinnú úlohu spustíte, keď beží časť Hodina.")
        tid = str(body(req).get("taskId") or "")
        out = room.release_task(tid)
        if not out.get("already"):
            audit(u, "task_released", s.id, req, taskId=tid)
        return out

    @r.post("/api/t/sessions/{sid}/solution/show")
    def t_solution_show(req):
        """{taskId}: show the worked solution of a launched mandatory task to the
        whole class (the same in K, G and A). Only while the lesson runs."""
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        room = lesson_of(s)
        if s.part != "lesson":
            raise HttpError(409, "Riešenie ukážete, keď beží časť Hodina.")
        tid = str(body(req).get("taskId") or "")
        out = room.show_solution(tid)
        if not out.get("already"):
            audit(u, "solution_shown", s.id, req, taskId=tid)
        return out

    @r.post("/api/t/sessions/{sid}/solution/hide")
    def t_solution_hide(req):
        u = staff(req, write=True)
        return lesson_of(session_of(req, u, write=True)).hide_solution()

    @r.post("/api/t/sessions/{sid}/activity/start")
    def t_act_start(req):
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        return lesson_of(s).start_activity(str(body(req).get("id") or ""))

    @r.post("/api/t/sessions/{sid}/activity/reveal")
    def t_act_reveal(req):
        u = staff(req, write=True)
        return lesson_of(session_of(req, u, write=True)).reveal()

    @r.post("/api/t/sessions/{sid}/activity/close")
    def t_act_close(req):
        u = staff(req, write=True)
        return lesson_of(session_of(req, u, write=True)).close_activity()

    @r.post("/api/t/sessions/{sid}/activity/create")
    def t_act_create(req):
        u = staff(req, write=True)
        s = session_of(req, u, write=True)
        room = lesson_of(s)
        b = body(req)
        d = b.get("definition")
        if not isinstance(d, dict):
            raise HttpError(400, "Chýba definícia aktivity.")
        d = dict(d)
        save = bool(b.get("save"))
        if save:
            d["id"] = "SK-" + secrets.token_hex(3).upper()
        out = room.create_activity(d, bool(b.get("start")))
        if save:
            # the school's library: later use (answer 5, 41)
            store.save_activity(s.school_id, s.subject, dict(out["activity"], pack="skola"),
                                u.code)
        audit(u, "activity_created", s.id, req, activity=out["activity"]["id"], saved=save)
        return out

    def metrics_allowed(u):
        if u.role == "teacher" and not cfg.metrics_visible_to_teachers:
            raise HttpError(403, "Výskumné metriky sú počas zberu pre učiteľov vypnuté.")

    @r.get("/api/t/sessions/{sid}/metrics")
    def t_metrics(req):
        u = staff(req)
        metrics_allowed(u)
        s = session_of(req, u)
        rows = lesson_of(s).metrics_rows()
        import metrics as m
        audit(u, "metrics_viewed", s.id, req)
        return {"rows": rows, "summary": m.summary(rows)}

    @r.get("/api/t/sessions/{sid}/metrics.csv")
    def t_metrics_csv(req):
        u = staff(req)
        metrics_allowed(u)
        s = session_of(req, u)
        audit(u, "metrics_exported", s.id, req)
        return Response.text("﻿" + lesson_of(s).metrics_csv(), "text/csv; charset=utf-8",
                             filename=f"metriky-{s.id}.csv")

    # --- topics: preview and the teacher's script ------------------------------------------------
    def topic_for(req, u):
        tid = req.params["tid"]
        t = content.topics.get(tid)
        if t is None:
            raise HttpError(404, "Téma neexistuje.")
        if u.role == "teacher" and t.subject not in u.subjects:
            raise HttpError(403, "Táto téma nie je z vášho predmetu.")
        if u.role == "teacher" and not school_runs(u.school, t.id):
            raise HttpError(403, "Táto téma nie je pre vašu školu pripravená.")
        return t

    @r.get("/api/t/topics/{tid}/lesson")
    def t_topic_lesson(req):
        u = staff(req)
        t = topic_for(req, u)
        out = dict(id=t.id, title=t.title, subject=t.subject, hasLesson=t.has_lesson,
                   hasLecture=t.lecture_file is not None, tasks=[], activities=[])
        if t.has_lesson:
            lesson = t.lesson()
            side = {x.scaffold_for for x in lesson.tasks if x.scaffold_for} | \
                   {x.harder_variant for x in lesson.tasks if x.harder_variant}
            for task in lesson.tasks:
                kind = "main"
                if task.id in {x.scaffold_for for x in lesson.tasks if x.scaffold_for}:
                    kind = "scaffold"
                elif task.id in side:
                    kind = "harder"
                out["tasks"].append(dict(id=task.id, kind=kind, prompt=task.prompt,
                                         skill=lesson.skill_labels.get(task.skill, task.skill),
                                         answer=task.answer, solution=task.solution))
            out["status"] = lesson.status
        for pk in t.packs:
            for a in content.packs[pk]["activities"]:
                out["activities"].append(dict(id=a["id"], type=a["type"], title=a["title"],
                                              phase=a.get("phase"), note=a.get("note")))
        return out

    @r.get("/api/t/topics/{tid}/lecture")
    def t_topic_lecture(req):
        u = staff(req)
        t = topic_for(req, u)
        return Response.text(content.lecture(t) or "Text výkladu pre túto tému zatiaľ nie je.")

    @r.get("/api/t/qr.svg")
    def t_qr(req):
        staff(req)
        if not cfg.show_qr:
            raise HttpError(404, "QR kód je vypnutý (žiaci pracujú len na školských počítačoch).")
        text = (req.query.get("text") or "")[:200]
        if not text:
            raise HttpError(400, "chýba text")
        return Response(qr.svg(text).encode("utf-8"), 200, "image/svg+xml; charset=utf-8")

    # ======================================================================
    # admin (the viewer may read)
    # ======================================================================
    @r.get("/api/a/overview")
    def a_overview(req):
        u = admin(req)
        a = cfg.assistant
        return {
            "app": dict(version=ctx.version, content=content.version, db=store.version(),
                        uptimeS=int(time.time() - ctx.started), openSessions=len(reg.open),
                        publicUrl=cfg.public_url,
                        metricsVisibleToTeachers=cfg.metrics_visible_to_teachers,
                        logAnswerText=cfg.log_answer_text, showQr=cfg.show_qr),
            "assistant": dict(provider=a.provider, model=a.model, baseUrl=a.base_url,
                              keySet=bool(a.api_key), **ctx.budget.status(),
                              usage=ctx.budget.report()),
            "schools": [dict(id=s.id, name=s.name, networks=[str(n) for n in s.networks],
                             topics=s.topics)
                        for s in cfg.schools.values()],
            "classes": [dict(id=k.id, school=k.school, label=k.label,
                             roster=k.roster is not None, codes=len(store.codes_of(k.id)),
                             paperList=store.paper_list(k.id) is not None)
                        for k in cfg.classes.values()],
            "users": [x.public() for x in cfg.users.values()],
            "topics": [dict(id=t.id, subject=t.subject, title=t.title, hasLesson=t.has_lesson,
                            forms=t.forms) for t in content.topics.values()],
            "you": u.public()}

    @r.get("/api/a/sessions")
    def a_sessions(req):
        admin(req)
        folders = {x["id"]: x["folder"] for x in store.runs()}
        out = []
        for x in store.all_sessions(500):
            chk = store.check_of(x["id"])
            out.append(dict(id=x["id"], school=x["school"], classId=x["class_id"],
                            topicId=x["topic"], subject=x["subject"], condition=x["condition"],
                            period=x["period"], createdAt=x["created_at"],
                            createdBy=x["created_by"], closedAt=x["closed_at"],
                            part=x["part"], run=folders.get(x["run_id"]),
                            checkOk=None if chk is None else chk["ok"]))
        return {"sessions": out}

    @r.get("/api/a/audit")
    def a_audit(req):
        admin(req)
        try:
            n = max(1, min(1000, int(req.query.get("limit") or 200)))
        except ValueError:
            n = 200
        return {"audit": store.audit_list(n)}

    # --- RUNS: the production runs and the test runs (runs.py) ----------------------------
    @r.get("/api/a/runs")
    def a_runs(req):
        admin(req)
        counts = store.run_sessions()
        return {"root": str(ctx.runs.root),
                "runs": [ctx.runs.describe(x, counts.get(x["id"], 0))
                         for x in reversed(store.runs())],
                "schools": [dict(id=s.id, name=s.name,
                                 classes=[dict(id=k.id, label=k.label)
                                          for k in cfg.classes.values() if k.school == s.id])
                            for s in cfg.schools.values()]}

    @r.post("/api/a/test-run")
    def a_test_run(req):
        """{school, classId?, on}: switch the test run of a school on or off."""
        u = admin(req, write=True)
        b = body(req)
        school = str(b.get("school") or "").upper()
        if b.get("on", True):
            cid = str(b.get("classId") or "") or None
            run = ctx.runs.start_test(school, cid, u.code)
            audit(u, "test_run_on", run["folder"], req, school=school, classId=cid)
        else:
            run = ctx.runs.stop_test(school, u.code)
            audit(u, "test_run_off", run["folder"], req, school=school)
        return {"run": ctx.runs.describe(run)}

    @r.get("/api/a/check")
    def a_check(req):
        u = admin(req)
        audit(u, "data_checked", "", req)
        return {"runs": [dict(folder=x["folder"], kind=x["kind"], school=x["school"],
                              **exporter.check_run(ctx, x)) for x in reversed(store.runs())]}

    @r.get("/api/a/export.zip")
    def a_export(req):
        """?run=prod (default: every production run), ?run=all, or ?run=<id>."""
        u = admin(req, write=True)
        which = (req.query.get("run") or "prod").strip()
        data, stats = exporter.export_zip(ctx, which)
        audit(u, "exported", which, req, bytes=len(data), runs=stats["runs"])
        name = "vyskum" if which == "prod" else ("vyskum-vsetko" if which == "all"
                                                 else f"beh-{which}")
        return Response.file_bytes(data, "application/zip",
                                   f"{name}-{time.strftime('%Y%m%d-%H%M')}.zip")

    @r.post("/api/a/withdraw")
    def a_withdraw(req):
        u = admin(req, write=True)
        out = exporter.withdraw_code(ctx, str(body(req).get("code") or ""))
        # the code itself is not written to the audit log
        audit(u, "pupil_data_deleted", "", req, **out)
        return out

    @r.get("/api/a/classes/{cid}/consent")
    def a_consent(req):
        admin(req)
        cid = req.params["cid"]
        if cid not in cfg.classes:
            raise HttpError(404, "Trieda neexistuje.")
        listed = store.paper_list(cid)
        return {"classId": cid, "enabled": listed is not None,
                "codes": sorted(listed or [])}

    @r.post("/api/a/classes/{cid}/consent")
    def a_consent_set(req):
        u = admin(req, write=True)
        cid = req.params["cid"]
        if cid not in cfg.classes:
            raise HttpError(404, "Trieda neexistuje.")
        k = cfg.classes[cid]
        b = body(req)
        raw = b.get("codes") or []
        if isinstance(raw, str):
            raw = raw.replace(",", "\n").splitlines()
        if not isinstance(raw, list):
            raise HttpError(400, "Kódy musia byť zoznam.")
        class_codes = {x["code"] for x in store.codes_of(cid, active_only=False)}
        codes, bad = [], []
        for line in raw:
            line = str(line).split("#", 1)[0].strip()
            if not line:
                continue
            try:
                c = formatted(linkage.verify(line, k.school))
            except linkage.CodeError:
                bad.append(line)
                continue
            if c not in class_codes:
                bad.append(line)
                continue
            codes.append(c)
        if bad:
            raise HttpError(400, "Tieto kódy nie sú platné kódy tejto triedy: "
                            + ", ".join(bad[:20]), bad=bad)
        enabled = bool(b.get("enabled", True))
        store.set_paper_list(cid, enabled, sorted(set(codes)), u.code)
        for s in reg.open.values():
            if s.class_id == cid:
                s.refresh_paper()
        audit(u, "consent_list_set", cid, req, enabled=enabled, count=len(set(codes)))
        return {"classId": cid, "enabled": enabled, "count": len(set(codes))}

    @r.get("/api/a/print/{form}")
    def a_print(req):
        admin(req)
        fid = req.params["form"]
        if fid not in content.catalog:
            raise HttpError(404, "Neznámy test.")
        return Response.text(content.paper_sheet(fid), filename=f"{fid}.txt")

    return r


SEB_QUIT_PAGE = """<!doctype html>
<html lang="sk"><head><meta charset="utf-8"><title>Hodina skončila</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="/style.css"></head>
<body><main class="center-page"><h1>Hodina skončila</h1>
<p>Ďakujeme. Safe Exam Browser sa teraz zatvorí.</p></main></body></html>
"""

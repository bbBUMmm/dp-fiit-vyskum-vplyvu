"""The lesson's mandatory tasks (U1-U8) are launched by the teacher, and the
assistant helps with the live activities (the teacher's short tasks) too.

* Until the teacher launches a task, no pupil is handed it: the page shows that
  the lesson goes on (lesson.py `next` answers `waiting`) and fetches the task by
  itself once the pulse says more are launched. Waiting writes nothing.
* The launch is a class record (task_released) with what is still not launched;
  the dashboard lists the tasks apart ("Mandatory úlohy"); the data check says
  how many were launched and warns about the rest.
* In G and A a pupil may ask the assistant about the activity on the screen: a
  conversation of its own per showing, records with the activity instead of a
  task; in K the endpoint refuses, as for a task.
"""
from __future__ import annotations

import json
import unittest

import support  # noqa: F401  (puts Prod and app/core on the path)
from support import release_all

import datacheck                                      # noqa: E402  (app/core)
import events as ev                                   # noqa: E402
from app import runs as rn                            # noqa: E402
from app.lesson import ACTIVITY_REF_MIN               # noqa: E402
from test_app import Base, Recorder, lines            # noqa: E402

MAINS = ["U1", "U2", "U3", "U4", "U5", "U6", "U7", "U8"]
WAIT_KINDS = {"task_shown", "adaptive_decision"}


class Mandatory(Base):
    def setUp(self):
        super().setUp()
        self.c = self.codes(n=4)

    def start(self, topic="I1", condition="A", release=()):
        """A lesson whose part runs; the teacher has launched `release` only."""
        self.s = self.session(topic=topic, condition=condition)
        self.sid = self.s["id"]
        self.part(self.sid, "lesson", release=False)
        for tid in release:
            self.launch(tid)
        self.log = self.school_dir() / f"events_{self.sid}.jsonl"
        return self.room(self.sid).lesson

    def launch(self, tid, staff=None, status=200):
        r = (staff or self.t).post(f"/api/t/sessions/{self.sid}/task/release", {"taskId": tid})
        self.assertEqual(r.status, status, r.text)
        return r.json

    def recs(self, kind=None, who=None):
        out = lines(self.log)
        if kind:
            out = [x for x in out if x["kind"] == kind]
        if who:
            out = [x for x in out if x.get("pseudonym") == who]
        return out

    def me(self, i=0):
        return self.room(self.sid).pseudonym(self.c[i])

    def mandatory(self):
        return self.t.get(f"/api/t/sessions/{self.sid}").json["lesson"]["mandatory"]

    def walk(self, p, how="skip"):
        """Take tasks until the page waits or is done; the ids handed out."""
        seen = []
        for _ in range(40):
            t = p.post("/api/p/lesson/next").json
            if t.get("waiting") or t["done"]:
                return seen, t
            seen.append(t["taskId"])
            if how == "skip":
                p.post("/api/p/lesson/skip", {"taskId": t["taskId"]})
            else:
                p.post("/api/p/lesson/attempt", {"taskId": t["taskId"], "answer": "x",
                                                 "correct": how == "right", "confidence": 70})
        self.fail("the walk never ended")


# =========================================================================
class TestWaiting(Mandatory):
    def test_nothing_until_the_teacher_launches(self):
        self.start()
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        t = p.post("/api/p/lesson/next").json
        self.assertEqual((t["done"], t["waiting"], t["released"], t["total"], t["completed"]),
                         (False, True, 0, 8, 0))
        self.assertNotIn("taskId", t)
        # asking again changes nothing and writes nothing: waiting is not an episode
        self.assertTrue(p.post("/api/p/lesson/next").json["waiting"])
        self.assertFalse([x for x in self.recs(who=self.me()) if x["kind"] in WAIT_KINDS])

    def test_the_pulse_says_how_many_are_launched(self):
        self.start()
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertEqual(p.get("/api/p/lesson/pulse").json["released"], 0)
        self.launch("U1")
        self.assertEqual(p.get("/api/p/lesson/pulse").json["released"], 1)
        t = p.post("/api/p/lesson/next").json
        self.assertEqual((t["taskId"], t["released"]), ("U1", 1))

    def test_k_and_g_take_the_launched_ones_in_the_lessons_order(self):
        for cond in ("K", "G"):
            with self.subTest(cond=cond):
                self.start(topic="F1", condition=cond, release=["U3"])
                p = self.pupil_yes(self.s["joinCode"], self.c[0])
                self.assertEqual(self.walk(p)[0], ["U3"])         # U3 first: it is the only one
                self.launch("U1")
                self.launch("U2")
                seen, t = self.walk(p)
                self.assertEqual(seen, ["U1", "U2"])
                self.assertTrue(t["waiting"])
                self.assertEqual((t["released"], t["completed"]), (3, 3))
                release_all(self.t, self.sid)
                seen, t = self.walk(p)
                self.assertEqual(seen, ["U4", "U5", "U6", "U7", "U8"])
                self.assertTrue(t["done"])
                self.assertEqual(t["skipped"], 8)
                self.t.post(f"/api/t/sessions/{self.sid}/close")

    def test_a_adapts_within_what_is_launched(self):
        room = self.start(release=["U1"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U1")
        for _ in range(2):
            p.post("/api/p/lesson/attempt", {"taskId": "U1", "answer": "zle", "correct": False,
                                             "confidence": 40})
        t = p.post("/api/p/lesson/next").json            # the smaller step of a launched task
        self.assertEqual((t["taskId"], t["kind"]), ("U1s", "scaffold"))
        p.post("/api/p/lesson/attempt", {"taskId": "U1s", "answer": "ok", "correct": True,
                                         "confidence": 70})
        p.post("/api/p/lesson/skip", {"taskId": "U1"})
        t = p.post("/api/p/lesson/next").json
        self.assertTrue(t["waiting"])                    # not "finished": U2-U8 are still coming
        self.assertNotIn("finished", [x.get("action") for x in self.recs("adaptive_decision")])
        self.launch("U2")
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U2")
        self.assertEqual(room.condition, "A")

    def test_a_skipping_what_is_mastered_ends_in_waiting(self):
        room = self.start(release=["U1", "U2"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        st = room.state_for(self.me())
        for t in room.tasks:                             # everything already mastered
            for _ in range(6):
                st.state.update(t.skill, True)
        t = p.post("/api/p/lesson/next").json
        # a harder variant is offered once where there is one, the rest is skipped
        while not t.get("waiting") and not t["done"]:
            p.post("/api/p/lesson/skip", {"taskId": t["taskId"]})
            t = p.post("/api/p/lesson/next").json
        self.assertTrue(t["waiting"])
        acts = [x["action"] for x in self.recs("adaptive_decision")]
        self.assertIn("skip_mastered", acts)
        self.assertNotIn("finished", acts)
        release_all(self.t, self.sid)
        seen, t = self.walk(p)
        self.assertTrue(t["done"])
        self.assertIn("finished", [x["action"] for x in self.recs("adaptive_decision")])

    def test_done_only_when_everything_is_launched_and_done(self):
        self.start(topic="F1", condition="K", release=MAINS[:7])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        seen, t = self.walk(p, how="right")
        self.assertEqual(seen, MAINS[:7])
        self.assertTrue(t["waiting"])
        self.launch("U8")
        seen, t = self.walk(p, how="right")
        self.assertEqual(seen, ["U8"])
        self.assertTrue(t["done"])
        self.assertEqual((t["completed"], t["skipped"]), (8, 0))

    def test_a_task_in_hand_is_kept_when_another_is_launched(self):
        self.start(topic="F1", condition="G", release=["U1"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U1")
        self.launch("U2")
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U1")   # a reload: the same
        self.assertEqual(self.mandatory()[0]["working"], 1)


# =========================================================================
class TestLaunch(Mandatory):
    def test_who_may_launch_and_when(self):
        self.s = self.session(topic="I1", condition="A")
        self.sid = self.s["id"]
        self.launch("U1", status=409)                    # no part runs yet
        self.part(self.sid, "I1-T1")
        r = self.t.post(f"/api/t/sessions/{self.sid}/task/release", {"taskId": "U1"})
        self.assertEqual(r.status, 409)
        self.assertIn("Hodina", r.json["error"])
        self.part(self.sid, "lesson", release=False, confirm=True)
        self.launch("U1", staff=self.w.staff("VEDUCI"), status=403)       # a viewer
        other = self.w.staff("INY").post(f"/api/t/sessions/{self.sid}/task/release", {"taskId": "U1"})
        self.assertIn(other.status, (403, 404))                           # another school
        self.launch("U1s", status=400)                   # a smaller step is not mandatory
        self.launch("XX", status=400)
        self.launch("", status=400)
        out = self.launch("U1")
        self.assertTrue(out["ok"])
        self.assertTrue(out["mandatory"][0]["released"])

    def test_launching_twice_writes_once(self):
        self.start()
        self.launch("U2")
        again = self.launch("U2")
        self.assertTrue(again["already"])
        recs = self.recs("task_released")
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual(r["pseudonym"], ev.CLASS)
        self.assertEqual((r["taskId"], r["index"], r["total"], r["released"]), ("U2", 2, 8, 1))
        self.assertEqual(r["pending"], ["U1", "U3", "U4", "U5", "U6", "U7", "U8"])
        audit = self.w.ctx.store.audit_list(50)
        self.assertEqual(sum(1 for a in audit if a["action"] == "task_released"), 1)

    def test_back_to_the_lesson_keeps_what_was_launched(self):
        self.start(release=["U1", "U2"])
        self.part(self.sid, "I1-T3")
        self.part(self.sid, "lesson", release=False, confirm=True)
        self.assertEqual(self.room(self.sid).lesson.released, ["U1", "U2"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertEqual(p.post("/api/p/lesson/next").json["released"], 2)

    def test_after_a_restart(self):
        self.start(topic="F1", condition="K", release=["U2", "U1"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.walk(p)                                     # U1 and U2 done: waiting
        before = self.room(self.sid).lesson.released_at
        self.w.restart()
        self.t.app = self.w.app
        room = self.room(self.sid).lesson
        self.assertEqual(room.released, ["U2", "U1"])    # in the order of launching
        self.assertEqual(set(room.released_at), {"U1", "U2"})
        for k in before:
            self.assertAlmostEqual(room.released_at[k], before[k], delta=1.0)
        self.assertTrue(room.state_for(self.me()).waiting)
        ov = self.t.get(f"/api/t/sessions/{self.sid}").json["lesson"]
        self.assertEqual(ov["counts"]["waiting"], 1)
        p2 = self.w.pupil(self.s["joinCode"], self.c[0], device="dev1")
        t = p2.post("/api/p/lesson/next")
        self.assertTrue(t.json.get("waiting"), t.text)
        self.launch("U3")
        t = p2.post("/api/p/lesson/next")
        self.assertEqual(t.json.get("taskId"), "U3", t.text)


# =========================================================================
class TestDashboard(Mandatory):
    def test_the_mandatory_list(self):
        self.start(topic="F1", condition="G", release=["U2"])
        m = self.mandatory()
        self.assertEqual([x["id"] for x in m], MAINS)
        self.assertEqual([x["label"] for x in m], [f"Ú{i}" for i in range(1, 9)])
        self.assertEqual([x["released"] for x in m], [False, True] + [False] * 6)
        self.assertEqual(m[1]["order"], 1)
        self.assertIsNone(m[0]["order"])
        self.assertTrue(m[1]["releasedAt"])
        self.assertTrue(all(x["prompt"] for x in m))
        a = self.pupil_yes(self.s["joinCode"], self.c[0])
        b = self.pupil_yes(self.s["joinCode"], self.c[1])
        c = self.pupil_yes(self.s["joinCode"], self.c[2])
        self.assertEqual(a.post("/api/p/lesson/next").json["taskId"], "U2")
        self.assertEqual(b.post("/api/p/lesson/next").json["taskId"], "U2")
        b.post("/api/p/lesson/attempt", {"taskId": "U2", "answer": "x", "correct": True, "confidence": 80})
        self.assertTrue(b.post("/api/p/lesson/next").json["waiting"])
        self.assertTrue(c.post("/api/p/lesson/next").json["taskId"] == "U2")
        c.post("/api/p/lesson/skip", {"taskId": "U2"})
        self.assertTrue(c.post("/api/p/lesson/next").json["waiting"])
        m = self.mandatory()[1]
        self.assertEqual((m["working"], m["done"], m["skipped"]), (1, 1, 1))
        L = self.t.get(f"/api/t/sessions/{self.sid}").json["lesson"]
        self.assertEqual(L["counts"]["waiting"], 2)
        self.assertEqual(L["progress"]["čaká"], 2)
        self.assertEqual(L["progress"]["Ú2"], 1)

    def test_a_smaller_step_counts_for_its_task(self):
        self.start(release=["U1"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        for _ in range(2):
            p.post("/api/p/lesson/attempt", {"taskId": "U1", "answer": "zle", "correct": False,
                                             "confidence": 40})
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U1s")
        self.assertEqual(self.mandatory()[0]["working"], 1)


# =========================================================================
class TestDataCheck(Mandatory):
    def check(self):
        rep = datacheck.Report()
        datacheck.check_lesson(self.log, rep)
        return rep

    def test_the_note_and_the_warning(self):
        self.start(release=["U1", "U2", "U3"])
        rep = self.check()
        self.assertTrue(rep.ok, rep.errors)
        self.assertTrue(any("povinné úlohy spustené: 3 z 8" in n for n in rep.notes), rep.notes)
        w = [x for x in rep.warnings if "nespustil povinné úlohy" in x]
        self.assertEqual(len(w), 1, rep.warnings)
        self.assertIn("U4, U5, U6, U7, U8", w[0])
        self.assertFalse([x for x in rep.warnings if "neznámy druh" in x], rep.warnings)

    def test_all_launched_no_warning(self):
        self.start()
        release_all(self.t, self.sid)
        rep = self.check()
        self.assertTrue(any("povinné úlohy spustené: 8 z 8" in n for n in rep.notes), rep.notes)
        self.assertFalse([x for x in rep.warnings if "nespustil" in x], rep.warnings)

    def test_a_session_without_the_lesson_part(self):
        """A test on another day: the lesson part never ran, nothing to launch."""
        self.s = self.session(topic="I1", condition="A")
        self.sid = self.s["id"]
        self.log = self.school_dir() / f"events_{self.sid}.jsonl"
        self.part(self.sid, "I1-T3")
        rep = self.check()
        self.assertFalse([x for x in rep.warnings if "nespustil" in x], rep.warnings)
        self.assertFalse([n for n in rep.notes if "povinné úlohy" in n], rep.notes)

    def test_the_start_of_the_lesson_part_is_recorded(self):
        self.start(release=["U1"])
        self.part(self.sid, "I1-T3")
        self.part(self.sid, "lesson", release=False, confirm=True)
        st = self.recs("lesson_part_started")
        self.assertEqual(len(st), 2)
        self.assertEqual(st[0]["mandatory"], MAINS)
        self.assertEqual((st[0]["released"], st[1]["released"]), (0, 1))
        self.assertEqual(st[0]["pseudonym"], ev.CLASS)

    def test_none_launched_is_said(self):
        self.start()
        rep = self.check()
        self.assertTrue(any("povinné úlohy spustené: 0 z 8" in n for n in rep.notes), rep.notes)
        w = [x for x in rep.warnings if "nespustil povinné úlohy" in x]
        self.assertEqual(len(w), 1, rep.warnings)
        self.assertIn("U1, U2, U3, U4, U5, U6, U7, U8", w[0])

    def test_a_journal_from_before_has_no_launches(self):
        """Journals written before the teacher launched tasks carry neither the
        list of mandatory tasks nor a launch: no warning, no note about launches."""
        self.start(release=["U1"])
        old = [x for x in lines(self.log)
               if x["kind"] not in ("task_released", "lesson_part_started")]
        self.log.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in old),
                            encoding="utf-8")
        rep = self.check()
        self.assertTrue(rep.ok, rep.errors)
        self.assertFalse([x for x in rep.warnings if "nespustil" in x], rep.warnings)
        self.assertFalse([n for n in rep.notes if "povinné úlohy" in n], rep.notes)

    def test_the_last_launch_is_enough(self):
        """A journal without the start of the lesson part still says what was launched."""
        self.start(release=["U1", "U5"])
        kept = [x for x in lines(self.log) if x["kind"] != "lesson_part_started"]
        self.log.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in kept),
                            encoding="utf-8")
        rep = self.check()
        self.assertTrue(any("povinné úlohy spustené: 2 z 8" in n for n in rep.notes), rep.notes)
        self.assertTrue(any("U2, U3, U4, U6, U7, U8" in w for w in rep.warnings), rep.warnings)


# =========================================================================
class TestActivityAssistant(Mandatory):
    def show(self, aid):
        r = self.t.post(f"/api/t/sessions/{self.sid}/activity/start", {"id": aid})
        self.assertEqual(r.status, 200, r.text)
        return r.json.get("version") or self.room(self.sid).lesson.live.current["version"]

    def ask(self, p, aid, version, text="nerozumiem otázke", **extra):
        for st in self.room(self.sid).lesson.pupils.values():
            st.last_ask = 0                                 # past ASK_MIN_INTERVAL
        return p.post("/api/p/lesson/ask", dict(activityId=aid, version=version, prompt=text, **extra))

    def test_g_answers_about_the_activity(self):
        room = self.start(topic="I1", condition="G", release=["U1"])
        room.provider = rec = Recorder("Čo znamenajú úvodzovky?")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        v = self.show("PY-POLL-TYP")
        r = self.ask(p, "PY-POLL-TYP", v)
        self.assertEqual(r.status, 200, r.text)
        self.assertEqual(r.json["text"], "Čo znamenajú úvodzovky?")
        self.assertEqual(rec.calls[0], [{"role": "user", "content": "nerozumiem otázke"}])
        pr = self.recs("prompt")[-1]
        self.assertNotIn("taskId", pr)
        self.assertEqual((pr["activityId"], pr["activityVersion"], pr["activityType"],
                          pr["activityTitle"]), ("PY-POLL-TYP", v, "poll", "Aký je to typ?"))
        self.assertIn("3.14", pr["activityQuestion"])
        rep = self.recs("assistant_reply")[-1]
        self.assertEqual((rep["activityId"], rep["activityVersion"], rep["promptId"]),
                         ("PY-POLL-TYP", v, pr["eventId"]))
        self.assertNotIn("taskId", rep)
        self.assertNotIn("hintLevel", rep)
        # the task's own thread knows nothing of it
        room.pupils[self.me()].last_ask = 0
        self.assertEqual(p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "a k úlohe?"}).status, 200)
        self.assertEqual(rec.calls[-1], [{"role": "user", "content": "a k úlohe?"}])

    def test_a_gets_the_activity_never_its_key(self):
        room = self.start(topic="I1", condition="A")
        room.provider = rec = Recorder("Ktorá z možností je text?")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        v = self.show("PY-POLL-TYP")
        r = self.ask(p, "PY-POLL-TYP", v)                   # the pupil waits: no task yet
        self.assertEqual(r.status, 200, r.text)
        system = rec.calls[0][0]
        self.assertEqual(system["role"], "system")
        for bit in ("Aký je to typ?", "3.14", "A) int", "C) str"):
            self.assertIn(bit, system["content"])
        self.assertNotIn("Všetko v úvodzovkách je text", system["content"])     # the explanation
        rep = self.recs("assistant_reply")[-1]
        self.assertIn(rep["hintLevel"], (1, 2, 3, 4))
        self.assertTrue(0.0 <= rep["mastery"] <= 1.0)
        self.assertFalse(rep["guarded"])

    def test_a_guard_on_a_key_long_enough(self):
        room = self.start(topic="I1", condition="A")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        key = 'print("Skóre: " + 7)'
        room.provider = Recorder(f"Správne je {key}, lebo sa nedá spojiť text s číslom.")
        v = self.show("PY-POLL-CHYBA")
        r = self.ask(p, "PY-POLL-CHYBA", v, "ktorá je správne?")
        self.assertNotIn(key, r.json["text"])
        g = self.recs("guard_violation")[-1]
        self.assertIn("contains_reference_answer", g["violations"])
        self.assertEqual(g["activityId"], "PY-POLL-CHYBA")
        rep = self.recs("assistant_reply")[-1]
        self.assertTrue(rep["guarded"])
        self.assertIn(key, rep["modelText"])                # what the model wrote is kept

    def test_a_short_key_is_no_reference(self):
        self.assertGreater(ACTIVITY_REF_MIN, len("str"))
        room = self.start(topic="I1", condition="A")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        room.provider = Recorder("Pozri sa, či je hodnota v úvodzovkách: potom je to str.")
        v = self.show("PY-POLL-TYP")
        r = self.ask(p, "PY-POLL-TYP", v)
        self.assertIn("str", r.json["text"])
        rep = self.recs("assistant_reply")[-1]
        self.assertFalse(rep["guarded"])
        self.assertFalse(rep["replyFeatures"]["containsReference"])

    def test_an_ordering_goes_out_shuffled(self):
        room = self.start(topic="I1", condition="A")
        room.provider = rec = Recorder("Čo sa musí stať ako prvé?")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        aid = next(a for a, d in room.live.library.items() if d["type"] == "order")
        items = room.live.library[aid]["items"]
        v = self.show(aid)
        self.ask(p, aid, v, "ako to zoradiť?")
        system = rec.calls[0][0]["content"]
        self.assertTrue(all(x in system for x in items))
        self.assertNotIn("; ".join(items), system)          # never in the solved order

    def test_the_assistant_is_off_during_an_animation(self):
        for cond in ("G", "A"):
            with self.subTest(cond=cond):
                room = self.start(topic="I1", condition=cond, release=["U1"])
                room.provider = rec = Recorder("Skús to.")
                p = self.pupil_yes(self.s["joinCode"], self.c[0])
                p.post("/api/p/lesson/next")
                anim = next(a for a, d in room.live.library.items() if d["type"] == "animation")
                v = self.show(anim)
                r = self.ask(p, anim, v)                         # about the animation
                self.assertEqual(r.status, 409)
                self.assertIn("počas animácií", r.json["error"])
                room.pupils[self.me()].last_ask = 0
                r = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "k úlohe"})
                self.assertEqual(r.status, 409)                  # about the task: off too
                un = self.recs("prompt_unanswered")
                self.assertEqual([x["reason"] for x in un], ["animation", "animation"])
                self.assertEqual((un[0]["activityId"], un[1]["taskId"]), (anim, "U1"))
                self.assertFalse(rec.calls)                      # the model never got them
                late = self.ask(p, anim, v, "bez siete", clientId=f"c-anim-{cond}", undelivered=True)
                self.assertTrue(late.json["logged"])             # one sent late is still written
                self.w.ctx.runs.flush()
                d = self.w.ctx.runs.root / self.w.ctx.store.part_folder(self.sid, "lesson")
                self.assertIn("počas animácie asistent nie je aktívny",
                              (d / rn.PROMPTS_TXT).read_text(encoding="utf-8"))
                self.t.post(f"/api/t/sessions/{self.sid}/activity/close")
                room.pupils[self.me()].last_ask = 0
                r = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "k úlohe"})
                self.assertEqual(r.status, 200, r.text)          # back on after it ends
                self.t.post(f"/api/t/sessions/{self.sid}/close")

    def test_another_activity_than_an_animation_keeps_it_on(self):
        room = self.start(topic="I1", condition="A")
        room.provider = Recorder("Čo vieš o type str?")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        for t in ("poll", "predict", "order", "handson"):
            aid = next(a for a, d in room.live.library.items() if d["type"] == t)
            v = self.show(aid)
            r = self.ask(p, aid, v)
            self.assertEqual(r.status, 200, (t, r.text))

    def test_k_during_an_animation_is_still_k(self):
        room = self.start(topic="I1", condition="K")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        anim = next(a for a, d in room.live.library.items() if d["type"] == "animation")
        v = self.show(anim)
        self.assertEqual(self.ask(p, anim, v).status, 403)
        self.assertEqual(self.recs("prompt_unanswered")[-1]["reason"], "no_assistant")

    def test_k_refuses(self):
        self.start(topic="F1", condition="K")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        aid = next(iter(self.room(self.sid).lesson.live.library))
        v = self.show(aid)
        r = self.ask(p, aid, v)
        self.assertEqual(r.status, 403)
        un = self.recs("prompt_unanswered")[-1]
        self.assertEqual((un["reason"], un["activityId"], un["activityVersion"]),
                         ("no_assistant", aid, v))
        self.assertNotIn("taskId", un)

    def test_a_closed_or_replaced_activity(self):
        room = self.start(topic="I1", condition="G")
        room.provider = Recorder()
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        v = self.show("PY-POLL-TYP")
        self.t.post(f"/api/t/sessions/{self.sid}/activity/close")
        r = self.ask(p, "PY-POLL-TYP", v)
        self.assertEqual(r.status, 409)
        un = self.recs("prompt_unanswered")[-1]
        self.assertEqual((un["reason"], un["activityId"], un["activityTitle"]),
                         ("activity_closed", "PY-POLL-TYP", "Aký je to typ?"))
        v2 = self.show("PY-POLL-DELENIE")
        self.assertEqual(self.ask(p, "PY-POLL-TYP", v).status, 409)      # another one is on
        self.assertEqual(self.ask(p, "PY-POLL-DELENIE", v2 + 1).status, 409)  # a wrong showing
        self.assertEqual(self.ask(p, "PY-POLL-DELENIE", v2).status, 200)

    def test_a_thread_per_showing(self):
        room = self.start(topic="I1", condition="G")
        room.provider = rec = Recorder("Skús to.")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        v = self.show("PY-POLL-TYP")
        self.ask(p, "PY-POLL-TYP", v, "prvá")
        self.ask(p, "PY-POLL-TYP", v, "druhá")
        self.assertEqual([m["content"] for m in rec.calls[-1]], ["prvá", "Skús to.", "druhá"])
        self.assertEqual([x["turn"] for x in self.recs("prompt")], [1, 2])
        self.t.post(f"/api/t/sessions/{self.sid}/activity/close")
        v2 = self.show("PY-POLL-TYP")                      # shown again: a new conversation
        self.assertNotEqual(v, v2)
        self.ask(p, "PY-POLL-TYP", v2, "tretia")
        self.assertEqual(rec.calls[-1], [{"role": "user", "content": "tretia"}])
        self.assertEqual(self.recs("prompt")[-1]["turn"], 1)

    def test_outside_the_lesson_part(self):
        room = self.start(topic="I1", condition="G")
        room.provider = Recorder()
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        v = self.show("PY-POLL-TYP")
        self.part(self.sid, "I1-T3")
        r = self.ask(p, "PY-POLL-TYP", v)
        self.assertEqual(r.status, 403)
        self.assertEqual(self.recs("prompt_unanswered")[-1]["reason"], "outside_lesson")

    def test_a_prompt_delivered_late(self):
        room = self.start(topic="I1", condition="G")
        room.provider = rec = Recorder()
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        v = self.show("PY-POLL-TYP")
        self.t.post(f"/api/t/sessions/{self.sid}/activity/close")
        body = dict(clientId="c-late-1", askedAt=1_800_000_000_000, undelivered=True)
        r = self.ask(p, "PY-POLL-TYP", v, "poslané bez siete", **body)
        self.assertEqual(r.status, 200, r.text)
        self.assertTrue(r.json["logged"])
        un = self.recs("prompt_unanswered")[-1]
        self.assertEqual((un["reason"], un["activityId"], un["promptText"]),
                         ("offline", "PY-POLL-TYP", "poslané bez siete"))
        self.assertFalse(rec.calls)
        self.assertFalse(self.ask(p, "PY-POLL-TYP", v, "poslané bez siete", **body).json["logged"])

    def test_copy_and_paste_around_it(self):
        self.start(topic="I1", condition="G")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.show("PY-POLL-TYP")
        r = p.post("/api/p/lesson/event", {"kind": "copy", "activityId": "PY-POLL-TYP",
                                           "source": "assistant", "chars": 12})
        self.assertEqual(r.status, 200, r.text)
        p.post("/api/p/lesson/event", {"kind": "paste", "activityId": "PY-POLL-TYP",
                                       "target": "prompt", "chars": 12, "fromAssistant": True})
        cp = [x for x in self.recs() if x["kind"] in ("copy", "paste")]
        self.assertEqual([x["activityId"] for x in cp], ["PY-POLL-TYP"] * 2)

    def test_a_task_episode_is_untouched(self):
        """The first idea and the answer's overlap belong to the task; a talk
        about an activity in the middle of a task changes neither."""
        room = self.start(topic="I1", condition="A", release=["U1"])
        room.provider = Recorder("Pozri na úvodzovky.")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        v = self.show("PY-POLL-TYP")
        self.ask(p, "PY-POLL-TYP", v, draft="môj návrh")
        self.assertFalse(self.recs("first_idea"))
        st = room.state_for(self.me())
        self.assertEqual((st.turns, st.replies), ([], []))
        self.assertEqual(len(st.activity_turns[f"PY-POLL-TYP#{v}"]), 2)

    def test_metrics_the_data_check_and_the_files(self):
        room = self.start(topic="I1", condition="G", release=["U1"])
        room.provider = Recorder("Čo vieš o úvodzovkách?")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        v = self.show("PY-POLL-TYP")
        self.ask(p, "PY-POLL-TYP", v, "čo je str?")
        for st in room.pupils.values():
            st.last_ask = 0
        p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "ako začať úlohu?"})
        rows = self.t.get(f"/api/t/sessions/{self.sid}/metrics").json["rows"]
        self.assertEqual((rows[0]["n_prompts"], rows[0]["n_prompts_activity"]), (2, 1))
        rep = datacheck.Report()
        datacheck.check_lesson(self.log, rep)
        self.assertTrue(rep.ok, rep.errors)
        self.w.ctx.runs.flush()
        d = self.w.ctx.runs.root / self.w.ctx.store.part_folder(self.sid, "lesson")
        listing = (d / rn.PROMPTS_TXT).read_text(encoding="utf-8")
        self.assertIn("aktivita PY-POLL-TYP „Aký je to typ?“", listing)
        self.assertIn("1. otázka k aktivite", listing)
        self.assertIn("úloha U1", listing)
        runs = [x for x in self.w.ctx.runs.root.iterdir() if x.name.startswith("prod_run_")]
        chats = runs[0] / "CLASS_2.A" / rn.CHATS_DIR
        txt = (chats / f"{self.c[0]}.txt").read_text(encoding="utf-8")
        self.assertIn("aktivita na obrazovkách · rýchla otázka · PY-POLL-TYP", txt)
        self.assertIn("čo je str?", txt)
        self.assertIn('Aký typ má hodnota "3.14"', txt)
        doc = json.loads((chats / f"{self.c[0]}.json").read_text(encoding="utf-8"))
        lesson = doc["lessons"][0]
        self.assertEqual(lesson["use"]["activityPrompts"], 1)
        kinds = [x["type"] for x in lesson["timeline"]]
        self.assertEqual(kinds.count("activity"), 1)
        at = kinds.index("activity")
        self.assertEqual(lesson["timeline"][at + 1]["activityId"], "PY-POLL-TYP")


if __name__ == "__main__":
    unittest.main()

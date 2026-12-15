"""One final answer per task, rated by the pupil with one click, and the
assistant locked once the pupil has answered.

* A task gets one answer. The pupil rates it with one of three choices (sure it
  is right, unsure, sure it is wrong); the task is then done, whatever the
  rating, and the pupil goes on to the next launched task or waits for it.
  Nothing tells the pupil whether the answer was right.
* After the answer the assistant refuses prompts about that task (409, written
  as prompt_unanswered "answered") until the next task. The same holds for a
  live activity: after the pupil's answer, until the teacher's next showing.
* In A a pupil whose answer leaves the skill below the struggling threshold
  gets the task's smaller step next (pedagogy.next_task `answered`).
* No lesson phase, no withdraw button, no "Dohody" in the tests; the parts run
  from the questionnaire D0.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import support  # noqa: F401  (puts Prod and app/core on the path)

import consent                                        # noqa: E402  (app/core)
from app.lesson import ANSWERED_ACTIVITY_TEXT, ANSWERED_TASK_TEXT, RATINGS  # noqa: E402
from test_app import Recorder                         # noqa: E402
from test_mandatory import Mandatory                  # noqa: E402

PROD = Path(__file__).resolve().parents[1]


class FinalAnswer(Mandatory):
    def answer(self, p, tid, rating="unsure", answer="x"):
        return p.post("/api/p/lesson/attempt", {"taskId": tid, "answer": answer, "rating": rating})

    def ask(self, p, text="ako mám začať?", **where):
        for st in self.room(self.sid).lesson.pupils.values():
            st.last_ask = 0                                 # past ASK_MIN_INTERVAL
        return p.post("/api/p/lesson/ask", dict(prompt=text, **where))


# =========================================================================
class TestFinalAnswer(FinalAnswer):
    def test_one_click_one_final_answer(self):
        self.start(topic="I1", condition="G", release=["U1", "U2"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U1")
        # a rating is required, and only one of the three
        for body in ({"taskId": "U1", "answer": "x"},
                     {"taskId": "U1", "answer": "x", "rating": "maybe"},
                     {"taskId": "U1", "answer": "x", "correct": True, "confidence": 80}):
            r = p.post("/api/p/lesson/attempt", body)
            self.assertEqual(r.status, 400, body)
            self.assertIn("Vyber, ako si si", r.json["error"])
        self.assertFalse(self.recs("attempt"))
        r = self.answer(p, "U1", "unsure", answer="8 5")
        self.assertEqual(r.status, 200, r.text)
        self.assertEqual(r.json, {"ok": True, "rating": "unsure"})   # never right or wrong
        a = self.recs("attempt")[-1]
        self.assertEqual((a["taskId"], a["rating"], a["correct"], a["confidence"]),
                         ("U1", "unsure", False, 50))
        self.assertIn("autoCorrect", a)                     # the app's own check, kept apart
        done = self.recs("task_completed")[-1]
        self.assertEqual((done["taskId"], done["rating"]), ("U1", "unsure"))
        # the answer is final: a second one is refused, a skip changes nothing
        r = self.answer(p, "U1", "sure_correct")
        self.assertEqual(r.status, 409)
        self.assertEqual(r.json["error"], ANSWERED_TASK_TEXT)
        self.assertEqual(p.post("/api/p/lesson/skip", {"taskId": "U1"}).json, {"ok": True, "already": True})
        self.assertFalse(self.recs("task_skipped"))
        self.assertEqual(len(self.recs("attempt")), 1)
        # the next launched task comes; then the page waits
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U2")
        self.assertEqual(self.answer(p, "U2", "sure_correct").status, 200)
        a = self.recs("attempt")[-1]
        self.assertEqual((a["correct"], a["confidence"]), (True, 100))
        t = p.post("/api/p/lesson/next").json
        self.assertTrue(t["waiting"])
        self.assertEqual(t["completed"], 2)
        m = self.mandatory()
        self.assertEqual([(x["done"], x["skipped"]) for x in m[:2]], [(1, 0), (1, 0)])

    def test_the_three_ratings(self):
        self.assertEqual(RATINGS, {"sure_correct": (True, 100), "unsure": (False, 50),
                                   "sure_wrong": (False, 0)})

    def test_a_skipped_task_cannot_be_answered(self):
        self.start(topic="F1", condition="K", release=["U1"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        self.assertEqual(p.post("/api/p/lesson/skip", {"taskId": "U1"}).json, {"ok": True})
        self.assertEqual(self.answer(p, "U1").status, 409)
        self.assertFalse(self.recs("attempt"))


# =========================================================================
class TestAssistantLock(FinalAnswer):
    def test_the_assistant_locks_after_the_answer_until_the_next_task(self):
        room = self.start(topic="I1", condition="G", release=["U1", "U2"])
        room.provider = rec = Recorder("Čo robí riadok b = a?")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        self.assertEqual(self.ask(p, taskId="U1").status, 200)
        self.assertEqual(self.answer(p, "U1").status, 200)
        r = self.ask(p, "a teraz mi povedz, či to mám dobre", taskId="U1")
        self.assertEqual(r.status, 409)
        self.assertEqual(r.json["error"], ANSWERED_TASK_TEXT)
        self.assertEqual(len(rec.calls), 1)                  # the model never saw it
        u = self.recs("prompt_unanswered")[-1]
        self.assertEqual((u["reason"], u["taskId"]), ("answered", "U1"))
        # the next task opens it again
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U2")
        self.assertEqual(self.ask(p, taskId="U2").status, 200)
        self.assertEqual(len(rec.calls), 2)

    def test_the_assistant_locks_after_an_activity_answer(self):
        room = self.start(topic="I1", condition="A", release=["U1"])
        room.provider = rec = Recorder("Pozri sa na úvodzovky.")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        self.t.post(f"/api/t/sessions/{self.sid}/activity/start", {"id": "PY-POLL-TYP"})
        v = p.get("/api/p/lesson/activity").json["version"]
        self.assertEqual(self.ask(p, activityId="PY-POLL-TYP", version=v).status, 200)
        r = p.post("/api/p/lesson/activity/respond", {"activityId": "PY-POLL-TYP", "version": v,
                                                       "response": {"choice": 2, "confidence": 70}})
        self.assertEqual(r.status, 200, r.text)
        r = self.ask(p, "bolo to dobre?", activityId="PY-POLL-TYP", version=v)
        self.assertEqual(r.status, 409)
        self.assertEqual(r.json["error"], ANSWERED_ACTIVITY_TEXT)
        self.assertEqual(len(rec.calls), 1)
        u = self.recs("prompt_unanswered")[-1]
        self.assertEqual((u["reason"], u.get("activityId")), ("answered", "PY-POLL-TYP"))
        # the task the pupil works on is not locked by the activity's answer
        self.assertEqual(self.ask(p, taskId="U1").status, 200)
        # the teacher's next showing opens it again
        self.t.post(f"/api/t/sessions/{self.sid}/activity/start", {"id": "PY-POLL-TYP"})
        v2 = p.get("/api/p/lesson/activity").json["version"]
        self.assertNotEqual(v, v2)
        self.assertEqual(self.ask(p, activityId="PY-POLL-TYP", version=v2).status, 200)

    def test_a_lost_prompt_is_still_written_after_the_answer(self):
        self.start(topic="I1", condition="G", release=["U1"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        self.answer(p, "U1")
        r = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "stratená", "clientId": "x-9",
                                         "askedAt": 1765000000000, "undelivered": True})
        self.assertEqual(r.status, 200, r.text)
        self.assertTrue(r.json["logged"])


# =========================================================================
class TestAdaptiveAfterTheAnswer(FinalAnswer):
    def test_a_struggling_answer_brings_the_smaller_step(self):
        self.start(topic="I1", condition="A", release=["U1", "U2"])
        p, q, u = (self.pupil_yes(self.s["joinCode"], self.c[i]) for i in range(3))
        for x in (p, q, u):
            self.assertEqual(x.post("/api/p/lesson/next").json["taskId"], "U1")
        self.answer(p, "U1", "sure_wrong")
        self.answer(q, "U1", "sure_correct")
        self.answer(u, "U1", "unsure")
        t = p.post("/api/p/lesson/next").json
        self.assertEqual((t["taskId"], t["kind"], t["index"]), ("U1s", "scaffold", 1))   # Ú1's number
        d = [x for x in self.recs("adaptive_decision", who=self.me(0)) if x.get("action") == "insert_scaffold"]
        self.assertTrue(d and "po odpovedi na U1" in d[-1]["reason"], d)
        self.assertEqual(q.post("/api/p/lesson/next").json["taskId"], "U2")      # no step needed
        self.assertEqual(u.post("/api/p/lesson/next").json["taskId"], "U1s")     # "váham" counts as not sure
        # the smaller step is offered once
        self.answer(p, "U1s", "sure_wrong")
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U2")

    def test_the_step_comes_before_waiting(self):
        """The teacher launched only U1: the smaller step still comes, then the
        page waits for the teacher's next launch."""
        self.start(topic="I1", condition="A", release=["U1"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        self.answer(p, "U1", "sure_wrong")
        self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U1s")
        self.answer(p, "U1s", "unsure")
        n = len(self.recs("adaptive_decision"))
        t = p.post("/api/p/lesson/next").json
        self.assertTrue(t["waiting"])
        self.assertEqual(len(self.recs("adaptive_decision")), n)      # waiting writes nothing

    def test_k_and_g_never_get_the_smaller_step(self):
        for cond in ("K", "G"):
            with self.subTest(cond=cond):
                self.start(topic="I1", condition=cond, release=["U1", "U2"])
                p = self.pupil_yes(self.s["joinCode"], self.c[0])
                p.post("/api/p/lesson/next")
                self.answer(p, "U1", "sure_wrong")
                self.assertEqual(p.post("/api/p/lesson/next").json["taskId"], "U2")
                self.t.post(f"/api/t/sessions/{self.sid}/close")

    def test_the_answer_survives_a_restart(self):
        self.start(topic="I1", condition="A", release=["U1", "U2"])
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        self.answer(p, "U1", "sure_wrong")
        self.w.restart()
        self.t.app = self.w.app
        p2 = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertEqual(self.answer(p2, "U1", "sure_correct").status, 409)     # still final
        r = self.ask(p2, taskId="U1")
        self.assertEqual(r.status, 409)                                          # still locked
        self.assertEqual(p2.post("/api/p/lesson/next").json["taskId"], "U1s")   # the step still comes


# =========================================================================
class TestRemovedParts(FinalAnswer):
    def test_no_dohody_in_the_tests(self):
        for f in sorted((PROD / "content" / "testy").glob("*.txt")):
            self.assertNotIn("DOHODY", f.read_text(encoding="utf-8"), f.name)
        self.s = self.session(topic="I1", condition="A")
        self.part(self.s["id"], "I1-T1")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        info = p.get("/api/p/test/info").json
        self.assertTrue(info["form"])
        self.assertNotIn("conventions", info["form"])

    def test_the_consent_points_to_the_teacher(self):
        for scope in ("lesson", "test", "session"):
            with self.subTest(scope=scope):
                txt = json.dumps(consent.text(scope), ensure_ascii=False)
                self.assertIn("povedz učiteľovi", txt)
                self.assertNotIn("tlačidl", txt)

    def test_the_parts_start_with_the_questionnaire(self):
        for topic in ("I1", "F1", "M1"):
            with self.subTest(topic=topic):
                s = self.session(topic=topic, condition="A")
                parts = self.t.get(f"/api/t/sessions/{s['id']}").json["parts"]
                kinds = [x["kind"] for x in parts]
                self.assertEqual(kinds, ["questionnaire", "test", "lesson", "test", "test"])
                self.assertEqual(parts[0]["id"], "D0")
                self.assertTrue(parts[1]["id"].endswith("-T1"), parts[1])
                self.t.post(f"/api/t/sessions/{s['id']}/close")


if __name__ == "__main__":
    unittest.main()

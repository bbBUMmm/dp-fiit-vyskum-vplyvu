"""Every prompt is written, with its text: the ones the assistant answers
(`prompt`) and the ones it never gets (`prompt_unanswered`: K, outside the
lesson, empty, too long, unknown task, too soon, locked, or delivered late by
the page after a network outage). RUNS gets every lesson's prompts in one list,
_PROMPTS.json and _PROMPTS.txt, for reading and the manual coding. The metrics
still read only `prompt`.
"""
from __future__ import annotations

import io
import json
import time
import unittest
import zipfile
from pathlib import Path

import support  # noqa: F401  (puts Prod and app/core on the path)
from support import World, config_dict, release_all

import datacheck                                      # noqa: E402  (app/core)
import peqi_live                                      # noqa: E402
from app import runs as rn                            # noqa: E402
from app.lesson import MAX_PROMPT, _client_time       # noqa: E402
from test_app import Base, Recorder, lines            # noqa: E402

MS = 1_765_000_000_000          # a plausible askedAt (milliseconds), December 2025


class PromptBase(Base):
    def lesson(self, topic="I1", condition=None, n=3):
        self.c = self.codes(n=n)
        self.s = self.session(topic=topic, **({"condition": condition} if condition else {}))
        self.sid = self.s["id"]
        self.part(self.sid, "lesson")
        self.log = self.school_dir() / f"events_{self.sid}.jsonl"
        room = self.room(self.sid).lesson
        room.provider = self.rec = Recorder()
        return room

    def pupil(self, i=0):
        p = self.pupil_yes(self.s["joinCode"], self.c[i])
        p.post("/api/p/lesson/next")
        return p

    def ask(self, p, prompt, task="U1", **extra):
        return p.post("/api/p/lesson/ask", dict(taskId=task, prompt=prompt, **extra))

    def rested(self, i=0):
        """Past ASK_MIN_INTERVAL for pupil i, without sleeping."""
        room = self.room(self.sid).lesson
        room.pupils[self.room(self.sid).pseudonym(self.c[i])].last_ask = 0

    def recs(self, kind):
        return [x for x in lines(self.log) if x["kind"] == kind]

    def unanswered(self):
        return self.recs("prompt_unanswered")

    def prompt_file(self):
        self.w.ctx.runs.flush()
        d = self.w.ctx.runs.root / self.w.ctx.store.part_folder(self.sid, "lesson")
        doc = json.loads((d / "_PROMPTS.json").read_text(encoding="utf-8"))
        return doc, (d / "_PROMPTS.txt").read_text(encoding="utf-8"), d


# =========================================================================
class TestEveryPromptIsWritten(PromptBase):
    def test_answered_prompt_carries_its_id_into_the_reply(self):
        self.lesson()
        p = self.pupil()
        r = self.ask(p, "prečo sa do b uloží 5?", clientId="c-1")
        self.assertEqual(r.status, 200, r.text)
        sent = self.recs("prompt")[-1]
        self.assertEqual((sent["promptText"], sent["clientId"]), ("prečo sa do b uloží 5?", "c-1"))
        reply = self.recs("assistant_reply")[-1]
        self.assertEqual(reply["promptId"], sent["eventId"])
        self.assertEqual(self.unanswered(), [])

    def test_each_refusal_writes_the_prompt_with_the_reason(self):
        self.lesson()
        p = self.pupil()
        long = "prečo " + "x" * MAX_PROMPT
        cases = [({"taskId": "U1", "prompt": "   "}, 400, "empty", ""),
                 ({"taskId": "U1", "prompt": long}, 400, "too_long", long),
                 ({"taskId": "U99", "prompt": "pomôž mi s touto"}, 400, "unknown_task",
                  "pomôž mi s touto"),
                 ({"prompt": "a bez úlohy?"}, 400, "unknown_task", "a bez úlohy?")]
        for body, status, reason, text in cases:
            with self.subTest(reason=reason, body=str(body)[:40]):
                self.assertEqual(p.post("/api/p/lesson/ask", body).status, status)
                u = self.unanswered()[-1]
                self.assertEqual((u["reason"], u["promptText"], u["promptChars"]),
                                 (reason, text, len(text)))
                self.assertEqual(u["taskId"], body.get("taskId"))
                self.assertEqual(u["peqiLevel"] is None, text == "")
        self.assertEqual(self.recs("prompt"), [])                  # none reached the assistant

    def test_too_soon_after_the_last_prompt(self):
        self.lesson()
        p = self.pupil()
        self.assertEqual(self.ask(p, "ako začať?").status, 200)
        r = self.ask(p, "a teraz?", clientId="c-2")
        self.assertEqual(r.status, 429)
        u = self.unanswered()[-1]
        self.assertEqual((u["reason"], u["promptText"], u["clientId"]), ("busy", "a teraz?", "c-2"))
        self.assertEqual(len(self.recs("prompt")), 1)

    def test_k_writes_the_prompt_and_the_violation(self):
        self.lesson(topic="F1")                                    # GY-2A fyzika = K
        p = self.pupil()
        self.assertEqual(self.ask(p, "pomôž mi s periódou").status, 403)
        self.assertEqual(self.recs("guard_violation")[-1]["reason"], "assistant_requested_in_control")
        u = self.unanswered()[-1]
        self.assertEqual((u["reason"], u["promptText"], u["condition"]),
                         ("no_assistant", "pomôž mi s periódou", "K"))

    def test_outside_the_lesson_part(self):
        self.lesson()
        p = self.pupil()
        self.part(self.sid, "I1-T3")
        self.assertEqual(self.ask(p, "aký je výsledok tretej?").status, 403)
        u = self.unanswered()[-1]
        self.assertEqual((u["reason"], u["promptText"]), ("outside_lesson", "aký je výsledok tretej?"))
        self.assertEqual(u["peqiLevel"], "L0")

    def test_locked_pupil(self):
        self.lesson()
        p = self.pupil()
        p.post("/api/p/guard", {"page": "A", "nav": "navigate",
                                "state": {"vis": "visible", "fs": True, "armed": True}})
        out = p.post("/api/p/guard", {"page": "A", "nav": "navigate",
                                      "events": [{"seq": 1, "kind": "blur"}]}).json
        self.assertTrue(out["locked"])
        r = self.ask(p, "som zamknutý, čo teraz?")
        self.assertEqual(r.status, 423)
        self.assertTrue(r.json["locked"])
        self.assertEqual(self.unanswered()[-1]["reason"], "locked")
        self.assertEqual(self.rec.calls, [])
        # a late delivery is written also while locked
        r = self.ask(p, "stratená otázka", clientId="late-1", undelivered=True, askedAt=MS)
        self.assertEqual((r.status, r.json), (200, {"logged": True}))

    def test_scrubbed_like_every_prompt(self):
        roster = self.w.tmp / "mena.txt"
        roster.write_text("Ján Novák\n", encoding="utf-8")
        raw = config_dict()
        raw["classes"][0]["roster_file"] = str(roster)
        w = World(classes=raw["classes"])
        try:
            t = w.staff("UCITEL")
            code = t.post("/api/t/classes/GY-2A/codes", {"count": 1}).json["codes"][0]
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1",
                                           "condition": "A"}).json["session"]
            t.post(f"/api/t/sessions/{s['id']}/part", {"part": "lesson"})
            release_all(t, s['id'])
            p = w.pupil(s["joinCode"], code)
            p.post("/api/p/consent", {"choice": "yes"})
            r = p.post("/api/p/lesson/ask", {"taskId": "U99", "prompt": "Ján Novák to vie, ja nie"})
            self.assertEqual(r.status, 400)
            log = w.ctx.data_dir / "schools" / "GY" / f"events_{s['id']}.jsonl"
            u = [x for x in lines(log) if x["kind"] == "prompt_unanswered"][-1]
            self.assertNotIn("Novák", u["promptText"])
            self.assertIn("[MENO]", u["promptText"])
            self.assertGreaterEqual(u["scrubbed"].get("name", 0), 1)
        finally:
            w.close()

    def test_no_consent_nothing_is_written(self):
        self.lesson()
        p = self.w.pupil(self.s["joinCode"], self.c[1])
        self.assertEqual(p.post("/api/p/consent", {"choice": "no"}).json["state"], "no")
        p.post("/api/p/lesson/next")
        self.ask(p, "ako začať?")
        self.ask(p, "   ")
        self.ask(p, "neskoro", clientId="n-1", undelivered=True)
        pseud = self.room(self.sid).pseudonym(self.c[1])
        self.assertEqual([x for x in lines(self.log) if x.get("pseudonym") == pseud], [])

    def test_metrics_read_only_the_answered_prompts(self):
        self.lesson()
        p = self.pupil()
        self.ask(p, "myslím si, že b bude 5, lebo sa kopíruje hodnota")
        self.ask(p, "a teraz?")                                   # too soon
        self.ask(p, "   ")
        self.ask(p, "hm", task="U99")
        self.ask(p, "neskoro", clientId="m-1", undelivered=True)
        self.assertEqual(len(self.unanswered()), 4)
        self.w.ctx.runs.flush()
        doc = json.loads((self.w.ctx.runs.root / self.w.ctx.store.part_folder(self.sid, "lesson")
                          / f"{self.c[0]}.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["measures"]["n_prompts"], 1)
        sent = self.recs("prompt")[-1]                             # the one that counts
        self.assertEqual(doc["measures"]["peqi"], peqi_live.WEIGHTS[sent["peqiLevel"]])
        self.assertEqual(sum(r["kind"] == "prompt_unanswered" for r in doc["records"]), 4)


# =========================================================================
class TestLateDelivery(PromptBase):
    def test_written_once_by_its_id(self):
        self.lesson()
        p = self.pupil()
        r = self.ask(p, "čo je premenná?", clientId="x-1", undelivered=True, askedAt=MS)
        self.assertEqual(r.json, {"logged": True})
        u = self.unanswered()[-1]
        self.assertEqual((u["reason"], u["promptText"], u["clientId"]),
                         ("offline", "čo je premenná?", "x-1"))
        self.assertEqual(u["askedAt"], _client_time(MS))
        self.assertEqual(self.ask(p, "čo je premenná?", clientId="x-1", undelivered=True).json,
                         {"logged": False, "duplicate": True})
        self.assertEqual(len(self.unanswered()), 1)
        self.assertEqual(self.rec.calls, [])                       # never answered

    def test_a_prompt_that_did_arrive_is_not_written_again(self):
        self.lesson()
        p = self.pupil()
        self.assertEqual(self.ask(p, "ako začať?", clientId="y-1").status, 200)
        r = self.ask(p, "ako začať?", clientId="y-1", undelivered=True)
        self.assertEqual(r.json, {"logged": False, "duplicate": True})
        self.rested()
        self.assertEqual(self.ask(p, "a teraz?", clientId="y-2").status, 200)
        self.assertEqual(self.unanswered(), [])

    def test_without_an_id_or_with_a_bad_one_it_is_written(self):
        self.lesson()
        p = self.pupil()
        self.assertEqual(self.ask(p, "bez id", undelivered=True).json, {"logged": True})
        self.assertEqual(self.ask(p, "zlé id", clientId="zlé id!", undelivered=True,
                                  askedAt="včera").json, {"logged": True})
        a, b = self.unanswered()
        self.assertNotIn("clientId", a)
        self.assertNotIn("clientId", b)
        self.assertNotIn("askedAt", b)

    def test_in_any_part_and_condition(self):
        self.lesson()
        p = self.pupil()
        self.part(self.sid, "I1-T3")
        self.assertEqual(self.ask(p, "počas testu doručená", clientId="z-1",
                                  undelivered=True).json, {"logged": True})
        self.assertEqual(self.unanswered()[-1]["reason"], "offline")
        self.assertEqual(self.recs("guard_violation"), [])         # not an attempt to use it

    def test_survives_a_restart(self):
        self.lesson()
        p = self.pupil()
        self.ask(p, "ako začať?", clientId="r-1")
        self.ask(p, "a teraz?", clientId="r-2")                    # too soon: unanswered
        self.w.restart()
        self.t.app = self.w.app
        q = self.w.pupil(self.s["joinCode"], self.c[0])
        for cid in ("r-1", "r-2"):
            self.assertEqual(self.ask(q, "x", clientId=cid, undelivered=True).json,
                             {"logged": False, "duplicate": True})
        self.assertEqual(self.ask(q, "x", clientId="r-3", undelivered=True).json, {"logged": True})

    def test_client_time(self):
        self.assertEqual(_client_time(MS), "2025-12-06T05:46:40+00:00")
        self.assertEqual(_client_time(str(MS)), "2025-12-06T05:46:40+00:00")
        for bad in (None, "", "včera", 0, -5, 10, (time.time() + 3 * 86400) * 1000, [MS]):
            with self.subTest(bad=bad):
                self.assertIsNone(_client_time(bad))


# =========================================================================
class TestPromptFiles(PromptBase):
    def test_every_prompt_of_the_lesson_in_one_list(self):
        self.lesson()
        p, q = self.pupil(0), self.pupil(1)
        self.ask(p, "prečo input vracia text?", clientId="a-1")
        self.rested(0)
        self.ask(p, "Už nechcem žiť.")                             # the crisis filter
        self.rested(0)
        self.ask(p, "hm", task="U99")
        self.ask(p, "stratená", clientId="a-4", undelivered=True, askedAt=MS)
        self.ask(q, "   ")
        doc, txt, d = self.prompt_file()
        items = doc["items"]
        self.assertEqual(doc["prompts"], 5)
        self.assertEqual(doc["pupils"], 2)
        self.assertEqual([i["n"] for i in items], [1, 2, 3, 4, 5])
        self.assertEqual([i["code"] for i in items], sorted([self.c[0]] * 4 + [self.c[1]]))
        mine = [i for i in items if i["code"] == self.c[0]]
        self.assertEqual([(i["text"], i["outcome"], i["detail"]) for i in mine],
                         [("prečo input vracia text?", "answered", None),
                          ("Už nechcem žiť.", "blocked", "crisis"),
                          ("hm", "not_received", "unknown_task"),
                          ("stratená", "undelivered", "offline")])
        self.assertEqual(mine[0]["turn"], 1)
        self.assertTrue(mine[0]["reachedAssistant"])
        self.assertFalse(mine[2]["reachedAssistant"])
        self.assertEqual(mine[0]["peqiLive"], "L2")
        self.assertEqual(mine[3]["askedAt"][:10], "2025-12-06")
        self.assertEqual(doc["byOutcome"], {"answered": 1, "blocked": 1, "not_received": 2,
                                            "undelivered": 1})
        self.assertEqual((doc["condition"], doc["part"]["type"]), ("A", "LESSON"))
        # the text file: the same prompts, in words
        for s in ("OTÁZKY ŽIAKOV ASISTENTOVI", "podmienka:  A (adaptívna AI)",
                  "spolu:      5 otázok od 2 žiakov", f"{self.c[0]}   (4 otázky)",
                  f"{self.c[1]}   (1 otázka)", "prečo input vracia text?", "zodpovedaná",
                  "zablokovaná filtrom: krízová správa", "neprijatá: neznáma úloha",
                  "neodoslaná pre výpadok spojenia", "(položená ", "(prázdna)",
                  "neprijatá: prázdna správa", "1. otázka k úlohe", "PEQI L2"):
            self.assertIn(s, txt)
        part = json.loads((d / "_PART.json").read_text(encoding="utf-8"))
        self.assertEqual((part["prompts"], part["promptFiles"]), (5, ["_PROMPTS.json", "_PROMPTS.txt"]))
        self.assertEqual(part["pupilFiles"], sorted([f"{self.c[0]}.json", f"{self.c[1]}.json"]))

    def test_a_k_lesson_has_the_list_too(self):
        self.lesson(topic="F1")
        p = self.pupil()
        self.ask(p, "pomôž mi")
        doc, txt, _ = self.prompt_file()
        self.assertEqual([(i["outcome"], i["detail"]) for i in doc["items"]],
                         [("not_received", "no_assistant")])
        self.assertIn("neprijatá: na hodine bez AI (K) asistent nie je", txt)
        self.assertIn("spolu:      1 otázka od 1 žiaka", txt)

    def test_a_lesson_without_prompts(self):
        self.lesson()
        self.pupil()
        doc, txt, _ = self.prompt_file()
        self.assertEqual((doc["prompts"], doc["items"]), (0, []))
        self.assertIn("spolu:      0 otázok od 0 žiakov", txt)

    def test_withdrawal_takes_the_prompts_away(self):
        self.lesson()
        p, q = self.pupil(0), self.pupil(1)
        self.ask(p, "ako začať?")
        self.ask(q, "a ja?")
        self.assertEqual(self.prompt_file()[0]["prompts"], 2)
        self.assertTrue(p.post("/api/p/consent", {"choice": "no"}).json["purged"])
        doc, txt, _ = self.prompt_file()
        self.assertEqual([i["code"] for i in doc["items"]], [self.c[1]])
        self.assertNotIn("ako začať?", txt)

    def test_rebuilt_from_the_journal(self):
        self.lesson()
        self.ask(self.pupil(), "ako začať?")
        _, _, d = self.prompt_file()
        (d / "_PROMPTS.json").unlink()
        (d / "_PROMPTS.txt").unlink()
        self.w.ctx.runs.rebuild()
        doc, _, _ = self.prompt_file()
        self.assertEqual(doc["prompts"], 1)

    def test_in_the_export(self):
        self.lesson()
        self.ask(self.pupil(), "ako začať?")
        r = self.w.staff("ADMIN").get("/api/a/export.zip")
        self.assertEqual(r.status, 200)
        z = zipfile.ZipFile(io.BytesIO(r.body))
        names = z.namelist()
        lesson = Path(self.w.ctx.store.part_folder(self.sid, "lesson")).as_posix()
        for f in ("_PROMPTS.json", "_PROMPTS.txt"):
            self.assertIn(f"{lesson}/{f}", names)
        self.assertIn("_PROMPTS.txt", z.read("CITAJ-MA.txt").decode("utf-8"))

    def test_the_data_check_knows_the_kind(self):
        self.assertIn("prompt_unanswered", datacheck.LESSON_KINDS)
        self.lesson()
        self.ask(self.pupil(), "   ")
        rep = datacheck.Report()
        datacheck.check_lesson(self.log, rep)
        self.assertFalse([w for w in rep.warnings if "neznámy druh" in w], rep.warnings)
        self.assertTrue(any("otázky, ktoré asistent nedostal: 1" in n for n in rep.notes), rep.notes)


# =========================================================================
def _e(kind, t, **f):
    return dict(kind=kind, timestamp=f"2026-12-16T09:{t}+00:00", eventId=f"e-{kind}-{t}", **f)


class TestPromptList(unittest.TestCase):
    """runs.prompt_items on journals: joined by promptId, and the older journals
    without it by the order of the pupil's records."""

    def test_old_journal_without_prompt_ids(self):
        evs = [
            _e("prompt", "00:00", taskId="U1", promptText="a", turn=1, peqiLevel="L1"),
            _e("safety", "00:01", stage="output", category="link"),
            _e("guard_violation", "00:02", violations=["contains_reference_answer"]),
            _e("assistant_reply", "00:03", guarded=True),
            _e("prompt", "01:00", taskId="U1", promptText="b", turn=2, peqiLevel="L0"),
            _e("provider_error", "01:01", detail="limit_pupil"),
            _e("prompt", "02:00", taskId="U2", promptText="c", turn=1, peqiLevel="X"),
            _e("provider_error", "02:01", detail="timeout"),
            _e("prompt", "03:00", taskId="U2", promptText="d", turn=2, peqiLevel="L2"),
            _e("safety", "03:01", stage="input", action="block", category="drugs"),
            _e("prompt", "04:00", taskId="U3", promptText="e", turn=1, peqiLevel="L2"),
            _e("safety", "04:01", stage="model", action="refusal", category="?"),
            _e("assistant_reply", "04:02", guarded=False),
            _e("prompt", "05:00", taskId="U3", promptText="f", turn=2, peqiLevel="L3"),
            # later: the assistant asked for in a test -- not a prompt's end
            _e("guard_violation", "06:00", reason="assistant_requested_outside_lesson"),
        ]
        items = rn.prompt_items({"p1": evs}, {"p1": "GY-AAAAA-A"})
        got = [(i["text"], i["outcome"], i["detail"], i["flags"]) for i in items]
        self.assertEqual(got, [
            ("a", "answered", None, ["filtered", "guarded"]),
            ("b", "limit", "limit_pupil", []),
            ("c", "error", "timeout", []),
            ("d", "blocked", "drugs", []),
            ("e", "answered", None, ["declined"]),
            ("f", "no_reply_recorded", None, []),
        ])
        self.assertEqual(items[0]["outcomeText"],
                         "zodpovedaná (filter upravil odpoveď; strážca nahradil hotové riešenie)")
        self.assertEqual(items[1]["outcomeText"], "bez odpovede: nad limit asistenta (limit_pupil)")
        self.assertEqual(items[3]["outcomeText"], "zablokovaná filtrom: zakázaná téma (drugs)")
        self.assertEqual(items[5]["outcomeText"], "bez záznamu odpovede")
        self.assertTrue(all(i["code"] == "GY-AAAAA-A" for i in items))

    def test_joined_by_prompt_id(self):
        a = _e("prompt", "00:00", taskId="U1", promptText="a")
        b = _e("prompt", "00:05", taskId="U1", promptText="b")
        evs = [a, b,
               _e("assistant_reply", "00:09", guarded=False, promptId=b["eventId"]),
               _e("provider_error", "00:10", detail="timeout", promptId=a["eventId"])]
        items = rn.prompt_items({"p1": evs}, {})
        self.assertEqual([(i["text"], i["outcome"]) for i in items],
                         [("a", "error"), ("b", "answered")])
        self.assertEqual(items[0]["code"], "p1")                   # no code: the pseudonym

    def test_unknown_reason_and_order(self):
        evs = {"p2": [_e("prompt_unanswered", "00:09", promptText="z", reason="nove")],
               "p1": [_e("prompt_unanswered", "00:05", promptText="y", reason="busy"),
                      _e("prompt_unanswered", "00:01", promptText="x", reason="offline",
                         askedAt="2026-12-16T08:59:00+00:00")]}
        items = rn.prompt_items(evs, {"p1": "GY-B", "p2": "GY-A"})
        self.assertEqual([(i["n"], i["code"], i["text"]) for i in items],
                         [(1, "GY-A", "z"), (2, "GY-B", "x"), (3, "GY-B", "y")])
        self.assertEqual(items[0]["outcomeText"], "neprijatá (nove)")
        self.assertIsNotNone(items[1]["askedAt"])

    def test_plural(self):
        self.assertEqual([rn._otazky(n) for n in (0, 1, 2, 4, 5, 21)],
                         ["0 otázok", "1 otázka", "2 otázky", "4 otázky", "5 otázok", "21 otázok"])


if __name__ == "__main__":
    unittest.main()

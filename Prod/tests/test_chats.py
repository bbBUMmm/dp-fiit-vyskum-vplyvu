"""The assistant's answers are written with their text, and every pupil has one
file with all their conversations: RUNS/<run>/CLASS_<label>/CHATS/<code>.txt
(to read) and <code>.json (for a program), _INDEX.txt for the class.

What the pupil saw is `replyText`: the model's reply after the output filter
and A's guard (`assistant_reply`), the crisis or refusal text (`safety` input),
the limit or failure text (`provider_error`), the gate's feedback
(`self_explanation`). When a filter or the guard changed the model's text, the
model's own text is `modelText`.
"""
from __future__ import annotations

import io
import json
import unittest
import zipfile

import support  # noqa: F401  (puts Prod and app/core on the path)
from support import World, release_all

import consent as cs                                  # noqa: E402  (app/core)
import providers                                      # noqa: E402
from app import runs as rn                            # noqa: E402
from app.assistant import Layered                     # noqa: E402
from app.budget import LIMIT_TEXT                     # noqa: E402
from app.lesson import UNAVAILABLE_TEXT               # noqa: E402
from test_app import Base, lines                      # noqa: E402
from test_assistant import claude                     # noqa: E402

MS = 1_765_000_000_000          # a plausible askedAt (milliseconds), December 2025
GUARD_TEXT = "Skúsme to inak."


class Seq(providers.Provider):
    """A model that answers the given texts in turn."""
    name = "seq"

    def __init__(self, *texts, error=None):
        self.texts, self.error, self.calls = list(texts), error, []

    def complete(self, messages, max_tokens=300):
        self.calls.append(messages)
        text = self.texts.pop(0) if self.texts else "Čo už vieš?"
        return providers.Reply("" if self.error else text, "seq", "seq-1", 7, self.error)


class ChatBase(Base):
    def setUp(self):
        super().setUp()
        self.c = self.codes(n=3)

    def start(self, topic="I1", condition="A", provider=None):
        s = self.session(topic=topic, condition=condition)
        self.part(s["id"], "lesson")
        room = self.room(s["id"]).lesson
        room.provider = provider or Seq()
        return s, room

    def join(self, s, i=0):
        p = self.pupil_yes(s["joinCode"], self.c[i])
        return p, p.post("/api/p/lesson/next").json["taskId"]

    @staticmethod
    def rested(room):
        """Past ASK_MIN_INTERVAL for every pupil, without sleeping."""
        for st in room.pupils.values():
            st.last_ask = 0

    def ask(self, room, p, task, text, **extra):
        self.rested(room)
        return p.post("/api/p/lesson/ask", dict(taskId=task, prompt=text, **extra))

    def recs(self, s, kind):
        return [x for x in lines(self.school_dir() / f"events_{s['id']}.jsonl")
                if x["kind"] == kind]

    def chats(self, cls="CLASS_2.A"):
        self.w.ctx.runs.flush()
        runs = [x for x in self.w.ctx.runs.root.iterdir() if x.name.startswith("prod_run_")]
        return runs[0] / cls / rn.CHATS_DIR

    def chat(self, i=0):
        d = self.chats()
        code = self.c[i]
        return (json.loads((d / f"{code}.json").read_text(encoding="utf-8")),
                (d / f"{code}.txt").read_text(encoding="utf-8"))


# =========================================================================
class TestReplyRecords(ChatBase):
    def test_the_reply_as_the_pupil_saw_it(self):
        s, room = self.start(provider=Seq("Čo sa stane s b, keď zmeníš a?"))
        p, task = self.join(s)
        r = self.ask(room, p, task, "prečo sa do b uloží 5?")
        rep = self.recs(s, "assistant_reply")[-1]
        self.assertEqual(rep["replyText"], r.json["text"])
        self.assertEqual(rep["replyText"], "Čo sa stane s b, keď zmeníš a?")
        self.assertNotIn("modelText", rep)
        self.assertNotIn("stopReason", rep)
        self.assertEqual(rep["promptId"], self.recs(s, "prompt")[-1]["eventId"])
        self.assertIn(rep["hintLevel"], (1, 2, 3, 4))                     # A: what it was written for
        self.assertTrue(0.0 <= rep["mastery"] <= 1.0)

    def test_g_has_no_hint_level(self):
        s, room = self.start(topic="M1", condition="G", provider=Seq("S = a · v."))
        p, task = self.join(s)
        self.ask(room, p, task, "aký je vzorec?")
        rep = self.recs(s, "assistant_reply")[-1]
        self.assertEqual(rep["replyText"], "S = a · v.")
        self.assertNotIn("hintLevel", rep)
        self.assertNotIn("mastery", rep)

    def test_the_guard_keeps_what_the_model_wrote(self):
        s, room = self.start()
        p, task = self.join(s)
        answer = room.by_id[task].answer
        room.provider = Seq(f"Výsledok je {answer}.")
        r = self.ask(room, p, task, "daj mi výsledok")
        rep = self.recs(s, "assistant_reply")[-1]
        self.assertTrue(r.json["text"].startswith(GUARD_TEXT))
        self.assertEqual((rep["replyText"], rep["modelText"]), (r.json["text"], f"Výsledok je {answer}."))
        self.assertTrue(rep["guarded"])
        g = self.recs(s, "guard_violation")[-1]
        self.assertEqual(g["promptId"], rep["promptId"])

    def test_the_output_filter_keeps_what_the_model_wrote(self):
        s, room = self.start(topic="M1", condition="G",
                             provider=Seq("Pozri si https://example.com/riesenie.", "Tu je porno odkaz."))
        p, task = self.join(s)
        r = self.ask(room, p, task, "kde to nájdem?")
        rep = self.recs(s, "assistant_reply")[-1]
        self.assertIn("[odkaz odstránený]", rep["replyText"])
        self.assertEqual(rep["replyText"], r.json["text"])
        self.assertEqual(rep["modelText"], "Pozri si https://example.com/riesenie.")
        r = self.ask(room, p, task, "a ešte?")
        rep = self.recs(s, "assistant_reply")[-1]
        self.assertEqual((rep["replyText"], rep["modelText"]),
                         (self.w.ctx.assistant_setup.refusal, "Tu je porno odkaz."))

    def test_what_the_pupil_got_instead_of_an_answer(self):
        s, room = self.start()
        p, task = self.join(s)
        r = self.ask(room, p, task, "Už nechcem žiť.")
        blocked = self.recs(s, "safety")[-1]
        self.assertEqual((blocked["stage"], blocked["replyText"]), ("input", r.json["text"]))
        self.assertIn("116 111", blocked["replyText"])
        room.provider = Seq(error="timeout")
        r = self.ask(room, p, task, "ako začať?")
        err = self.recs(s, "provider_error")[-1]
        self.assertEqual((err["detail"], err["replyText"], r.json["text"]),
                         ("timeout", UNAVAILABLE_TEXT, UNAVAILABLE_TEXT))
        self.assertEqual(self.recs(s, "assistant_reply"), [])

    def test_the_limit_text(self):
        w = World(assistant={"provider": "echo", "per_pupil_session_limit": 1})
        try:
            t = w.staff("UCITEL")
            code = t.post("/api/t/classes/GY-2A/codes", {"count": 1}).json["codes"][0]
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1",
                                           "condition": "A"}).json["session"]
            t.post(f"/api/t/sessions/{s['id']}/part", {"part": "lesson"})
            release_all(t, s['id'])
            p = w.pupil(s["joinCode"], code)
            p.post("/api/p/consent", {"choice": "yes"})
            task = p.post("/api/p/lesson/next").json["taskId"]
            room = w.ctx.registry.open[s["id"]].lesson
            p.post("/api/p/lesson/ask", {"taskId": task, "prompt": "ako začať?"})
            self.rested(room)
            r = p.post("/api/p/lesson/ask", {"taskId": task, "prompt": "a ďalej?"})
            log = w.ctx.data_dir / "schools" / "GY" / f"events_{s['id']}.jsonl"
            err = [x for x in lines(log) if x["kind"] == "provider_error"][-1]
            self.assertEqual((err["detail"], err["replyText"], r.json["text"]),
                             ("limit_pupil", LIMIT_TEXT, LIMIT_TEXT))
        finally:
            w.close()

    def test_the_gate_feedback(self):
        s, room = self.start()
        p, task = self.join(s)
        r = p.post("/api/p/lesson/explain", {"taskId": task, "text": "neviem"}).json
        ex = self.recs(s, "self_explanation")[-1]
        self.assertFalse(ex["accepted"])
        self.assertEqual(ex["replyText"], r["reason"])
        r = p.post("/api/p/lesson/explain", {"taskId": task, "text":
                                            "b dostane hodnotu a v tom momente, teda 5, lebo sa kopíruje číslo"}).json
        ex = self.recs(s, "self_explanation")[-1]
        self.assertTrue(ex["accepted"])
        self.assertEqual(ex["replyText"], r["reason"])

    def test_why_claude_stopped(self):
        setup = self.w.ctx.assistant_setup
        for stop, text, want in (("max_tokens", "Skús najprv", "max_tokens"),
                                 ("end_turn", "Čo už vieš?", "end_turn"),
                                 ("refusal", "", "refusal")):
            with self.subTest(stop=stop):
                s, room = self.start()
                room.provider = Layered(claude(text=text, stop=stop), setup, "A", "informatika")
                p, task = self.join(s)
                r = self.ask(room, p, task, "ako začať?")
                rep = self.recs(s, "assistant_reply")[-1]
                self.assertEqual((rep["stopReason"], rep["replyText"]), (want, r.json["text"]))
                self.t.post(f"/api/t/sessions/{s['id']}/close")

    def test_metrics_read_the_same(self):
        s, room = self.start(provider=Seq("Čo už vieš?", "A ďalej?"))
        p, task = self.join(s)
        self.ask(room, p, task, "ako začať?")
        self.ask(room, p, task, "myslím si, že b bude 5, lebo sa kopíruje hodnota")
        self.w.ctx.runs.flush()
        f = self.w.ctx.runs.root / self.w.ctx.store.part_folder(s["id"], "lesson") / f"{self.c[0]}.json"
        m = json.loads(f.read_text(encoding="utf-8"))["measures"]
        self.assertEqual((m["n_prompts"], m["n_replies"]), (2, 2))


# =========================================================================
class TestChatFiles(ChatBase):
    def three_lessons(self):
        """I1 in A (answered, guarded, filtered, crisis, too soon, late, the gate),
        F1 in K (one attempt to ask), M1 in G (running, no prompt); the second
        pupil only in I1, the third without a prompt."""
        s1, r1 = self.start()
        p, task = self.join(s1)
        answer = r1.by_id[task].answer
        r1.provider = Seq("Čo sa stane s b, keď zmeníš a?", f"Výsledok je {answer}.",
                          "Pozri si https://example.com/x.")
        self.ask(r1, p, task, "prečo sa do b uloží 5?")
        self.ask(r1, p, task, "daj mi výsledok")
        self.ask(r1, p, task, "kde sa to dá naučiť?")
        self.ask(r1, p, task, "Už nechcem žiť.")
        p.post("/api/p/lesson/ask", {"taskId": task, "prompt": "a teraz?"})       # too soon
        p.post("/api/p/lesson/attempt", {"taskId": task, "answer": "5 5", "correct": False,
                                         "confidence": 40})
        p.post("/api/p/lesson/solution", {"taskId": task})
        p.post("/api/p/lesson/explain", {"taskId": task, "text": "neviem"})
        p.post("/api/p/lesson/ask", {"taskId": task, "prompt": "stratená", "clientId": "x-1",
                                     "askedAt": MS, "undelivered": True})
        q, qtask = self.join(s1, 1)
        self.ask(r1, q, qtask, "ako začať?")
        self.join(s1, 2)
        self.t.post(f"/api/t/sessions/{s1['id']}/close")
        s2, _ = self.start(topic="F1", condition="K")
        p, task = self.join(s2)
        p.post("/api/p/lesson/ask", {"taskId": task, "prompt": "pomôž mi s periódou"})
        p.post("/api/p/lesson/skip", {"taskId": task})
        self.t.post(f"/api/t/sessions/{s2['id']}/close")
        s3, _ = self.start(topic="M1", condition="G")
        self.join(s3)
        return s1, s2, s3, answer

    def test_one_file_per_pupil_with_every_lesson(self):
        s1, s2, s3, answer = self.three_lessons()
        doc, txt = self.chat()
        store = self.w.ctx.store
        self.assertEqual(doc["code"], self.c[0])
        self.assertEqual([(x["subject"], x["condition"], x["classSession"]) for x in doc["lessons"]],
                         [("informatika", "A", s1["id"]), ("fyzika", "K", s2["id"]),
                          ("matematika", "G", s3["id"])])
        self.assertEqual([x["lessonFolder"] for x in doc["lessons"]],
                         [store.part_folder(s["id"], "lesson") for s in (s1, s2, s3)])
        prompts = [x for lesson in doc["lessons"] for x in lesson["timeline"] if x["type"] == "prompt"]
        self.assertEqual([x["n"] for x in prompts], list(range(1, 8)))         # through all lessons
        self.assertEqual((doc["prompts"], doc["replies"]), (7, 3))
        self.assertEqual([x["outcome"] for x in prompts],
                         ["answered", "answered", "answered", "blocked", "not_received",
                          "undelivered", "not_received"])
        first, guarded = prompts[0], prompts[1]
        self.assertEqual(first["reply"]["text"], "Čo sa stane s b, keď zmeníš a?")
        self.assertEqual(first["reply"]["source"], "model")
        self.assertEqual(guarded["reply"]["modelText"], f"Výsledok je {answer}.")
        self.assertIn("contains_reference_answer", guarded["guardViolations"])
        self.assertEqual(prompts[2]["outputFilter"], "link")
        self.assertEqual(prompts[3]["reply"]["source"], "input_filter")
        self.assertEqual(prompts[6]["detail"], "no_assistant")
        a, k, g = doc["lessons"]
        self.assertEqual(a["use"]["byOutcome"], {"answered": 3, "blocked": 1, "not_received": 1,
                                                 "undelivered": 1})
        self.assertEqual(a["models"], ["seq-1"])
        self.assertEqual((k["use"]["prompts"], g["use"]["prompts"]), (1, 0))
        self.assertIsNone(g["stoppedAt"])                                      # still running
        kinds = [x["type"] for x in a["timeline"]]
        for want in ("task", "prompt", "attempt", "solution_requested", "explanation"):
            self.assertIn(want, kinds)
        self.assertEqual([x["type"] for x in k["timeline"]], ["task", "prompt", "task_skipped"])
        task = a["timeline"][0]
        self.assertEqual((task["taskId"], task["answer"]), ("U1", answer))
        self.assertTrue(task["statement"])
        # the text: the same, to read
        for want in ("KONVERZÁCIE ŽIAKA S ASISTENTOM", f"žiak:       {self.c[0]}",
                     "spolu:      7 otázok, 3 odpovede asistenta", "HODINY",
                     "informatika · I1", "A (adaptívna AI)", "K (bez AI)", "G (generatívna AI)",
                     "asistent na hodine nebol; pokusy použiť ho: 1", "asistent nepoužitý",
                     "– beží", "1. INFORMATIKA · I1", "2. FYZIKA · F1", "3. MATEMATIKA · M1",
                     "--- úloha U1 (1 z ", f"(správna odpoveď: {answer})", "  ŽIAK:",
                     "    prečo sa do b uloží 5?", "  ASISTENT ", "    Čo sa stane s b, keď zmeníš a?",
                     "MODEL PÔVODNE NAPÍSAL (žiak to nevidel):", f"    Výsledok je {answer}.",
                     "    Pozri si [odkaz odstránený]", "  APLIKÁCIA ", "116 111",
                     "-> neprijatá: asistent ešte odpovedal na predchádzajúcu otázku",
                     "(položená 06.12.2025 ", "-> neodoslaná pre výpadok spojenia",
                     "-> neprijatá: na hodine bez AI (K) asistent nie je",
                     "odpoveď žiaka (3 znaky, text sa neukladá) — žiak označil: nesprávne, istota 40 %",
                     "žiak si vypýtal riešenie", "brána: neprijaté", "brána odpovedala: ",
                     "žiak úlohu preskočil", "model:      seq-1"):
            self.assertIn(want, txt)
        self.assertNotIn("model:      ", txt.split("2. FYZIKA")[1].split("3. MATEMATIKA")[0])

    def test_interventions_up_front(self):
        self.three_lessons()
        doc, txt = self.chat()
        self.assertEqual([(x["n"], x["subject"]) for x in doc["interventions"]],
                         [(2, "informatika"), (3, "informatika"), (4, "informatika")])
        notes = [x["notes"][0] for x in doc["interventions"]]
        self.assertTrue(notes[0].startswith("strážca nahradil hotové riešenie ("))
        self.assertEqual(notes[1], "filter odstránil odkaz")
        self.assertEqual(notes[2], "zablokovaná filtrom: krízová správa, žiak dostal linky pomoci")
        head = txt.split("====")[0]
        self.assertIn("ZÁSAHY OCHRANY", head)
        self.assertIn("  #2  ", head)
        self.assertIn("informatika: filter odstránil odkaz", head)
        other, other_txt = self.chat(1)
        self.assertEqual(other["interventions"], [])
        self.assertIn("ZÁSAHY OCHRANY (filter, strážca riešení, odmietnutie modelom)\n  žiadne", other_txt)

    def test_the_class_index(self):
        self.three_lessons()
        idx = (self.chats() / rn.CHATS_INDEX).read_text(encoding="utf-8")
        self.assertIn("KONVERZÁCIE S ASISTENTOM · TRIEDA 2.A", idx)
        row = next(x for x in idx.splitlines() if x.startswith(self.c[0]))
        self.assertEqual(row.split()[1:4], ["7", "3", "3"])
        self.assertIn("informatika A 6 · fyzika K 1 · matematika G 0", row)
        self.assertIn(self.c[1], idx)
        self.assertIn(self.c[2], idx)
        self.assertIn("spolu: 3 žiaci, 8 otázok, 4 odpovede, zásahy ochrany: 3", idx)
        self.assertIn(f"  {self.c[0]}  #2  ", idx)

    def test_a_pupil_who_never_asked_has_a_file(self):
        self.three_lessons()
        doc, txt = self.chat(2)
        self.assertEqual((doc["prompts"], len(doc["lessons"])), (0, 1))
        self.assertIn("asistent nepoužitý", txt)

    def test_a_prompt_in_the_lesson_list_carries_what_the_pupil_saw(self):
        s1, *_ = self.three_lessons()
        d = self.w.ctx.runs.root / self.w.ctx.store.part_folder(s1["id"], "lesson")
        doc = json.loads((d / rn.PROMPTS_JSON).read_text(encoding="utf-8"))
        mine = [x for x in doc["items"] if x["code"] == self.c[0]]
        self.assertEqual(mine[0]["reply"]["text"], "Čo sa stane s b, keď zmeníš a?")
        self.assertIn("modelText", mine[1]["reply"])
        self.assertIsNone(mine[4]["reply"])                                    # never got there
        self.assertIn("CHATS/<kód žiaka>.txt", (d / rn.PROMPTS_TXT).read_text(encoding="utf-8"))
        part = json.loads((d / rn.PART_FILE).read_text(encoding="utf-8"))
        self.assertTrue(part["chatsFolder"].endswith("/CLASS_2.A/CHATS"))

    def test_withdrawal_takes_the_lesson_out(self):
        s1, r1 = self.start(provider=Seq("Najprv si prečítaj zadanie."))
        p, task = self.join(s1)
        self.ask(r1, p, task, "ako začať v informatike?")
        self.t.post(f"/api/t/sessions/{s1['id']}/close")
        s2, r2 = self.start(topic="M1", condition="G", provider=Seq("Aký vzorec poznáš?"))
        q, task2 = self.join(s2)
        self.ask(r2, q, task2, "ako začať v matike?")
        doc, _ = self.chat()
        self.assertEqual([x["subject"] for x in doc["lessons"]], ["informatika", "matematika"])
        self.assertTrue(q.post("/api/p/consent", {"choice": "no"}).json["purged"])
        doc, txt = self.chat()
        self.assertEqual([x["subject"] for x in doc["lessons"]], ["informatika"])
        self.assertNotIn("ako začať v matike?", txt)
        self.assertIn("ako začať v informatike?", txt)

    def test_withdrawal_from_the_only_lesson_takes_the_file(self):
        s1, r1 = self.start(provider=Seq("Najprv si prečítaj zadanie."))
        p, task = self.join(s1)
        q, qtask = self.join(s1, 1)
        self.ask(r1, p, task, "ako začať?")
        self.ask(r1, q, qtask, "a ja?")
        self.assertTrue((self.chats() / f"{self.c[0]}.txt").exists())
        self.assertTrue(p.post("/api/p/consent", {"choice": "no"}).json["purged"])
        d = self.chats()
        self.assertFalse((d / f"{self.c[0]}.txt").exists())
        self.assertFalse((d / f"{self.c[0]}.json").exists())
        idx = (d / rn.CHATS_INDEX).read_text(encoding="utf-8")
        self.assertNotIn(self.c[0], idx)
        self.assertIn(self.c[1], idx)

    def test_the_researcher_deletes_a_pupil(self):
        self.three_lessons()
        self.assertTrue((self.chats() / f"{self.c[0]}.txt").exists())
        r = self.w.staff("ADMIN").post("/api/a/withdraw", {"code": self.c[0]})
        self.assertEqual(r.status, 200, r.text)
        d = self.chats()
        self.assertEqual(sorted(x.name for x in d.glob(f"{self.c[0]}*")), [])
        self.assertNotIn(self.c[0], (d / rn.CHATS_INDEX).read_text(encoding="utf-8"))
        self.assertTrue((d / f"{self.c[1]}.txt").exists())

    def test_rebuilt_from_the_journals(self):
        self.three_lessons()
        d = self.chats()
        before = json.loads((d / f"{self.c[0]}.json").read_text(encoding="utf-8"))
        for f in d.iterdir():
            f.unlink()
        d.rmdir()
        runs = self.w.ctx.runs
        runs._journals.clear()
        runs.rebuild()
        after = json.loads((d / f"{self.c[0]}.json").read_text(encoding="utf-8"))
        before.pop("writtenAt"), after.pop("writtenAt")
        self.assertEqual(before, after)
        self.assertTrue((d / rn.CHATS_INDEX).exists())

    def test_after_a_restart(self):
        s1, r1 = self.start(provider=Seq("Čo už vieš?"))
        p, task = self.join(s1)
        self.ask(r1, p, task, "ako začať?")
        self.w.ctx.runs.flush()
        self.w.restart()
        self.t.app = self.w.app
        room = self.room(s1["id"]).lesson
        room.provider = Seq("A čo ďalej?")
        q = self.w.pupil(s1["joinCode"], self.c[0])
        self.ask(room, q, task, "a ďalej?")
        doc, _ = self.chat()
        self.assertEqual([x["reply"]["text"] for x in doc["lessons"][0]["timeline"]
                          if x["type"] == "prompt"], ["Čo už vieš?", "A čo ďalej?"])

    def test_classes_and_runs_apart(self):
        s1, r1 = self.start(provider=Seq("Čo už vieš?"))
        p, task = self.join(s1)
        self.ask(r1, p, task, "v triede 2.A")
        c2 = self.codes(cid="GY-2B", n=1)[0]
        s2 = self.session(cid="GY-2B", topic="I1", condition="G")
        self.part(s2["id"], "lesson")
        room = self.room(s2["id"]).lesson
        room.provider = Seq("Inde.")
        q = self.pupil_yes(s2["joinCode"], c2)
        self.ask(room, q, q.post("/api/p/lesson/next").json["taskId"], "v triede 2.B")
        self.t.post(f"/api/t/sessions/{s1['id']}/close")
        a = self.w.staff("ADMIN")
        self.assertEqual(a.post("/api/a/test-run", {"school": "GY", "on": True}).status, 200)
        s3, r3 = self.start(topic="M1", condition="G", provider=Seq("Skúšobne."))
        p3, task3 = self.join(s3)
        self.ask(r3, p3, task3, "v testovacom behu")
        self.w.ctx.runs.flush()
        root = self.w.ctx.runs.root
        prod = next(x for x in root.iterdir() if x.name.startswith("prod_run_"))
        test = next(x for x in root.iterdir() if x.name.startswith("test_run_"))
        a_txt = (prod / "CLASS_2.A" / rn.CHATS_DIR / f"{self.c[0]}.txt").read_text(encoding="utf-8")
        b_txt = (prod / "CLASS_2.B" / rn.CHATS_DIR / f"{c2}.txt").read_text(encoding="utf-8")
        t_txt = (test / "CLASS_2.A" / rn.CHATS_DIR / f"{self.c[0]}.txt").read_text(encoding="utf-8")
        self.assertIn("v triede 2.A", a_txt)
        self.assertNotIn("v testovacom behu", a_txt)
        self.assertIn("v triede 2.B", b_txt)
        self.assertNotIn("v triede 2.A", b_txt)
        self.assertIn("v testovacom behu", t_txt)
        self.assertNotIn("v triede 2.A", t_txt)

    def test_in_the_export(self):
        self.three_lessons()
        r = self.w.staff("ADMIN").get("/api/a/export.zip")
        self.assertEqual(r.status, 200)
        z = zipfile.ZipFile(io.BytesIO(r.body))
        names = z.namelist()
        for f in (f"{self.c[0]}.txt", f"{self.c[0]}.json", rn.CHATS_INDEX):
            self.assertTrue(any(n.endswith(f"/CLASS_2.A/CHATS/{f}") for n in names), f)
        self.assertIn("CHATS/<kód žiaka>.txt", z.read("CITAJ-MA.txt").decode("utf-8"))

    def test_the_wording_of_another_content_version(self):
        s1, r1 = self.start(provider=Seq("Čo už vieš?"))
        p, task = self.join(s1)
        self.ask(r1, p, task, "ako začať?")
        self.w.ctx.store.tx([("UPDATE sessions SET content_version=? WHERE id=?",
                              ("000000000000", s1["id"]))])
        self.w.ctx.runs.touch_session(s1["id"])
        doc, txt = self.chat()
        self.assertIn("hodina bežala na verzii 000000000000", doc["lessons"][0]["tasksNote"])
        self.assertIn("   zadania:    z aktuálneho obsahu", txt)

    def test_a_failure_here_leaves_the_lesson_files_written(self):
        s1, r1 = self.start(provider=Seq("Čo už vieš?"))
        p, task = self.join(s1)
        runs = self.w.ctx.runs

        def broken(*a, **k):
            raise RuntimeError("boom")
        runs._chats = broken
        self.ask(r1, p, task, "ako začať?")
        runs.flush()
        d = runs.root / self.w.ctx.store.part_folder(s1["id"], "lesson")
        self.assertTrue((d / f"{self.c[0]}.json").exists())
        self.assertIsNone(json.loads((d / rn.PART_FILE).read_text(encoding="utf-8"))["chatsFolder"])

    def test_other_lessons_are_read_again_only_when_they_change(self):
        s1, r1 = self.start(provider=Seq("Čo už vieš?"))
        p, task = self.join(s1)
        self.ask(r1, p, task, "ako začať?")
        runs, row = self.w.ctx.runs, self.w.ctx.store.session(s1["id"])
        first = runs._chat_journal(row)
        self.assertIs(runs._chat_journal(row)[0], first[0])                    # unchanged: kept
        self.ask(r1, p, task, "a ďalej?")
        again = runs._chat_journal(row)
        self.assertIsNot(again[0], first[0])
        pseud = self.room(s1["id"]).pseudonym(self.c[0])
        self.assertEqual(sum(e["kind"] == "prompt" for e in again[0][pseud]), 2)
        self.assertTrue(again[1])                                              # its server start
        self.assertFalse(any(e["kind"] == "interaction" for e in again[0][pseud]))


# =========================================================================
def _e(kind, t, **f):
    return dict(kind=kind, timestamp=f"2026-12-16T09:{t}+00:00", eventId=f"e-{kind}-{t}", **f)


class TestOlderJournals(unittest.TestCase):
    """A journal from before the texts were written still reads."""

    def test_without_reply_texts(self):
        evs = [_e("task_shown", "00:00", taskId="U1", index=1, total=8, hintLevel=1),
               _e("prompt", "00:10", taskId="U1", promptText="a", turn=1, peqiLevel="L1"),
               _e("assistant_reply", "00:12", guarded=False, latencyMs=900, model="m"),
               _e("prompt", "00:30", taskId="U1", promptText="b", turn=2, peqiLevel="L1"),
               _e("safety", "00:31", stage="input", action="crisis", category="crisis")]
        head = dict(subject="informatika", topic=dict(id="I1", title="Python"), condition="G",
                    assistant="generative", part=dict(folder="x", startedAt=None, stoppedAt=None),
                    classSession=dict(id="s1"), versions={})
        lesson = rn.chat_lesson(head, evs, "GY-AAAAA-A", {}, ["m"])
        doc = rn.chat_doc("GY-AAAAA-A", "p1", dict(run={}, school={}, **{"class": {}},
                                                   writtenAt="now"), [lesson])
        txt = rn.chat_text(doc)
        self.assertEqual(txt.count("(text odpovede sa v tejto verzii aplikácie ešte neukladal)"), 2)
        self.assertIn("--- úloha U1 (1 z 8)", txt)
        self.assertNotIn("nápoveda", txt)                                      # G: no hint levels
        self.assertIn("hodina nezačala", txt)
        self.assertEqual([x["outcome"] for x in lesson["timeline"] if x["type"] == "prompt"],
                         ["answered", "blocked"])

    def test_plural(self):
        self.assertEqual([rn._pl(n, "odpoveď", "odpovede", "odpovedí") for n in (0, 1, 3, 5)],
                         ["0 odpovedí", "1 odpoveď", "3 odpovede", "5 odpovedí"])


class TestConsentWords(unittest.TestCase):
    def test_the_replies_are_said_to_be_recorded(self):
        for scope in ("lesson", "session"):
            with self.subTest(scope=scope):
                t = cs.text(scope)
                self.assertIn("čo napíšeš asistentovi a čo ti odpovie (ak ho na hodine máš)",
                              t["recorded"])
                self.assertFalse(any("odpovedí asistenta" in x for x in t["notRecorded"]))


if __name__ == "__main__":
    unittest.main()

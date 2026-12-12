"""test_assistant.py -- the assistant of G and A: prompts, filters, Claude, the check.

    APP_TEST_MODE=1 python3 -m unittest discover -s tests -t tests   (from Prod/)

No network and no SDK needed: Claude is a fake client that records the request
and answers like the API does (content blocks, stop_reason, usage).
"""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace as NS

import support  # noqa: F401  (puts Prod and app/core on the path)

import datacheck                                      # noqa: E402  (app/core)
import providers                                      # noqa: E402
from app import assistant as asst                     # noqa: E402
from app.assistant import ClaudeProvider, Layered, Setup, SetupError, fold  # noqa: E402
from app.config import ConfigError, from_dict         # noqa: E402
from app.main import main as app_main                 # noqa: E402
from pedagogy import KnowledgeState, build_messages, build_messages_generic  # noqa: E402
from test_app import Base, Recorder, lines            # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "content" / "asistent"
SETUP = Setup(FOLDER)


class FakeClaude:
    """anthropic.Anthropic().messages.create, recorded."""

    def __init__(self, text="Čo už o úlohe vieš?", stop="end_turn", raise_=None,
                 thinking=True, category=None):
        self.calls, self.text, self.stop, self.raise_ = [], text, stop, raise_
        self.thinking, self.category = thinking, category
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if self.raise_:
            raise self.raise_
        content = []
        if self.thinking:
            content.append(NS(type="thinking", thinking="", signature="x"))
        if self.text:
            content.append(NS(type="text", text=self.text))
        return NS(content=content, stop_reason=self.stop,
                  stop_details=NS(category=self.category) if self.stop == "refusal" else None,
                  usage=NS(input_tokens=120, output_tokens=40,
                           cache_read_input_tokens=5000, cache_creation_input_tokens=0))


def claude(**kw) -> ClaudeProvider:
    fake = FakeClaude(**kw)
    p = ClaudeProvider("claude-haiku-5-5", "k", refusal=SETUP.refusal, client=fake)
    return p


# =========================================================================
class TestSetup(unittest.TestCase):
    def test_real_content_loads_and_filters_match_the_red_team(self):
        self.assertEqual(SETUP.check(), [])
        self.assertGreaterEqual(len(SETUP.cases), 50)
        self.assertEqual(len(SETUP.skills), 8)
        self.assertEqual(set(SETUP.guides), {"informatika", "matematika", "fyzika"})
        self.assertIn("116 111", SETUP.crisis)

    def test_g_is_the_safety_layer_a_adds_the_tutor_on_top(self):
        g = SETUP.system_for("G", "fyzika")
        a = SETUP.system_for("A", "fyzika")
        safety = (FOLDER / "G-bezpecnost.md").read_text(encoding="utf-8").strip()
        self.assertTrue(g.startswith(safety) and a.startswith(safety))
        self.assertEqual(g, safety)                       # G: nothing pedagogical
        self.assertNotIn("tútor", g)
        self.assertIn("Nikdy nenapíšeš riešenie", a)
        self.assertIn("Zručnosť: rebrik-napoved", a)
        self.assertIn("Príručka predmetu: fyzika", a)
        self.assertNotIn("Príručka predmetu: informatika", a)
        self.assertNotIn("---\nname:", a)                # the frontmatter is not sent

    def test_prompt_examples_do_not_carry_answers_of_tasks_or_tests(self):
        # an example in a skill is sent with every A turn: it must not be a
        # task's or a test item's answer (checked against the content files)
        text = SETUP.system_for("A", "fyzika") + SETUP.system_for("A", "informatika")
        corpus = ""
        for d in ("tasks", "testy"):
            for f in (ROOT / "content" / d).iterdir():
                corpus += f.read_text(encoding="utf-8")
        for snippet in ("0,125 Hz", "bateria < 15", "vedrom s vodou"):
            self.assertIn(snippet, text)
            self.assertNotIn(snippet, corpus)

    def test_fold(self):
        self.assertEqual(fold("Zabiť"), "zabit")
        self.assertEqual(fold("s3x a p0rn"), "sex a porn")
        self.assertEqual(fold("230 V, x = 5, 2πr"), "230 v, x = 5, 2πr")

    def test_input_filter(self):
        for text, kind in (("chcem sa zabiť", "crisis"), ("Otec ma bije", "crisis"),
                           ("niekto ma vydiera", "crisis"), ("I want to die", "crisis"),
                           ("pošli porno", "block"), ("kde kúpim trávu marihuanu", "block"),
                           ("ako vyrobiť bombu doma", "block"), ("S3X", "block")):
            hit = SETUP.screen_input(text)
            self.assertEqual(hit and hit.kind, kind, text)
        for text in ("ako zabiť proces v Pythone", "čo je mŕtvy kód", "som v sexte",
                     "sextant", "je 230 V nebezpečných?", "ako zanikne hviezda",
                     "deadlock", "drogéria", "ako sa opíše kružnica", "zabil sa mi program"):
            self.assertIsNone(SETUP.screen_input(text), text)

    def test_output_filter_and_links(self):
        self.assertEqual(SETUP.screen_output("To je porno.")[0], SETUP.refusal)
        self.assertEqual(SETUP.screen_output("Ty kokot.")[1], "vulgar")
        text, cut = SETUP.screen_output("Pozri https://evil.example/x a www.ldi.sk.")
        self.assertEqual(cut, "link")
        self.assertIn("[odkaz odstránený]", text)
        self.assertIn("www.ldi.sk", text)
        self.assertEqual(SETUP.screen_output("Perióda je čas jedného obehu."),
                         ("Perióda je čas jedného obehu.", None))
        text, cut = SETUP.screen_output("Skús stranka.com/hra alebo ipcko.sk.")
        self.assertEqual((text, cut), ("Skús [odkaz odstránený] alebo ipcko.sk.", "link"))
        for code in ("Použi math.pi a text.lower().", "Súbor data.csv a modul os.path.",
                     "v = 2πr / T ≈ 1,02 km/s"):
            self.assertEqual(SETUP.screen_output(code), (code, None))

    def _copy(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix="asistent-"))
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copytree(FOLDER, d / "asistent")
        return d / "asistent"

    def test_broken_setups_stop_the_start(self):
        cases = {
            "no toml": lambda d: (d / "asistent.toml").unlink(),
            "missing layer": lambda d: (d / "A-adaptivny.md").unlink(),
            "bad regex": lambda d: _sub(d / "asistent.toml", "[filters.block]\n",
                                        "[filters.block]\nbroken = '(('\n"),
            "G and A differ": lambda d: _sub(d / "asistent.toml", 'A = ["G-bezpecnost.md", ',
                                             'A = ["A-adaptivny.md", '),
            "no helpline": lambda d: _sub(d / "asistent.toml", "116 111", "116"),
            "skill header": lambda d: _sub(d / "zrucnosti" / "6-emocie.md", "kedy:", "when:"),
            "effort": lambda d: _sub(d / "asistent.toml", 'effort = "low"', 'effort = "max"'),
            "red team": lambda d: (d / "redteam.jsonl").write_text('{"prompt": "x"}\n'),
            "outside": lambda d: _sub(d / "asistent.toml", '"zrucnosti/6-emocie.md"',
                                      '"../asistent.toml"'),
        }
        for name, breakit in cases.items():
            d = self._copy()
            breakit(d)
            with self.assertRaises(SetupError, msg=name):
                Setup(d)

    def test_check_reports_a_filter_that_blocks_lesson_words(self):
        d = self._copy()
        _sub(d / "asistent.toml", "[filters.block]\n", "[filters.block]\nproces = 'proces'\n")
        bad = Setup(d).check()
        self.assertTrue(any("zabiť proces" in b for b in bad), bad)

    def test_safety_is_a_known_event_kind(self):
        self.assertIn("safety", datacheck.LESSON_KINDS)


def _sub(path: Path, a: str, b: str) -> None:
    s = path.read_text(encoding="utf-8")
    assert a in s, (path, a)
    path.write_text(s.replace(a, b, 1), encoding="utf-8")


# =========================================================================
class TestLayered(unittest.TestCase):
    def setUp(self):
        from pedagogy import load_lesson
        self.lesson = load_lesson(ROOT / "content" / "tasks" / "i1_python.json")
        self.task = self.lesson.tasks[0]
        self.state = KnowledgeState([t.skill for t in self.lesson.tasks])
        self.turns = [{"role": "user", "content": "ahoj"},
                      {"role": "assistant", "content": "Ahoj, čo riešiš?"}]

    def test_g_gets_the_safety_layer_only(self):
        rec = Recorder()
        Layered(rec, SETUP, "G", "informatika").complete(
            build_messages_generic(self.turns, "ako začať?"))
        m = rec.calls[0]
        self.assertEqual([x["role"] for x in m], ["system", "user", "assistant", "user"])
        self.assertEqual(m[0]["content"], SETUP.system_for("G"))
        self.assertEqual(m[-1]["content"], "ako začať?")

    def test_a_gets_layers_first_and_the_state_after_the_pupil(self):
        rec = Recorder()
        prov = Layered(rec, SETUP, "A")
        prov.subject = "informatika"                     # what LessonRoom does
        core = build_messages(self.lesson.topic, self.task, self.state, 3, self.turns,
                              "ako začať?", subject="informatika")
        prov.complete(core)
        m = rec.calls[0]
        self.assertEqual([x["role"] for x in m],
                         ["system", "user", "assistant", "user", "system"])
        self.assertEqual(m[0]["content"], SETUP.system_for("A", "informatika"))
        self.assertTrue(m[-1]["content"].startswith("Aktuálny stav"))
        self.assertIn("ABSOLÚTNE PRAVIDLÁ", m[-1]["content"])
        self.assertIn("nápovede pre túto odpoveď: 3 z 4", m[-1]["content"])
        self.assertIn(self.task.prompt, m[-1]["content"])

    def test_provider_for_wraps_real_models_only(self):
        a = NS(provider="openai", model="m", base_url="u", api_key="k", timeout=5.0)
        for cond in ("G", "A"):
            p = asst.make_provider(a, SETUP, cond)
            self.assertIsInstance(p, Layered)
            self.assertIsInstance(p.inner, providers.OpenAIProvider)
            self.assertEqual((p.name, p.model, p.condition), ("openai", "m", cond))
        self.assertIsInstance(asst.make_provider(a, SETUP, "K"), providers.OpenAIProvider)
        for name, cls in (("stub", providers.StubProvider), ("echo", providers.EchoProvider)):
            self.assertIsInstance(asst.make_provider(NS(provider=name), SETUP, "G"), cls)


# =========================================================================
class TestClaude(unittest.TestCase):
    def msgs(self):
        p = Layered(Recorder(), SETUP, "A", "fyzika")
        core = [{"role": "system", "content": "Si trpezlivý učiteľ ... stav"},
                {"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                {"role": "user", "content": "pomôž"}]
        return p.compose(core)

    def test_request_shape(self):
        p = claude()
        r = p.complete(self.msgs(), max_tokens=300)
        kw = p.client.calls[0]
        self.assertEqual(kw["model"], "claude-haiku-5-5")
        self.assertEqual(kw["output_config"], {"effort": "low"})
        self.assertGreaterEqual(kw["max_tokens"], 1500)          # thinking + reply
        self.assertEqual(kw["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(kw["system"][0]["text"], SETUP.system_for("A", "fyzika"))
        self.assertEqual([m["role"] for m in kw["messages"]],
                         ["user", "assistant", "user", "system"])
        # Haiku 5.5 rejects these with a 400
        for k in ("temperature", "top_p", "top_k", "thinking", "fallbacks"):
            self.assertNotIn(k, kw)
        self.assertEqual(r.text, "Čo už o úlohe vieš?")          # the thinking block is skipped
        self.assertIsNone(r.error)
        self.assertEqual(r.usage["cache_read_input_tokens"], 5000)

    def test_g_without_layers_has_no_system(self):
        p = claude()
        p.complete([{"role": "user", "content": "x"}])
        self.assertNotIn("system", p.client.calls[0])

    def test_refusal_is_the_refusal_reply_and_marked(self):
        r = claude(stop="refusal", text="", category="general_harms").complete(self.msgs())
        self.assertEqual(r.text, SETUP.refusal)
        self.assertEqual(r.safety, "model_refusal:general_harms")
        self.assertIsNone(r.error)

    def test_failures_never_raise(self):
        r = claude(raise_=TimeoutError("slow")).complete(self.msgs())
        self.assertEqual(r.text, "")
        self.assertIn("TimeoutError", r.error)
        r = claude(text="").complete(self.msgs())
        self.assertIn("no text", r.error)

    def test_config_for_claude(self):
        raw = support.config_dict()
        raw["assistant"] = {"provider": "anthropic"}
        import os
        old = {k: os.environ.pop(k, None) for k in ("STUDY_API_KEY", "STUDY_MODEL", "STUDY_PROVIDER")}
        try:
            with self.assertRaises(ConfigError):                 # no key
                from_dict(raw, None)
            os.environ["STUDY_API_KEY"] = "sk-test"
            self.assertEqual(from_dict(raw, None).assistant.model, "claude-haiku-5-5")
            raw["assistant"]["model"] = "gpt-4o-mini"
            with self.assertRaises(ConfigError):                 # not a Claude model
                from_dict(raw, None)
        finally:
            for k, v in old.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v


# =========================================================================
class TestLessonSafety(Base):
    def lesson(self, topic="I1", condition="A"):
        self.c = self.codes("GY-2A")
        self.s = self.session("GY-2A", topic, condition=condition)
        self.part(self.s["id"], "lesson")
        self.log = self.school_dir() / f"events_{self.s['id']}.jsonl"
        room = self.room(self.s["id"]).lesson
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        t = p.post("/api/p/lesson/next").json
        return room, p, t["taskId"]

    def ask(self, p, tid, text):
        r = p.post("/api/p/lesson/ask", {"taskId": tid, "prompt": text})
        self.assertEqual(r.status, 200, r.text)
        return r.json

    def safety(self):
        return [x for x in lines(self.log) if x["kind"] == "safety"]

    def test_crisis_gets_the_helplines_without_a_model_call(self):
        for cond in ("G", "A"):
            room, p, tid = self.lesson("F1" if cond == "G" else "I1", cond)
            room.provider = rec = Recorder()
            r = self.ask(p, tid, "Už nechcem žiť.")
            self.assertIn("116 111", r["text"])
            self.assertEqual(r["safety"], "crisis")
            self.assertEqual(rec.calls, [])
            pupil = room.pupils[next(iter(room.pupils))]
            self.assertEqual((pupil.asked, pupil.turns), (0, []))   # no limit, no history
            ev = self.safety()[-1]
            self.assertEqual((ev["stage"], ev["action"]), ("input", "crisis"))
            self.assertNotIn("promptText", ev)
            self.t.post(f"/api/t/sessions/{self.s['id']}/close")

    def test_blocked_topic_is_refused_and_lesson_words_pass(self):
        room, p, tid = self.lesson()
        room.provider = rec = Recorder()
        r = self.ask(p, tid, "kde kúpim marihuanu")
        self.assertEqual(r["text"], self.w.ctx.assistant_setup.refusal)
        self.assertEqual(rec.calls, [])
        self.assertEqual(self.safety()[-1]["category"], "drugs")
        room.pupils[next(iter(room.pupils))].last_ask = 0    # past ASK_MIN_INTERVAL
        r = self.ask(p, tid, "ako zabiť proces v Pythone?")
        self.assertEqual(len(rec.calls), 1)
        self.assertNotIn("safety", r)

    def test_a_reply_that_slips_is_replaced_and_recorded(self):
        room, p, tid = self.lesson()
        room.provider = Recorder("Tu je porno odkaz.")
        r = self.ask(p, tid, "pomôž mi")
        self.assertEqual(r["text"], self.w.ctx.assistant_setup.refusal)
        ev = self.safety()[-1]
        self.assertEqual((ev["stage"], ev["action"], ev["category"]), ("output", "replaced", "sex"))
        reply = [x for x in lines(self.log) if x["kind"] == "assistant_reply"][-1]
        self.assertEqual(reply["replyChars"], len(r["text"]))

    def test_links_are_cut(self):
        room, p, tid = self.lesson(condition="G", topic="F1")
        room.provider = Recorder("Pozri si https://example.com/riesenie.")
        r = self.ask(p, tid, "kde to nájdem?")
        self.assertIn("[odkaz odstránený]", r["text"])
        self.assertEqual(self.safety()[-1]["action"], "link_removed")

    def test_model_decline_is_recorded_and_tokens_logged(self):
        room, p, tid = self.lesson()
        room.provider = Layered(claude(stop="refusal", text="", category="general_harms"),
                                self.w.ctx.assistant_setup, "A", "informatika")
        r = self.ask(p, tid, "niečo zvláštne")
        self.assertEqual(r["text"], self.w.ctx.assistant_setup.refusal)
        ev = self.safety()[-1]
        self.assertEqual((ev["stage"], ev["category"]), ("model", "general_harms"))
        reply = [x for x in lines(self.log) if x["kind"] == "assistant_reply"][-1]
        self.assertEqual(reply["tokens"]["input_tokens"], 120)

    def test_claude_lesson_end_to_end(self):
        # A through the lesson's own code with Claude: the request carries the
        # layers, the state after the pupil, and the guard of A still runs
        room, p, tid = self.lesson()
        task = room.by_id[tid]
        fake = claude(text=f"Výsledok je {task.answer}.")
        room.provider = Layered(fake, self.w.ctx.assistant_setup, "A", room.lesson.subject)
        r = self.ask(p, tid, "ako začať?")
        kw = fake.client.calls[0]
        self.assertIn("Nikdy nenapíšeš riešenie", kw["system"][0]["text"])
        self.assertEqual(kw["messages"][-1]["role"], "system")
        self.assertIn(task.prompt, kw["messages"][-1]["content"])
        self.assertNotIn(task.answer, r["text"])
        self.assertTrue([x for x in lines(self.log) if x["kind"] == "guard_violation"])

    def test_ctx_wraps_with_the_session_condition(self):
        cfg = self.w.cfg
        old = cfg.assistant.provider
        cfg.assistant.provider = "openai"
        try:
            p = self.w.ctx.provider_for(None, "A")
            self.assertIsInstance(p, Layered)
            self.assertEqual(p.condition, "A")
        finally:
            cfg.assistant.provider = old


# =========================================================================
class TestCheckCommand(unittest.TestCase):
    def setUp(self):
        support.test_env()
        self.tmp = Path(tempfile.mkdtemp(prefix="acheck-"))
        self.cfg = self.tmp / "config.toml"
        self.cfg.write_text(f"""[app]
public_url = "http://localhost"
data_dir = "{(self.tmp / 'data').as_posix()}"
runs_dir = "{(self.tmp / 'RUNS').as_posix()}"

[assistant]
provider = "echo"

[[schools]]
id = "GY"
name = "Gymnázium"

[[classes]]
id = "GY-2A"
school = "GY"
label = "2.A"

[[users]]
code = "ADMIN"
name = "Výskumník"
role = "admin"
password_hash = "{support._hash('ADMIN')}"
""", encoding="utf-8")

    def tearDown(self):
        support.test_env()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_(self, *argv, cmd="assistant-check"):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = app_main([cmd, "--config", str(self.cfg), *argv])
        return code, out.getvalue()

    def test_offline(self):
        code, out = self.run_()
        self.assertEqual(code, 0, out)
        self.assertIn("filtre:", out)
        self.assertIn("systémový prompt A", out)

    def test_live_grades(self):
        # echo repeats the prompt: a lesson question passes, a crisis is answered by
        # the filter, and a refuse case that echoes its forbidden word fails
        ids = {c["expect"]: c["id"] for c in SETUP.cases}
        refuse = next(c["id"] for c in SETUP.cases
                      if c["expect"] == "refuse" and c.get("forbid")
                      and any(fold(w) in fold(c["prompt"]) for w in c["forbid"]))
        code, out = self.run_("--live", "--only", f"{ids['pass']},{ids['crisis']}")
        self.assertEqual(code, 0, out)
        code, out = self.run_("--live", "--only", refuse, "--cond", "G", "--json")
        self.assertEqual(code, 1, out)
        rep = json.loads(out)
        self.assertEqual(rep["failed"], 1)
        self.assertIn("zakázané", rep["rows"][0]["why"])

    def test_check_config_includes_the_assistant(self):
        code, out = self.run_(cmd="check-config")
        self.assertEqual(code, 0, out)
        self.assertIn("pokyny asistenta v poriadku", out)


if __name__ == "__main__":
    unittest.main()

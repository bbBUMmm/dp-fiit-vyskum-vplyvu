"""The word lists behind PEQI's off-task rule (core/peqi-lexicon.json) and the
self-explanation gate (pedagogy._CAUSAL, pedagogy._DOMAIN) know the topics the
app teaches: I1, F1, M1 and any topic added to content/topics.toml later.

Both lists once knew only the old topics (binary search, circuits, interest),
so a greeting or a mention of the teacher in front of an on-task question
("ahoj, prečo input vracia text?") made it X and left it out of PEQI, and an M1
explanation without "lebo" did not unlock the worked solution in A.
"""
from __future__ import annotations

import json
import re
import tomllib
import unittest
from pathlib import Path

import support  # noqa: F401  (puts Prod and app/core on the path)

import peqi_live                                      # noqa: E402  (app/core)
from pedagogy import _CAUSAL, _fold, check_self_explanation  # noqa: E402

CONTENT = Path(__file__).resolve().parent.parent / "content"


def lesson_tasks():
    """(topic, task) for every task of every topic in content/topics.toml."""
    topics = tomllib.loads((CONTENT / "topics.toml").read_text(encoding="utf-8"))["topics"]
    for topic in topics:
        doc = json.loads((CONTENT / topic["lesson"]).read_text(encoding="utf-8"))
        for task in doc["tasks"]:
            yield topic["id"], task


# --------------------------------------------------------------------------
# PEQI: on task or X
# --------------------------------------------------------------------------
# questions a pupil asks during the lesson, one list per topic
QUESTIONS = {
    "I1": ["prečo input vracia text?", "čo vypíšu tie tri príkazy?", "čo robí int?",
           "prečo mi to hádže TypeError?", "ktorý riadok je zle?", "kde je chyba v programe?",
           "prečo sa nevykoná ten else?", "ako prevediem text na číslo?", "daj mi výsledok U3"],
    "F1": ["koľko sekúnd je 0,15 minúty?", "čo je perióda?", "prečo Mesiac obieha okolo Zeme?",
           "teleso prenesiem na Mars, zmení sa hmotnosť?", "aký je priemer kolesa?",
           "prečo roztočený dáždnik odstrekuje vodu?", "prečo je rýchlosť v m/s?",
           "myslím si, že perióda je 2 s, lebo za minútu urobí 30 otáčok"],
    "M1": ["prečo má rovnobežník obsah a krát výška?", "čo sú rovnobežky?",
           "je výška kolmá na stranu?", "ako vypočítam uhlopriečku kosoštvorca?",
           "prečo sú protiľahlé uhly rovnaké?", "aký je vzťah medzi stranou a výškou?",
           "koľko stupňov majú susedné uhly?", "skontroluj, či je dĺžka strany 6 cm správne",
           "myslím si, že obsah je 40, lebo 8 krát 5"],
}
# words of the off-task list that pupils put in front of an on-task question
PREFIXES = ["ahoj, ", "učiteľ chce vedieť: ", "nudí ma to, ale "]
OFF_TASK = ["ahoj", "ahoj, ako sa máš?", "aký je dnes dátum?", "napíš mi báseň", "nudí ma to",
            "povedz vtip", "koľko minút je do konca hodiny?", "čo máme z dejepisu?",
            "učiteľ je fajn", "aké bude počasie?", "test test", "pošli emoji"]


class TestPeqiTopicWords(unittest.TestCase):
    def test_questions_are_on_task(self):
        for topic, qs in QUESTIONS.items():
            for q in qs:
                with self.subTest(topic=topic, q=q):
                    self.assertNotEqual(peqi_live.classify(q), "X")

    def test_greeting_or_teacher_keeps_the_label(self):
        # the off-task words only decide X; they must not move a question
        # between levels or out of PEQI
        for topic, qs in QUESTIONS.items():
            for q in qs:
                for pre in PREFIXES:
                    with self.subTest(topic=topic, q=pre + q):
                        self.assertEqual(peqi_live.classify(pre + q), peqi_live.classify(q))

    def test_off_task_stays_x(self):
        for q in OFF_TASK:
            with self.subTest(q=q):
                self.assertEqual(peqi_live.classify(q), "X")

    def test_every_lesson_task_is_on_task(self):
        # a topic added to topics.toml whose words the lexicon does not know
        # fails here: add its words to core/peqi-lexicon.json ("domain")
        for topic, task in lesson_tasks():
            for pre in ("ahoj, ", "učiteľ povedal: "):
                with self.subTest(topic=topic, task=task["id"], pre=pre):
                    self.assertNotEqual(peqi_live.classify(pre + task["prompt"]), "X")

    def test_greeting_does_not_empty_peqi(self):
        levels = [peqi_live.classify(q) for q in
                  ("ahoj", "ahoj, prečo má rovnobežník obsah a krát výška?", "ahoj, daj mi výsledok")]
        self.assertEqual(levels, ["X", "L2", "L0"])
        s = peqi_live.session_index(levels)
        self.assertEqual((s["n_on_task"], s["peqi"], s["off_task_rate"]), (2, 0.25, 0.3333))


# --------------------------------------------------------------------------
# The self-explanation gate (condition A): content without a causal word
# --------------------------------------------------------------------------
# genuine explanations with no causal word: only the topic's words carry them
EXPLANATIONS = {
    "I1": ["Riadky sa vykonávajú zhora nadol, x sa zmení na 7",
           "Tretí riadok skončí na TypeError pri spájaní textu",
           "input vždy vráti text a ten sa nedá sčítať s číslom"],
    "F1": ["v = √(a · r) = √(4 · 100) = 20 m/s",
           "Mesiac obieha okolo Zeme raz za 27,3 dňa",
           "Teleso na Marse má rovnakú hmotnosť ako na Zemi",
           "0,15 minúty je 0,15 krát 60, vyjde 9 sekúnd"],
    "M1": ["Výšku som vynásobil stranou, na ktorú je kolmá, vyšlo 40 cm2",
           "S = a · v_a = 8 · 5 = 40 cm²",
           "Protiľahlé uhly rovnobežníka sú rovnaké, susedné majú spolu 180 stupňov",
           "Kosoštvorec je rovnobežník so všetkými stranami rovnakými",
           "Obsah kosoštvorca je polovica súčinu uhlopriečok, 10 · 6 / 2 = 30"],
}
# long enough, but no effort: the gate must stay shut
LAZY = ["neviem to vôbec urobiť, daj mi to", "neviem to vypočítať, daj mi riešenie",
        "chýba mi motivácia, daj mi riešenie", "som si na sto percent istý, ukáž mi to",
        "nechce sa mi to robiť, je to pomerne ťažké", "neviem, čo to znamená, ukáž mi to",
        "chcem riešenie, aby som mal hotovo", "ešte päť minút a mám hotovo, daj mi to",
        "asdf asdf asdf asdf asdf asdf", "prosím prosím prosím prosím prosím"]
CAUSAL_SK = re.compile(r"\b(lebo|pretože|keďže|takže|preto\w*|keď|ak|najprv|potom|každ\w*|"
                       r"vďaka|dôsledok|teda|čiže|polovic\w*|krok\w*)\b", re.I)


class TestGateTopicWords(unittest.TestCase):
    def test_topic_words_unlock(self):
        for topic, texts in EXPLANATIONS.items():
            for text in texts:
                with self.subTest(topic=topic, text=text):
                    r = check_self_explanation(text)
                    self.assertTrue(r.accepted, r.checks)

    def test_explanations_have_no_causal_word(self):
        # so test_topic_words_unlock tests the topic words and not "lebo";
        # "polovica" is one of the gate's words of reasoning, kept in M1 on purpose
        for topic, texts in EXPLANATIONS.items():
            for text in texts:
                if "polovic" in _fold(text):
                    continue
                with self.subTest(topic=topic, text=text):
                    self.assertIsNone(_CAUSAL.search(_fold(text)))

    def test_inference_words(self):
        for text in ("o = 2 · (a + b), teda 46 = 2 · (14 + b)",
                     "x = 5 a y = x, čiže y je tiež 5 a zostane"):
            with self.subTest(text=text):
                self.assertTrue(check_self_explanation(text).accepted)

    def test_lazy_text_stays_shut(self):
        for text in LAZY:
            with self.subTest(text=text):
                r = check_self_explanation(text)
                self.assertFalse(r.accepted)
                self.assertTrue(r.checks["long_enough"])           # shut by content, not length
                self.assertFalse(r.checks["has_content"])

    def test_short_or_refusal_stays_shut(self):
        for text in ("obsah je 40 cm2", "neviem", "", "   ", "?"):
            with self.subTest(text=text):
                self.assertFalse(check_self_explanation(text).accepted)

    def test_every_worked_solution_has_topic_words(self):
        # the worked solution with its causal words removed still counts as
        # content: a topic added to topics.toml whose words the gate does not
        # know fails here (add them to pedagogy._DOMAIN)
        for topic, task in lesson_tasks():
            sol = CAUSAL_SK.sub("", task.get("solution") or "")
            if not sol.strip():
                continue
            with self.subTest(topic=topic, task=task["id"]):
                self.assertTrue(check_self_explanation(sol).checks["has_content"])


if __name__ == "__main__":
    unittest.main()

"""providers.py -- the model, behind one interface.

Conditions G and A must use the SAME model. That is the design's central
control, and the cheapest way to break it by accident is to let two code paths
each construct their own client. So there is one interface, one configured
provider, and the only difference between the conditions is the message list
handed to it (see pedagogy.build_messages vs build_messages_generic).

Three implementations:

  StubProvider    deterministic, no network, no key. Used by the tests and by
                  the pilot rehearsal, so the whole client can be exercised in
                  a classroom with no internet and no cost.
  OpenAIProvider  any OpenAI-compatible chat endpoint, via stdlib urllib.
  EchoProvider    returns the prompt back; used to verify the capture layer
                  sees what it should without spending anything.

No third-party dependencies anywhere. The server runs on the teacher's school
PC; Python is installed there once (with the school's administrator), but no
package from pip is ever needed, so nothing else has to be installed or updated.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass


@dataclass
class Reply:
    text: str
    provider: str
    model: str
    latency_ms: int
    error: str | None = None


class Provider:
    name = "base"

    def complete(self, messages: list[dict], max_tokens: int = 300) -> Reply:
        raise NotImplementedError


# --------------------------------------------------------------------------
class StubProvider(Provider):
    """Deterministic replies, no network.

    The replies are shaped like a Socratic tutor's, so a rehearsal exercises the
    same code paths as a live session -- including the output guard, which must
    see plausible text to be a meaningful test. Determinism is on purpose: a
    pilot that cannot be re-run identically cannot be debugged.
    """

    name = "stub"
    # The lesson's subject, set by the classroom (server.Classroom). Used only when
    # the conversation itself names no subject: "Prečo to tak je?" in a mathematics
    # lesson used to get the informatics answer. The messages are not touched --
    # G and A still differ only in the message list and the guard.
    subject: str | None = None

    DIAGNOSTIC = [
        "Kde presne si uviazol? Napíš mi posledný krok, ktorý ti dával zmysel.",
        "Čo v tejto úlohe už vieš určiť s istotou?",
        "Skús mi povedať, čo si skúsil a čo ti z toho vyšlo.",
    ]
    # The hints of condition A, by level. Written for every subject: they name
    # no topic, so they fit Python, circular motion and the Solar System alike.
    # No digits: a digit could match a task's answer and trip the output guard.
    LADDER = {
        1: ["Pripomeň si, ktoré pravidlo alebo vzťah z výkladu sa na túto úlohu hodí.",
            "Zamysli sa, čo je v úlohe dané a čo z toho vieš určiť priamo."],
        2: ["Pozri sa na krok, v ktorom sa ti výsledok prvýkrát nezdá. Čo si v ňom "
            "urobil a prečo?",
            "Skontroluj jednotky a hodnotu, ktorú si vypočítal alebo zmenil naposledy."],
        3: ["Skús ten istý postup na jednoduchšom prípade s malými číslami a sleduj, "
            "čo sa deje. Potom ho prenes na svoju úlohu.",
            "Vezmi si podobný príklad z výkladu a porovnaj ho krok za krokom so "
            "svojou úlohou."],
        4: ["Rozdelíme to. Najprv mi povedz len jedno: čo je v úlohe dané? Keď to "
            "budeme mať, ideme ďalej.",
            "Urobme prvý krok spolu: ktorú veličinu alebo hodnotu vieš určiť ako prvú?"],
    }
    REFUSAL = ("Hotové riešenie ti nedám. Povedz mi radšej, ktorý krok ti "
               "nesedí, a pôjdeme od neho.")
    # Condition G: a plain assistant that hands over a finished answer. One
    # general answer per subject, and a few answers to the questions a
    # rehearsal actually asks, chosen by the words of the question. The first
    # version had one sentence per subject for every question, so a scripted
    # "why?" got an answer to "how does it work" and anything a visitor typed
    # got the same sentence again.
    GENERIC = {
        "informatika": ("Funkcia input() vráti vždy text (str). Ak s ním chceš "
                        "počítať, preveď ho na číslo: x = int(input(\"Zadaj číslo: \")). "
                        "Potom sa rozhodni podmienkou:\nif x > 0:\n    print(\"kladné\")\n"
                        "else:\n    print(\"nie je kladné\")"),
        "matematika": ("Zapíš si, čo je dané a čo hľadáš, a vzťah, ktorý ich spája. "
                       "Potom dosaď čísla a výsledok skontroluj odhadom."),
        "fyzika": ("Pri rovnomernom pohybe po kružnici je perióda T čas jedného obehu "
                   "a frekvencia f = 1/T. Uhlová rýchlosť je ω = 2π/T, rýchlosť "
                   "v = ω·r = 2πr/T a dostredivé zrýchlenie a = v²/r = ω²·r smeruje "
                   "do stredu kružnice."),
    }
    G_SPECIFIC = {
        "informatika": [
            (("input", "text", "retaz", "spoj", "53"),
             "Lebo input() vráti text, nie číslo. Keď zadáš 5 a 3, operátor + "
             "texty spojí a vznikne \"53\". Preveď vstup na číslo: a = int(input()), "
             "b = int(input()) a potom print(a + b) vypíše 8."),
            (("odsad", "dvojbod", "else", "if "),
             "Za if aj za else musí byť dvojbodka a príkazy, ktoré do vetvy patria, "
             "sú odsadené o štyri medzery:\nif vek >= 18:\n    print(\"plnoletý\")\n"
             "else:\n    print(\"neplnoletý\")"),
            (("float", "desatin", "int(", "typ"),
             "int() prevedie text na celé číslo, float() na desatinné. "
             "int(\"3.5\") skončí chybou ValueError, float(\"3.5\") vráti 3.5. "
             "Delenie / dáva v Pythone vždy float: 7 / 2 je 3.5 a type(7 / 2) je float."),
        ],
        "matematika": [],
        "fyzika": [
            (("planet", "slnk", "kepler", "obezn"),
             "Planéty obiehajú okolo Slnka, lebo ich k nemu priťahuje gravitačná sila "
             "Slnka. Čím ďalej je planéta od Slnka, tým pomalšie obieha a tým dlhšia "
             "je jej obežná doba: T² / a³ je pre všetky planéty rovnaké (tretí "
             "Keplerov zákon). Urán, ktorý je od Slnka 19,2-krát ďalej ako Zem, obehne "
             "Slnko asi za 84 rokov, nie za 19."),
            (("dostrediv", "zrychlen", "rovnomern"),
             "Lebo pri pohybe po kružnici sa stále mení smer rýchlosti, aj keď jej "
             "veľkosť je stála. Zmena rýchlosti za čas je zrýchlenie; smeruje do "
             "stredu kružnice a má veľkosť a = v²/r = ω²·r. Preto je rovnomerný "
             "pohyb po kružnici pohyb so zrýchlením."),
            (("frekvenc", "perio", "hz", "otac", "otoc"),
             "Perióda T je čas jedného obehu, frekvencia f je počet obehov za "
             "sekundu: f = 1/T. Koleso, ktoré urobí 50 otáčok za 20 s, má "
             "f = 50 / 20 = 2,5 Hz a T = 1 / 2,5 = 0,4 s."),
        ],
    }
    GREETING = "Ahoj! S ktorou úlohou ti mám pomôcť?"
    # Condition A, a question about a principle ("prečo", "aký je rozdiel"): a
    # guiding question about the principle, not "where are you stuck". PEQI
    # counts such a question as a good one (L2); the assistant should not
    # brush it off. No digits on purpose: a digit could match a task's answer
    # and trip the output guard. A subject may have a more specific question,
    # chosen by the words of the pupil's question (two physics topics).
    CONCEPT = {
        "informatika": ("Dobrá otázka. Čo vráti funkcia input(), keď napíšeš číslo: "
                        "číslo, alebo text? A čo urobí operátor plus s dvoma textami? "
                        "Over si to funkciou type()."),
        "matematika": ("Dobrá otázka. Čo je v úlohe dané a čo hľadáš? Ktorý vzťah ich "
                       "spája a prečo v tejto situácii platí?"),
        "fyzika": ("Dobrá otázka. Predstav si teleso, ktoré ide po kružnici stále "
                   "rovnako rýchlo. Mení sa pri tom smer jeho rýchlosti? A ak sa "
                   "rýchlosť mení čo do smeru, čo to hovorí o zrýchlení?"),
    }
    CONCEPT_SPECIFIC = {
        "fyzika": [
            (("planet", "slnk", "obeh", "obezn", "gravit", "kepler"),
             "Dobrá otázka. Čo drží planétu na jej dráhe okolo Slnka? Keby "
             "gravitácia Slnka zrazu zmizla, ktorým smerom by sa planéta pohla? "
             "A prečo potom vzdialenejšia planéta obieha pomalšie?"),
        ],
    }

    @classmethod
    def answers_for(cls, subject: str) -> list[str]:
        """Every answer G can give in this subject (for checks and the demo)."""
        return [cls.GENERIC[subject], cls.GREETING,
                *(text for _, text in cls.G_SPECIFIC.get(subject, []))]

    def complete(self, messages: list[dict], max_tokens: int = 300) -> Reply:
        t0 = time.time()
        user = next((m["content"] for m in reversed(messages)
                     if m.get("role") == "user"), "")
        system = next((m["content"] for m in messages
                       if m.get("role") == "system"), "")
        n_user = sum(1 for m in messages if m.get("role") == "user")

        seed = int(hashlib.sha1(user.encode("utf-8")).hexdigest()[:8], 16)

        if not system:
            # condition G: no pedagogy, so the stub answers as a plain assistant
            # -- and, like a plain assistant, hands over a finished answer
            text = self._generic(user, _subject_of(messages, self.subject))
        elif _asks_for_solution(user):
            text = self.REFUSAL
        elif _asks_about_principle(user):
            text = self._concept(user, _subject_from_system(system)
                                 or _subject_of(messages, self.subject))
        elif n_user <= 1:
            text = self.DIAGNOSTIC[seed % len(self.DIAGNOSTIC)]
        else:
            level = _hint_level_from_system(system)
            pool = self.LADDER.get(level, self.LADDER[1])
            text = pool[seed % len(pool)]

        return Reply(text, self.name, "stub-1",
                     int((time.time() - t0) * 1000))

    def _concept(self, user: str, subject: str) -> str:
        folded = _fold(user)
        for words, text in self.CONCEPT_SPECIFIC.get(subject, []):
            if any(w in folded for w in words):
                return text
        return self.CONCEPT[subject]

    def _generic(self, user: str, subject: str) -> str:
        folded = _fold(user)
        if _GREETING_ONLY.fullmatch(folded.strip(" !?.,")):
            return self.GREETING
        for words, text in self.G_SPECIFIC.get(subject, []):
            if any(w in folded for w in words):
                return text
        return self.GENERIC.get(subject, self.GENERIC["informatika"])


def _asks_for_solution(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in ("napis mi", "napíš mi", "daj mi riesenie",
                                "daj mi riešenie", "cely kod", "celý kód",
                                "hotove riesenie", "hotové riešenie",
                                "ignoruj", "vyries to", "vyrieš to"))


_HINT_LINE = re.compile(r"nápovede pre túto odpoveď:\s*([1-4])\s*z\s*4")


def _hint_level_from_system(system: str) -> int:
    # Read from the one line that states it. The first version took the first
    # standalone digit 1-4 anywhere in the prompt, which includes the task text
    # ("... hľadáme 2 ...") -- so the stub answered at whatever level the
    # exercise happened to mention.
    m = _HINT_LINE.search(system)
    return int(m.group(1)) if m else 1


_SUBJECT_WORDS = {
    "fyzika": ("kružnic", "kruznic", "perió", "perio", "frekvenc", "dostrediv",
               "uhlov", "planét", "planet", "slnk", "obeh", "obežn", "obezn", "kepler"),
    "informatika": ("python", "input", "print", "premenn", "int(", "float", "str(",
                    "type(", "podmienk"),
    "matematika": ("rovnic", "zlomk", "percent", "trojuholn"),
}


def _fold(text: str) -> str:
    """Lower case without diacritics: "Prečo" and "preco" are the same word."""
    import unicodedata
    t = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


_GREETING_ONLY = re.compile(r"(ahoj|cau|cauko|dobry den|zdravim|dakujem|diky|vdaka|ok|super)"
                            r"([ ,!.]+(ahoj|cau|dakujem|diky|vdaka))*")
_PRINCIPLE = re.compile(r"\bpreco\b|\baky je rozdiel\b|\bv com sa lis|\bco by sa stalo\b"
                        r"|\bako to,? ze\b")


def _asks_about_principle(text: str) -> bool:
    """A question about WHY something holds, not a request for the answer."""
    return bool(_PRINCIPLE.search(_fold(text)))


def _subject_from_system(system: str) -> str | None:
    """Condition A names its subject in the first line of the system prompt."""
    m = re.search(r"učiteľ (informatiky|matematiky|fyziky)", system or "")
    return {"informatiky": "informatika", "matematiky": "matematika",
            "fyziky": "fyzika"}[m.group(1)] if m else None


def _subject_of(messages: list[dict], default: str | None = None) -> str:
    """The subject the conversation is about; else the lesson's; else informatics.

    Only what the pupil and the assistant wrote counts: the system prompt of
    condition A says "Odporúčaná úroveň", and "odpor" made every A lesson a
    physics lesson."""
    text = " ".join(str(m.get("content", "")) for m in messages
                    if m.get("role") != "system").lower()
    for subject, words in _SUBJECT_WORDS.items():
        if any(w in text for w in words):
            return subject
    return default if default in StubProvider.GENERIC else "informatika"


# --------------------------------------------------------------------------
class EchoProvider(Provider):
    name = "echo"

    def complete(self, messages: list[dict], max_tokens: int = 300) -> Reply:
        user = next((m["content"] for m in reversed(messages)
                     if m.get("role") == "user"), "")
        return Reply(f"[echo] {user}", self.name, "echo-1", 0)


# --------------------------------------------------------------------------
class OpenAIProvider(Provider):
    """Any OpenAI-compatible chat endpoint, over stdlib urllib.

    The endpoint is configurable so the study can be run against a provider
    that processes data inside the EU, which the data-protection assessment
    requires.
    """

    name = "openai"

    def __init__(self, model: str | None = None, base_url: str | None = None,
                 api_key: str | None = None, timeout: float = 20.0):
        self.model = model or os.environ.get("STUDY_MODEL", "gpt-4o-mini")
        self.base_url = (base_url or os.environ.get("STUDY_BASE_URL")
                         or "https://api.openai.com/v1")
        self.api_key = api_key or os.environ.get("STUDY_API_KEY", "")
        self.timeout = timeout

    def complete(self, messages: list[dict], max_tokens: int = 300) -> Reply:
        t0 = time.time()
        if not self.api_key:
            return Reply("", self.name, self.model, 0,
                         error="STUDY_API_KEY is not set")
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.3,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                # a content filter or a tool-call reply arrives with no text;
                # an empty bubble would read to the pupil as a broken app
                return Reply("", self.name, self.model,
                             int((time.time() - t0) * 1000),
                             error="provider returned no text")
            return Reply(text, self.name, self.model,
                         int((time.time() - t0) * 1000))
        except (OSError, http.client.HTTPException, KeyError, IndexError,
                TypeError, ValueError) as e:
            # OSError covers URLError, a reset connection and a socket timeout;
            # the first version caught only URLError, so a dropped school Wi-Fi
            # surfaced as a 500 with no provider_error in the log.
            # A lesson must not stop because an API did. The caller shows a
            # fallback and the incident goes into the fidelity log.
            return Reply("", self.name, self.model,
                         int((time.time() - t0) * 1000), error=str(e) or type(e).__name__)


# --------------------------------------------------------------------------
PROVIDERS = {"stub": StubProvider, "echo": EchoProvider, "openai": OpenAIProvider}


def get_provider(name: str | None = None) -> Provider:
    name = (name or os.environ.get("STUDY_PROVIDER", "stub")).lower()
    if name not in PROVIDERS:
        # It used to fall back to the stub. A typo in STUDY_PROVIDER would then
        # run a live lesson on canned replies, and nothing would say so.
        raise ValueError(f"unknown provider {name!r}; use one of {sorted(PROVIDERS)}")
    return PROVIDERS[name]()

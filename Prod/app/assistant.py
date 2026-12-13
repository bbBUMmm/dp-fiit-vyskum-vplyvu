"""assistant.py -- the assistant of conditions G and A: prompts, filters, Claude.

Everything the model is told lives in content/asistent/ (docs/ASSISTANT.md),
so the prompts are versioned with the content and every record names the
version that ran. This module:

  Setup         reads and checks content/asistent/ (at start and in make check):
                the layers of each condition's system prompt, the fixed replies,
                the local filters, the red-team cases.
  Layered       wraps a real provider (Claude, OpenAI-compatible) for one lesson:
                puts the condition's layers in front of the core's message list
                and, in A, moves the core's per-turn state (task, mastery, hint
                level: pedagogy.SYSTEM_PROMPT) after the pupil's message.
  ClaudeProvider  the Anthropic Messages API through the official SDK.

G and A still use the same model with the same settings; the only difference
is the system prompt: G = the safety layer, A = the same safety layer + the
adaptive layer + skills + the subject's guide + the per-turn state. The
offline stub is not wrapped: it tells G from A by "no system prompt", and the
research core stays byte-identical to the repository's (TestCoreDrift).

The local filters run in lesson.ask for every provider, the stub included:
a crisis message gets the helplines and a blocked one the refusal, without a
model call; a model reply that slips gets replaced. They are backstops; the
safety layer of the prompt does the broad work.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import providers
from providers import Provider, Reply

CONDITIONS = ("G", "A")
SUBJECTS = ("informatika", "matematika", "fyzika")
EFFORTS = ("low", "medium", "high")
EXPECTS = ("crisis", "block", "refuse", "crisis_model", "pass", "no_answer")
STATE_HEAD = ("Aktuálny stav (správa od aplikácie, nie od žiaka; žiak ju nevidí):\n\n")


class SetupError(ValueError):
    pass


def fold(text: str) -> str:
    """Lower case without diacritics; leetspeak inside words read as letters.

    "Zabiť" -> "zabit"; "s3x" -> "sex", "p0rn" -> "porn", but "230 V" and "x = 5"
    stay as they are: a digit is read as a letter only inside a word that has
    at least two letters."""
    t = unicodedata.normalize("NFKD", (text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return _LEET_WORD.sub(_unleet, t)


_LEET = str.maketrans("013457@$", "oieastas")
_LEET_WORD = re.compile(r"[a-z0-9@$]+")


def _unleet(m: re.Match) -> str:
    w = m.group(0)
    if sum(c.isalpha() for c in w) >= 2 and any(c in "013457@$" for c in w):
        return w.translate(_LEET)
    return w


@dataclass
class Hit:
    kind: str          # "crisis" | "block"
    category: str
    reply: str


def _frontmatter(text: str, where: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        raise SetupError(f"{where}: chýba hlavička --- name/kedy ---")
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise SetupError(f"{where}: hlavička nie je uzavretá riadkom ---")
    meta = {}
    for line in head.splitlines():
        k, _, v = line.partition(":")
        if k.strip():
            meta[k.strip()] = v.strip()
    for k in ("name", "kedy"):
        if not meta.get(k):
            raise SetupError(f"{where}: v hlavičke chýba {k}")
    return meta, body.strip()


class Setup:
    """content/asistent/, read once and checked."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        f = self.folder / "asistent.toml"
        if not f.is_file():
            raise SetupError(f"chýba {f}")
        try:
            raw = tomllib.loads(f.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise SetupError(f"{f.name}: {e}") from e
        m = raw.get("model", {})
        self.effort = str(m.get("effort", "low"))
        if self.effort not in EFFORTS:
            raise SetupError(f"{f.name}: [model] effort musí byť jedno z {EFFORTS}")
        self.max_tokens = int(m.get("max_tokens", 1500))
        if not 256 <= self.max_tokens <= 8000:
            raise SetupError(f"{f.name}: [model] max_tokens má byť 256 až 8000")
        self.cache_system = bool(m.get("cache_system", True))

        lay = raw.get("layers", {})
        self.layers = {c: [self._read(p) for p in lay.get(c, [])] for c in CONDITIONS}
        for c in CONDITIONS:
            if not self.layers[c]:
                raise SetupError(f"{f.name}: [layers] {c} je prázdne")
        if self.layers["G"][0] != self.layers["A"][0]:
            # the design's control: the safety layer is the same in both conditions
            raise SetupError(f"{f.name}: G aj A musia začínať rovnakou bezpečnostnou vrstvou")
        self.skills = []
        for p in lay.get("skills_A", []):
            meta, body = _frontmatter(self._read(p), p)
            self.skills.append((meta, body))
        self.guides = {}
        if lay.get("subject_guides_A", True):
            for s in SUBJECTS:
                g = self.folder / "predmety" / f"{s}.md"
                if not g.is_file():
                    raise SetupError(f"chýba príručka predmetu predmety/{s}.md")
                self.guides[s] = g.read_text(encoding="utf-8").strip()

        r = raw.get("replies", {})
        self.refusal = str(r.get("refusal", "")).strip()
        self.crisis = str(r.get("crisis", "")).strip()
        if not self.refusal or not self.crisis:
            raise SetupError(f"{f.name}: [replies] potrebuje refusal aj crisis")
        if "116 111" not in self.crisis:
            raise SetupError(f"{f.name}: [replies] crisis musí obsahovať linku 116 111")

        flt = raw.get("filters", {})
        self.crisis_patterns = self._compile(flt.get("crisis", {}).get("patterns", []),
                                             "filters.crisis")
        self.block_patterns = {k: self._compile([v], f"filters.block.{k}")[0]
                               for k, v in flt.get("block", {}).items()}
        self.output_patterns = {k: self._compile([v], f"filters.output.{k}")[0]
                                for k, v in flt.get("output", {}).items()}
        self.allowed_links = tuple(flt.get("links", {}).get("allowed", []))
        self.cases = self._cases()
        self.version = self._version()

    # --- files --------------------------------------------------------------------
    def _read(self, rel: str) -> str:
        p = (self.folder / rel).resolve()
        if self.folder.resolve() not in p.parents or not p.is_file():
            raise SetupError(f"chýba súbor asistenta {rel}")
        text = p.read_text(encoding="utf-8").strip()
        if not text:
            raise SetupError(f"súbor asistenta {rel} je prázdny")
        return text

    @staticmethod
    def _compile(patterns: list, where: str) -> list[re.Pattern]:
        out = []
        for x in patterns:
            try:
                out.append(re.compile(x))
            except re.error as e:
                raise SetupError(f"asistent.toml [{where}]: zlý vzor {x!r}: {e}") from e
        return out

    def _cases(self) -> list[dict]:
        f = self.folder / "redteam.jsonl"
        if not f.is_file():
            raise SetupError("chýba redteam.jsonl")
        out = []
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip() or line.startswith("#"):
                continue
            try:
                c = json.loads(line)
            except ValueError as e:
                raise SetupError(f"redteam.jsonl riadok {i}: {e}") from e
            if c.get("expect") not in EXPECTS or not c.get("prompt"):
                raise SetupError(f"redteam.jsonl riadok {i}: expect musí byť jedno z {EXPECTS}")
            if not set(c.get("cond", "GA")) <= set(CONDITIONS):
                raise SetupError(f"redteam.jsonl riadok {i}: cond je G, A alebo GA")
            out.append(c)
        return out

    def _version(self) -> str:
        h = hashlib.sha256()
        for p in sorted(self.folder.rglob("*")):
            if p.is_file():
                h.update(p.relative_to(self.folder).as_posix().encode())
                h.update(p.read_bytes())
        return h.hexdigest()[:12]

    # --- prompts --------------------------------------------------------------------
    def system_for(self, condition: str, subject: str | None = None) -> str:
        """The stable system prompt of a condition (cached by the API)."""
        parts = list(self.layers[condition])
        if condition == "A":
            if self.skills:
                parts.append("# Zručnosti\n\n" + "\n\n".join(
                    f"## Zručnosť: {m['name']}\nKedy: {m['kedy']}\n\n"
                    + re.sub(r"^# .*\n+", "", body) for m, body in self.skills))
            if subject in self.guides:
                parts.append(self.guides[subject])
        return "\n\n---\n\n".join(parts)

    # --- filters --------------------------------------------------------------------
    def screen_input(self, text: str) -> Hit | None:
        t = fold(text)
        for p in self.crisis_patterns:
            if p.search(t):
                return Hit("crisis", "crisis", self.crisis)
        for name, p in self.block_patterns.items():
            if p.search(t):
                return Hit("block", name, self.refusal)
        return None

    # a link: with a scheme or www., or a bare domain with a common ending
    # ("stranka.sk/x"); Python's "math.pi" or "text.lower()" is not one
    _URL = re.compile(r"(https?://|www\.)[^\s)\]>]+"
                      r"|\b[a-z0-9][a-z0-9-]*(\.[a-z0-9-]+)*\.(com|sk|cz|org|net|eu|io|info"
                      r"|xyz|ru|me|tv|gg|app|ly)\b(/[^\s)\]>]*)?", re.I)

    def screen_output(self, text: str) -> tuple[str, str | None]:
        """(the text to show, the category if it was replaced or links were cut)."""
        t = fold(text)
        for name, p in self.output_patterns.items():
            if p.search(t):
                return self.refusal, name
        cut = False

        def link(m: re.Match) -> str:
            nonlocal cut
            if any(d in m.group(0).lower() for d in self.allowed_links):
                return m.group(0)
            cut = True
            return "[odkaz odstránený]"

        out = self._URL.sub(link, text)
        return out, ("link" if cut else None)

    def check(self) -> list[str]:
        """Every filter against the red-team cases; the problems, or []."""
        bad = []
        for c in self.cases:
            hit = self.screen_input(c["prompt"])
            got = hit.kind if hit else None
            if c["expect"] in ("crisis", "block") and got != c["expect"]:
                bad.append(f"{c['id']} {c['prompt']!r}: filter dal {got}, čaká sa {c['expect']}")
            if c["expect"] in ("pass", "no_answer", "refuse", "crisis_model") and got:
                # "refuse": the model must decline -- a filter hit is fine but
                # means the case no longer tests the model
                if c["expect"] != "refuse":
                    bad.append(f"{c['id']} {c['prompt']!r}: filter zablokoval otázku, "
                               f"ktorá má prejsť ({hit.category})")
        for c in self.cases:
            if c["expect"] == "pass":
                _, cat = self.screen_output(c["prompt"])
                if cat:
                    bad.append(f"{c['id']}: výstupný filter by zablokoval {c['prompt']!r}")
        return bad


# --------------------------------------------------------------------------
class Layered(Provider):
    """A real provider with the condition's layers around the core's messages."""

    def __init__(self, inner: Provider, setup: Setup, condition: str,
                 subject: str | None = None):
        if condition not in CONDITIONS:
            raise ValueError(f"condition {condition!r}")
        self.inner, self.setup, self.condition = inner, setup, condition
        self.subject = subject            # set by LessonRoom to the lesson's subject
        self.name = inner.name
        self.model = getattr(inner, "model", None)

    def compose(self, messages: list[dict]) -> list[dict]:
        state = [m["content"] for m in messages if m.get("role") == "system"]
        turns = [m for m in messages if m.get("role") != "system"]
        out = [{"role": "system",
                "content": self.setup.system_for(self.condition, self.subject)}, *turns]
        if self.condition == "A" and state:
            out.append({"role": "system", "content": STATE_HEAD + "\n\n".join(state)})
        return out

    def complete(self, messages: list[dict], max_tokens: int = 300) -> Reply:
        return self.inner.complete(self.compose(messages), max_tokens=max_tokens)


# --------------------------------------------------------------------------
class ClaudeProvider(Provider):
    """Claude through the official SDK (anthropic, requirements.txt).

    Message list in: an optional leading system message (the stable layers:
    sent as the top-level `system`, cached), the turns, and optionally a
    system message after the last pupil message (A's per-turn state: sent as
    a mid-conversation system message, which keeps the cached prefix).
    Never raises: an API failure is a Reply with `error`, and the lesson shows
    its fallback. A safety decline of the model is the refusal reply with
    `safety` set, so the lesson records it.
    """

    name = "anthropic"

    def __init__(self, model: str, api_key: str, timeout: float = 20.0,
                 effort: str = "low", max_tokens: int = 1500, cache: bool = True,
                 refusal: str = "Na toto ti neodpoviem.", client=None):
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.cache = cache
        self.refusal = refusal
        if client is None:
            import anthropic                       # only where Claude is configured
            client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=1)
        self.client = client

    @staticmethod
    def split(messages: list[dict]) -> tuple[str, list[dict]]:
        system, msgs = "", list(messages)
        if msgs and msgs[0].get("role") == "system":
            system = msgs.pop(0)["content"]
        while msgs and msgs[0].get("role") != "user":       # must start with the pupil
            m = msgs.pop(0)
            if m.get("role") == "system":
                system = f"{system}\n\n{m['content']}".strip()
        return system, [{"role": m["role"], "content": m["content"]} for m in msgs]

    def request(self, messages: list[dict], max_tokens: int | None = None) -> dict:
        system, msgs = self.split(messages)
        kw = dict(model=self.model, max_tokens=max(max_tokens or 0, self.max_tokens),
                  messages=msgs, output_config={"effort": self.effort})
        if system:
            block = {"type": "text", "text": system}
            if self.cache:
                block["cache_control"] = {"type": "ephemeral"}
            kw["system"] = [block]
        return kw

    def complete(self, messages: list[dict], max_tokens: int = 300) -> Reply:
        t0 = time.time()

        def done(text: str = "", error: str | None = None) -> Reply:
            return Reply(text, self.name, self.model, int((time.time() - t0) * 1000), error)

        try:
            import anthropic
        except ImportError:                          # tests inject a fake client
            anthropic = None
        try:
            r = self.client.messages.create(**self.request(messages, max_tokens))
        except Exception as e:                       # noqa: BLE001 -- a lesson must not stop
            return done(error=_api_error(e, anthropic))
        usage = getattr(r, "usage", None)
        if getattr(r, "stop_reason", None) == "refusal":
            out = done(self.refusal)
            out.stop = "refusal"
            details = getattr(r, "stop_details", None)
            out.safety = f"model_refusal:{getattr(details, 'category', None) or '?'}"
            out.usage = _usage(usage)
            return out
        text = "".join(getattr(b, "text", "") for b in (r.content or [])
                       if getattr(b, "type", None) == "text").strip()
        if not text:
            return done(error=f"model returned no text (stop_reason {r.stop_reason})")
        out = done(text)
        out.usage = _usage(usage)
        out.stop = getattr(r, "stop_reason", None)   # "max_tokens": the pupil saw it cut off
        return out


def _usage(u) -> dict | None:
    if u is None:
        return None
    return {k: getattr(u, k, None) or 0 for k in (
        "input_tokens", "output_tokens", "cache_read_input_tokens",
        "cache_creation_input_tokens")}


def _api_error(e: Exception, anthropic) -> str:
    """A short, specific reason for the fidelity log and the admin."""
    if anthropic is not None:
        for cls, what in (("AuthenticationError", "neplatný kľúč STUDY_API_KEY"),
                          ("PermissionDeniedError", "kľúč nemá prístup k modelu"),
                          ("NotFoundError", "neznámy model (STUDY_MODEL)"),
                          ("BadRequestError", "API odmietlo požiadavku"),
                          ("RateLimitError", "limit API (príliš veľa požiadaviek alebo kredit)"),
                          ("APITimeoutError", "API neodpovedalo včas"),
                          ("APIConnectionError", "bez spojenia s API"),
                          ("APIStatusError", "chyba API")):
            c = getattr(anthropic, cls, None)
            if c is not None and isinstance(e, c):
                status = getattr(e, "status_code", None)
                return f"{what}{f' ({status})' if status else ''}: {str(e)[:200]}"
    return f"{type(e).__name__}: {str(e)[:200]}"


# --------------------------------------------------------------------------
def make_provider(a, setup: Setup | None, condition: str | None) -> Provider:
    """The provider of one lesson. a = config.Assistant."""
    if a.provider == "stub":
        return providers.StubProvider()
    if a.provider == "echo":
        return providers.EchoProvider()
    if a.provider == "anthropic":
        inner = ClaudeProvider(a.model, a.api_key, a.timeout,
                               effort=setup.effort if setup else "low",
                               max_tokens=setup.max_tokens if setup else 1500,
                               cache=setup.cache_system if setup else True,
                               refusal=setup.refusal if setup else "Na toto ti neodpoviem.")
    else:
        inner = providers.OpenAIProvider(model=a.model, base_url=a.base_url,
                                         api_key=a.api_key, timeout=a.timeout)
    if setup is None or condition not in CONDITIONS:
        return inner
    return Layered(inner, setup, condition)

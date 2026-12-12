"""service.py -- the application context: configuration, content, database,
the open class sessions, limits, and the model provider.

`build()` is the one place that assembles them; the server, the command line
and the tests all go through it, so they run the same application.
"""
from __future__ import annotations

import time
from pathlib import Path

import linkage

from . import __version__
from .assistant import Setup, SetupError, make_provider
from .auth import RateLimiter
from .budget import Budget
from .config import Config, ConfigError
from .content import Content
from .runs import Runs
from .sessions import Registry
from .store import Store


class Ctx:
    def __init__(self, cfg: Config, content: Content, store: Store,
                 assistant_setup: Setup | None = None):
        self.cfg = cfg
        self.content = content
        # the prompts and filters of G and A (content/asistent, docs/ASSISTANT.md)
        self.assistant_setup = assistant_setup
        self.store = store
        self.version = __version__
        self.data_dir = Path(cfg.data_dir)
        self.budget = Budget(store, cfg.assistant.monthly_limit,
                             cfg.assistant.per_pupil_session_limit)
        self.limiter = RateLimiter()
        self.runs = Runs(self)
        self.registry = Registry(self)
        self.started = time.time()

    def provider_for(self, school, condition: str | None = None):
        """One provider object per lesson: the offline stub keeps the lesson's
        subject on itself, and two lessons must not share it. A real model gets
        the condition's prompt layers (assistant.Layered)."""
        return make_provider(self.cfg.assistant, self.assistant_setup, condition)


def load_assistant(cfg: Config) -> Setup:
    try:
        return Setup(Path(cfg.content_dir) / "asistent")
    except SetupError as e:
        raise ConfigError(f"asistent (content/asistent): {e}") from e


def check_salts(cfg: Config, store: Store) -> None:
    """A school's salt must never change during the study: a new salt gives every
    pupil a new pseudonym, and their lesson would no longer join their tests.
    The kit guarded the typed salt with a fingerprint in the school folder (D42); here the
    fingerprint is in the database and a different salt stops the start."""
    for sid, school in cfg.schools.items():
        fp = linkage.salt_fingerprint(school.salt)
        known = store.meta(f"salt:{sid}")
        if known is None:
            store.set_meta(f"salt:{sid}", fp)
        elif known != fp:
            raise ConfigError(
                f"soľ školy {sid} sa zmenila oproti tej, s ktorou sa zbierali údaje "
                f"(odtlačok {known}, teraz {fp}). Každý žiak by dostal nový pseudonym. "
                f"Vráťte pôvodnú soľ; ak je zmena úmyselná (nová škola s rovnakým "
                f"kódom), zmažte záznam salt:{sid} v tabuľke meta.")


def build(cfg: Config, load_sessions: bool = True) -> Ctx:
    """The application. `load_sessions=False` for a command that must not touch
    the open lessons (rebuild-runs while the server runs)."""
    data = Path(cfg.data_dir)
    data.mkdir(parents=True, exist_ok=True)
    content = Content(cfg.content_dir)
    cfg.check_topics(content.topics)
    setup = load_assistant(cfg)
    store = Store(data / "app.db")
    try:
        check_salts(cfg, store)
    except ConfigError:
        store.close()
        raise
    ctx = Ctx(cfg, content, store, setup)
    if load_sessions:
        store.tokens_prune()
        ctx.registry.load()
        # what an interrupted process had not written yet
        for sid in list(ctx.registry.open):
            ctx.runs.touch_session(sid)
        ctx.runs.flush()
    return ctx

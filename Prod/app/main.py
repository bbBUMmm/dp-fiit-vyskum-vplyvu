"""main.py -- `python -m app <command>`, inside the application's Docker image
(docker-compose.yml starts `serve`; the Makefile runs the others in the container).

    serve           run the application (default)
    check-config    load and check the configuration and all content, then exit
    hash-password   print a password hash for the configuration file
    rebuild-runs    write every file in RUNS/ again from the journal
    backup          one consistent backup of the database and the logs
    backup-loop     a backup every N hours, keeping the last N days (compose service)
    restore         put a backup back (the application must be stopped)
    live-check      send the fixed check questions once to the configured model
                    through the lesson's own code (G, A and the guard of A)
    assistant-check the prompts and filters of G and A (content/asistent); with
                    --live the red-team set through the configured model

Environment: APP_CONFIG (path to the TOML), APP_DATA_DIR, APP_RUNS_DIR
(default Prod/RUNS), APP_CONTENT_DIR, APP_HOST, APP_PORT, APP_THREADS,
TRUSTED_PROXY, STUDY_PROVIDER, STUDY_MODEL, STUDY_BASE_URL, STUDY_API_KEY (or
STUDY_API_KEY_FILE) and one salt per school: SALT_<school id> (or SALT_<id>_FILE).
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from . import __version__
from .auth import hash_password
from .config import ConfigError, load
from .content import ContentError
from .routes import build_router
from .service import build
from .web import App, StaticFiles, log

STATIC = Path(__file__).resolve().parent.parent / "static"


def make_app(cfg, quiet: bool = False):
    ctx = build(cfg)
    return App(build_router(ctx), StaticFiles(STATIC), quiet=quiet), ctx


def _utf8() -> None:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def cmd_serve(a) -> int:
    from waitress import serve                 # installed in the image (requirements.txt)
    try:
        cfg = load(a.config)
        app, ctx = make_app(cfg)
    except (ConfigError, ContentError) as e:
        log("error", "cannot start", error=str(e))
        return 2
    host = a.host or os.environ.get("APP_HOST", "0.0.0.0")
    port = int(a.port or os.environ.get("APP_PORT", "8080"))
    threads = int(os.environ.get("APP_THREADS", "48"))
    _start_janitor(ctx)
    ctx.runs.start()
    log("info", "start", version=__version__, content=ctx.content.version,
        schools=len(cfg.schools), classes=len(cfg.classes), users=len(cfg.users),
        openSessions=len(ctx.registry.open), provider=cfg.assistant.provider,
        runs=str(ctx.runs.root), host=host, port=port)
    trusted = os.environ.get("TRUSTED_PROXY", "")
    kw = dict(host=host, port=port, threads=threads, connection_limit=1000,
              channel_timeout=120, cleanup_interval=30, ident="vyskum",
              max_request_body_size=1024 * 1024)
    if trusted:
        kw.update(trusted_proxy=trusted, trusted_proxy_count=1,
                  trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto",
                                         "x-forwarded-host"},
                  clear_untrusted_proxy_headers=True)
    serve(app, **kw)
    return 0


def _start_janitor(ctx, every_s: float = 600.0) -> None:
    """Every ten minutes: close forgotten class sessions, prune expired logins."""
    import threading

    def loop():
        while True:
            time.sleep(every_s)
            try:
                ctx.registry.janitor()
                ctx.store.tokens_prune()
            except Exception as e:                # never kill the server over it
                log("error", "janitor", error=str(e))

    threading.Thread(target=loop, name="janitor", daemon=True).start()


def _n(n: int, one: str, few: str, many: str) -> str:
    """Slovak plural: 1 škola, 2-4 školy, 5+ škôl."""
    return f"{n} {one if n == 1 else few if 2 <= n <= 4 else many}"


def cmd_check(a) -> int:
    try:
        cfg = load(a.config)
        from .content import Content
        from .service import load_assistant
        c = Content(cfg.content_dir)
        cfg.check_topics(c.topics)
        setup = load_assistant(cfg)
        bad = setup.check()
        if bad:
            raise ConfigError("filtre asistenta nesedia s redteam.jsonl: " + "; ".join(bad[:5]))
    except (ConfigError, ContentError) as e:
        print(f"CHYBA: {e}")
        return 2
    print(f"konfigurácia v poriadku: {_n(len(cfg.schools), 'škola', 'školy', 'škôl')}, "
          f"{_n(len(cfg.classes), 'trieda', 'triedy', 'tried')}, "
          f"{_n(len(cfg.users), 'používateľ', 'používatelia', 'používateľov')}, "
          f"asistent {cfg.assistant.provider} ({cfg.assistant.model})")
    print(f"pokyny asistenta v poriadku (verzia {setup.version}): "
          f"{len(setup.skills)} zručností, {len(setup.cases)} red-team prípadov")
    print(f"dáta po žiakoch: {Path(cfg.runs_dir).resolve()}")
    acts = sum(len(p['activities']) for p in c.packs.values())
    print(f"obsah v poriadku (verzia {c.version}): {_n(len(c.topics), 'téma', 'témy', 'tém')}, "
          f"{_n(len(c.catalog), 'test alebo dotazník', 'testy a dotazníky', 'testov a dotazníkov')}, "
          f"{_n(len(c.banks), 'pôvodný nástroj', 'pôvodné nástroje', 'pôvodných nástrojov')}, "
          f"{_n(acts, 'aktivita', 'aktivity', 'aktivít')}")
    for sch in cfg.schools.values():
        print(f"témy školy {sch.id}: "
              + ("všetky" if sch.topics is None else ", ".join(sch.topics) or "žiadna"))
    return 0


def cmd_hash(a) -> int:
    if a.stdin:
        pw = sys.stdin.readline().rstrip("\n")
    else:
        pw = getpass.getpass("Heslo (aspoň 10 znakov): ")
        if pw != getpass.getpass("Znova: "):
            print("Heslá sa nezhodujú.")
            return 2
    try:
        print(hash_password(pw))
    except ValueError as e:
        print(f"CHYBA: {e}")
        return 2
    return 0


def cmd_rebuild_runs(a) -> int:
    """Every file in RUNS/ again from the journal and the database. Safe while
    the server runs: open lessons are not touched, files are replaced whole."""
    try:
        cfg = load(a.config)
        ctx = build(cfg, load_sessions=False)
    except (ConfigError, ContentError) as e:
        print(f"CHYBA: {e}")
        return 2
    try:
        out = ctx.runs.rebuild()
    finally:
        ctx.store.close()
    print(f"RUNS: {ctx.runs.root.resolve()} -- hodín {out['sessions']}, "
          f"súborov žiakov {out['files']}")
    return 0


def backup_once(data_dir: Path, dest: Path, keep_days: int) -> Path:
    """The database through SQLite's online backup, the logs as they are, in
    one archive. Old archives beyond `keep_days` are deleted (answer 39)."""
    from .store import Store
    dest.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = dest / f"zaloha-{stamp}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        db_copy = Path(tmp) / "app.db"
        st = Store(data_dir / "app.db")
        try:
            st.backup_to(db_copy)
        finally:
            st.close()
        with tarfile.open(target, "w:gz") as tar:
            tar.add(db_copy, arcname="app.db")
            schools = data_dir / "schools"
            if schools.is_dir():
                tar.add(schools, arcname="schools")
    cutoff = time.time() - keep_days * 86400
    for old in dest.glob("zaloha-*.tar.gz"):
        if old.stat().st_mtime < cutoff:
            old.unlink()
    return target


def cmd_backup(a) -> int:
    data = Path(a.data or os.environ.get("APP_DATA_DIR") or "data")
    t = backup_once(data, Path(a.dest), a.keep_days)
    log("info", "backup", file=str(t), bytes=t.stat().st_size)
    return 0


def restore_archive(archive: Path, data_dir: Path, force: bool = False) -> list[str]:
    """Extract a backup made by `backup_once` into `data_dir`. Existing data are
    not overwritten silently: without `force` the restore refuses; with it the
    current database and logs are first moved aside, never deleted."""
    data_dir.mkdir(parents=True, exist_ok=True)
    present = (data_dir / "app.db").exists() or (data_dir / "schools").exists()
    if present and not force:
        raise SystemExit(f"CHYBA: v {data_dir} už sú dáta. Zastavte aplikáciu a spustite "
                         f"obnovu s --force (súčasné dáta sa presunú bokom, nezmažú sa).")
    with tarfile.open(archive, "r:gz") as tar:
        members = []
        for m in tar.getmembers():
            parts = Path(m.name).parts
            if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                raise SystemExit(f"CHYBA: podozrivá položka v archíve: {m.name}")
            if m.name == "app.db" or (parts and parts[0] == "schools"):
                members.append(m)
        if not any(m.name == "app.db" for m in members):
            raise SystemExit("CHYBA: archív neobsahuje app.db; nie je to záloha tejto aplikácie")
        if present:
            aside = data_dir / f"pred-obnovou-{time.strftime('%Y%m%d-%H%M%S')}"
            aside.mkdir()
            for name in ("app.db", "app.db-wal", "app.db-shm", "schools"):
                if (data_dir / name).exists():
                    (data_dir / name).rename(aside / name)
        try:
            tar.extractall(data_dir, members=members, filter="data")
        except TypeError:                            # Python without extraction filters
            tar.extractall(data_dir, members=members)
    return [m.name for m in members]


def cmd_live_check(a) -> int:
    """The kit's live_check.py with the model from the configuration file."""
    try:
        cfg = load(a.config)
    except ConfigError as e:
        print(f"CHYBA: {e}")
        return 2
    x = cfg.assistant
    if x.provider == "anthropic":
        print("Pre Claude: python -m app assistant-check --live (make redteam)")
        return 2
    os.environ.update(STUDY_PROVIDER=x.provider, STUDY_MODEL=x.model,
                      STUDY_BASE_URL=x.base_url)
    if x.api_key:
        os.environ["STUDY_API_KEY"] = x.api_key
    import live_check
    live_check.HERE = Path(cfg.content_dir)       # the lessons are in content/tasks here
    return live_check.main(list(a.rest))


def cmd_assistant_check(a) -> int:
    try:
        cfg = load(a.config)
        from .service import load_assistant
        setup = load_assistant(cfg)
    except ConfigError as e:
        print(f"CHYBA: {e}")
        return 2
    from . import assistant_check
    return assistant_check.main(cfg, setup, list(a.rest))


def cmd_restore(a) -> int:
    data = Path(a.data or os.environ.get("APP_DATA_DIR") or "data")
    names = restore_archive(Path(a.src), data, a.force)
    log("info", "restore", archive=a.src, files=len(names), data=str(data))
    return 0


def cmd_backup_loop(a) -> int:
    data = Path(a.data or os.environ.get("APP_DATA_DIR") or "data")
    while True:
        try:
            t = backup_once(data, Path(a.dest), a.keep_days)
            log("info", "backup", file=str(t), bytes=t.stat().st_size)
        except Exception as e:                     # keep trying next time
            log("error", "backup failed", error=str(e))
        time.sleep(max(1.0, a.every_hours) * 3600)


def main(argv: list[str] | None = None) -> int:
    _utf8()
    ap = argparse.ArgumentParser(prog="python -m app", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve")
    s.add_argument("--config", default=None)
    s.add_argument("--host", default=None)
    s.add_argument("--port", default=None)
    c = sub.add_parser("check-config")
    c.add_argument("--config", default=None)
    h = sub.add_parser("hash-password")
    h.add_argument("--stdin", action="store_true", help="read the password from stdin")
    rr = sub.add_parser("rebuild-runs")
    rr.add_argument("--config", default=None)
    for name in ("backup", "backup-loop"):
        b = sub.add_parser(name)
        b.add_argument("--dest", default=os.environ.get("BACKUP_DIR", "backups"))
        b.add_argument("--data", default=None)
        b.add_argument("--keep-days", type=int, default=int(os.environ.get("BACKUP_KEEP_DAYS", "14")))
        if name == "backup-loop":
            b.add_argument("--every-hours", type=float,
                           default=float(os.environ.get("BACKUP_EVERY_HOURS", "24")))
    lc = sub.add_parser("live-check", help="other options go to live_check.py "
                                            "(--provider, --subject, --json)")
    lc.add_argument("--config", default=None)
    ac = sub.add_parser("assistant-check", help="other options: --live, --only R05,R12, "
                                                "--cond G|A, --subject, --json")
    ac.add_argument("--config", default=None)
    r = sub.add_parser("restore")
    r.add_argument("src", help="zaloha-*.tar.gz")
    r.add_argument("--data", default=None)
    r.add_argument("--force", action="store_true")
    a, rest = ap.parse_known_args(argv)
    if rest and a.cmd not in ("live-check", "assistant-check"):
        ap.error(f"neznáme voľby: {' '.join(rest)}")
    a.rest = rest
    cmd = a.cmd or "serve"
    if cmd == "serve" and not hasattr(a, "config"):
        a = ap.parse_args(["serve"] + (argv or []))
    return {"serve": cmd_serve, "check-config": cmd_check, "hash-password": cmd_hash,
            "rebuild-runs": cmd_rebuild_runs, "backup": cmd_backup,
            "backup-loop": cmd_backup_loop, "restore": cmd_restore,
            "assistant-check": cmd_assistant_check,
            "live-check": cmd_live_check}[cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

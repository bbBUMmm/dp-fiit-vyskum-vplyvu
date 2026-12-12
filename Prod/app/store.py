"""store.py -- the application's database (SQLite).

What lives here and what does not
---------------------------------
The RESEARCH RECORD stays where it always was: append-only JSON Lines, one
file per class session (`events_<session>.jsonl`) and one per test in it
(`odpovede_<session>_<form>.jsonl`), in exactly the format metrics.py,
results.py, datacheck.py and the analysis pipeline read. A database does not
replace it, because a format the analysis already trusts is worth more than
a cleaner schema.

The database holds what the old kit kept in files beside the data or in a
process's memory: which classes and codes exist, which class sessions are
open and what part they are in, the list of signed paper consents, who may
log in, an audit log, the school's own activities, and counters for the
assistant's budget. And the RUNS (runs.py): the production run of each
school and the test runs, which run every class session belongs to, and the
folder of every part that ran.

Consent: a pupil's "yes" is stored so that a restart does not ask again. A
"no" is never stored -- it was not written in the kit either, because a
record that a pupil refused is itself a record about them.

The schema is versioned (`PRAGMA user_version`) and migrated forward at
start-up; a database newer than the code refuses to open.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = [
    # ---- version 1 ---------------------------------------------------------
    """
    CREATE TABLE codes (
        code TEXT PRIMARY KEY,
        school TEXT NOT NULL,
        class_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        created_by TEXT,
        active INTEGER NOT NULL DEFAULT 1);
    CREATE INDEX codes_class ON codes(class_id);

    CREATE TABLE paper_lists (
        class_id TEXT PRIMARY KEY,
        enabled INTEGER NOT NULL,
        updated_at REAL,
        updated_by TEXT);
    CREATE TABLE paper_consent (
        class_id TEXT NOT NULL,
        code TEXT NOT NULL,
        PRIMARY KEY (class_id, code));

    CREATE TABLE sessions (
        id TEXT PRIMARY KEY,
        school TEXT NOT NULL,
        class_id TEXT NOT NULL,
        topic TEXT NOT NULL,
        subject TEXT NOT NULL,
        condition TEXT,
        period INTEGER NOT NULL DEFAULT 0,
        join_code TEXT NOT NULL,
        created_at REAL NOT NULL,
        created_by TEXT,
        closed_at REAL,
        part TEXT,
        part_started_at REAL,
        app_version TEXT,
        content_version TEXT,
        deviation TEXT);
    CREATE INDEX sessions_class ON sessions(class_id);
    CREATE INDEX sessions_open ON sessions(closed_at);

    CREATE TABLE parts (
        session_id TEXT NOT NULL,
        part TEXT NOT NULL,
        started_at REAL NOT NULL,
        stopped_at REAL,
        started_by TEXT);
    CREATE INDEX parts_session ON parts(session_id);

    CREATE TABLE consents (
        session_id TEXT NOT NULL,
        pseudonym TEXT NOT NULL,
        version TEXT,
        at REAL,
        PRIMARY KEY (session_id, pseudonym));

    CREATE TABLE sittings (
        school TEXT NOT NULL,
        pseudonym TEXT NOT NULL,
        form TEXT NOT NULL,
        session_id TEXT NOT NULL,
        finished INTEGER NOT NULL DEFAULT 0,
        at REAL,
        PRIMARY KEY (school, pseudonym, form));

    CREATE TABLE tokens (
        hash TEXT PRIMARY KEY,
        subject TEXT NOT NULL,
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL);

    CREATE TABLE audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL NOT NULL,
        actor TEXT,
        role TEXT,
        action TEXT NOT NULL,
        target TEXT,
        detail TEXT,
        ip TEXT);

    CREATE TABLE activities (
        id TEXT PRIMARY KEY,
        school TEXT NOT NULL,
        subject TEXT,
        definition TEXT NOT NULL,
        created_at REAL NOT NULL,
        created_by TEXT);

    CREATE TABLE usage (
        month TEXT PRIMARY KEY,
        calls INTEGER NOT NULL DEFAULT 0);

    CREATE TABLE checks (
        session_id TEXT PRIMARY KEY,
        at REAL NOT NULL,
        ok INTEGER NOT NULL,
        report TEXT NOT NULL);
    """,
    # ---- version 2 ---------------------------------------------------------
    """
    CREATE TABLE meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        at REAL NOT NULL);
    """,
    # ---- version 3: RUNS ---------------------------------------------------
    # One production run per school, at most one test run switched on per
    # school; every class session belongs to one run; every part that ran has
    # its folder. A sitting is unique per run: a pupil who sat the entry test
    # in a test run sits it again in the production run.
    """
    CREATE TABLE runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        school TEXT NOT NULL,
        class_id TEXT,
        folder TEXT NOT NULL UNIQUE,
        started_at REAL NOT NULL,
        started_by TEXT,
        ended_at REAL,
        ended_by TEXT);
    CREATE UNIQUE INDEX runs_one_prod ON runs(school) WHERE kind = 'prod';
    CREATE UNIQUE INDEX runs_one_test ON runs(school) WHERE kind = 'test' AND ended_at IS NULL;
    ALTER TABLE sessions ADD COLUMN run_id INTEGER;
    CREATE INDEX sessions_run ON sessions(run_id);
    CREATE TABLE part_folders (
        session_id TEXT NOT NULL,
        part TEXT NOT NULL,
        folder TEXT NOT NULL UNIQUE,
        created_at REAL NOT NULL,
        PRIMARY KEY (session_id, part));
    CREATE TABLE sittings_v3 (
        run_id INTEGER NOT NULL DEFAULT 0,
        school TEXT NOT NULL,
        pseudonym TEXT NOT NULL,
        form TEXT NOT NULL,
        session_id TEXT NOT NULL,
        finished INTEGER NOT NULL DEFAULT 0,
        at REAL,
        PRIMARY KEY (run_id, school, pseudonym, form));
    INSERT INTO sittings_v3(run_id, school, pseudonym, form, session_id, finished, at)
        SELECT 0, school, pseudonym, form, session_id, finished, at FROM sittings;
    DROP TABLE sittings;
    ALTER TABLE sittings_v3 RENAME TO sittings;
    """,
    # ---- version 4: the screen lock -----------------------------------------
    # How the session is protected, chosen by the teacher: "browser" (the lock in
    # any browser) or "seb" (Safe Exam Browser only). Who is locked is in memory
    # (lockdown.py), like the pupils' tokens.
    """
    ALTER TABLE sessions ADD COLUMN lockdown TEXT;
    """,
    # ---- version 5: the assistant's counter ---------------------------------
    # Per month, model and condition: the model calls (the monthly limit counts
    # these), the questions stopped by the input filter, the failed calls, the
    # questions over a limit, and Claude's tokens. The old monthly totals are kept
    # with model and condition "?".
    """
    CREATE TABLE assistant_usage (
        month TEXT NOT NULL,
        model TEXT NOT NULL,
        condition TEXT NOT NULL,
        calls INTEGER NOT NULL DEFAULT 0,
        blocked INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        limited INTEGER NOT NULL DEFAULT 0,
        input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0,
        cache_read_tokens INTEGER NOT NULL DEFAULT 0,
        cache_write_tokens INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (month, model, condition));
    INSERT INTO assistant_usage(month, model, condition, calls)
        SELECT month, '?', '?', calls FROM usage;
    DROP TABLE usage;
    """,
]


class StoreError(RuntimeError):
    pass


class Store:
    """One SQLite file, one connection per thread, WAL journal.

    WAL lets the dashboards read while a lesson writes; `busy_timeout` makes
    a writer wait for another instead of failing a pupil's request.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write = threading.RLock()
        self._all: list[sqlite3.Connection] = []
        self.migrate()

    # --- plumbing ----------------------------------------------------------
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(str(self.path), timeout=10, isolation_level=None,
                                check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            # WAL + NORMAL: durable against a crash of the application; a power
            # cut may lose the last commits but never corrupts the file. The
            # research record is the JSON Lines logs, synced line by line.
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=10000")
            self._local.c = c
            with self._write:
                self._all.append(c)
        return c

    def close(self) -> None:
        """Close every thread's connection (tests, shutdown)."""
        with self._write:
            for c in self._all:
                try:
                    c.close()
                except sqlite3.Error:
                    pass
            self._all.clear()
        self._local = threading.local()

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return self.conn().execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple = ()):
        r = self.conn().execute(sql, args).fetchone()
        return r

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._write:
            cur = self.conn().execute(sql, args)
            return cur.rowcount

    def tx(self, statements: list[tuple[str, tuple]]) -> None:
        """Several writes, all or nothing."""
        with self._write:
            c = self.conn()
            c.execute("BEGIN IMMEDIATE")
            try:
                for sql, args in statements:
                    c.execute(sql, args)
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise

    def migrate(self) -> int:
        with self._write:
            c = self.conn()
            v = c.execute("PRAGMA user_version").fetchone()[0]
            if v > len(SCHEMA):
                raise StoreError(f"databáza {self.path} má verziu schémy {v}, táto verzia "
                                 f"aplikácie pozná len {len(SCHEMA)}; nasaďte novšiu verziu")
            for i in range(v, len(SCHEMA)):
                c.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _split(SCHEMA[i]):
                        c.execute(stmt)
                    c.execute(f"PRAGMA user_version={i + 1}")
                    c.execute("COMMIT")
                except Exception:
                    c.execute("ROLLBACK")
                    raise
            return len(SCHEMA)

    def version(self) -> int:
        return self.conn().execute("PRAGMA user_version").fetchone()[0]

    def backup_to(self, dest: str | Path) -> None:
        """A consistent copy while the application runs (SQLite online backup)."""
        dst = sqlite3.connect(str(dest))
        try:
            with self._write:
                self.conn().backup(dst)
        finally:
            dst.close()

    # --- meta ----------------------------------------------------------------
    def meta(self, key: str) -> str | None:
        r = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return r["value"] if r else None

    def set_meta(self, key: str, value: str) -> None:
        self.x("INSERT INTO meta(key, value, at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE "
               "SET value=excluded.value, at=excluded.at", (key, value, time.time()))

    # --- codes -------------------------------------------------------------
    def add_codes(self, school: str, class_id: str, codes: list[str], by: str) -> None:
        now = time.time()
        self.tx([("INSERT INTO codes(code, school, class_id, created_at, created_by, active) "
                  "VALUES (?,?,?,?,?,1)", (c, school, class_id, now, by)) for c in codes])

    def codes_of(self, class_id: str, active_only: bool = True) -> list[sqlite3.Row]:
        sql = "SELECT * FROM codes WHERE class_id=?" + (" AND active=1" if active_only else "")
        return self.q(sql + " ORDER BY created_at, code", (class_id,))

    def code(self, code: str):
        return self.one("SELECT * FROM codes WHERE code=?", (code,))

    def all_codes(self) -> set[str]:
        return {r["code"] for r in self.q("SELECT code FROM codes")}

    def deactivate_code(self, code: str) -> int:
        return self.x("UPDATE codes SET active=0 WHERE code=?", (code,))

    # --- paper consent ------------------------------------------------------
    def paper_list(self, class_id: str) -> set[str] | None:
        """None: the class has no list (the screen is the only gate)."""
        r = self.one("SELECT enabled FROM paper_lists WHERE class_id=?", (class_id,))
        if not r or not r["enabled"]:
            return None
        return {x["code"] for x in self.q("SELECT code FROM paper_consent WHERE class_id=?",
                                          (class_id,))}

    def set_paper_list(self, class_id: str, enabled: bool, codes: list[str], by: str) -> None:
        st = [("DELETE FROM paper_consent WHERE class_id=?", (class_id,)),
              ("INSERT INTO paper_lists(class_id, enabled, updated_at, updated_by) VALUES (?,?,?,?) "
               "ON CONFLICT(class_id) DO UPDATE SET enabled=excluded.enabled, "
               "updated_at=excluded.updated_at, updated_by=excluded.updated_by",
               (class_id, 1 if enabled else 0, time.time(), by))]
        st += [("INSERT OR IGNORE INTO paper_consent(class_id, code) VALUES (?,?)", (class_id, c))
               for c in codes]
        self.tx(st)

    # --- sessions ------------------------------------------------------------
    def insert_session(self, row: dict) -> None:
        cols = ",".join(row)
        self.x(f"INSERT INTO sessions({cols}) VALUES ({','.join('?' * len(row))})",
               tuple(row.values()))

    def session(self, sid: str):
        return self.one("SELECT * FROM sessions WHERE id=?", (sid,))

    def open_sessions(self) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM sessions WHERE closed_at IS NULL ORDER BY created_at")

    def sessions_of(self, class_id: str, limit: int = 50) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM sessions WHERE class_id=? ORDER BY created_at DESC LIMIT ?",
                      (class_id, limit))

    def all_sessions(self, limit: int = 500) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?", (limit,))

    def sessions_of_school(self, school: str) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM sessions WHERE school=? ORDER BY created_at", (school,))

    def set_part(self, sid: str, part: str | None, by: str) -> None:
        now = time.time()
        self.tx([("UPDATE parts SET stopped_at=? WHERE session_id=? AND stopped_at IS NULL",
                  (now, sid)),
                 ("UPDATE sessions SET part=?, part_started_at=? WHERE id=?", (part, now, sid))]
                + ([("INSERT INTO parts(session_id, part, started_at, started_by) VALUES (?,?,?,?)",
                     (sid, part, now, by))] if part else []))

    def close_session(self, sid: str) -> None:
        now = time.time()
        self.tx([("UPDATE parts SET stopped_at=? WHERE session_id=? AND stopped_at IS NULL",
                  (now, sid)),
                 ("UPDATE sessions SET closed_at=?, part=NULL WHERE id=?", (now, sid))])

    def parts_of(self, sid: str) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM parts WHERE session_id=? ORDER BY started_at", (sid,))

    def first_part_time(self, class_id: str, part: str, run_id: int | None) -> float | None:
        """When the class first ran this part, in this run (a test run's tests
        do not set the production run's dates)."""
        r = self.one("SELECT MIN(p.started_at) AS t FROM parts p JOIN sessions s "
                     "ON s.id = p.session_id WHERE s.class_id=? AND p.part=? AND s.run_id IS ?",
                     (class_id, part, run_id))
        return r["t"] if r and r["t"] else None

    def first_starts(self, sid: str) -> list[tuple[str, float]]:
        """Every part this class session ran, with its first start."""
        return [(r["part"], r["t"]) for r in
                self.q("SELECT part, MIN(started_at) AS t FROM parts WHERE session_id=? "
                       "GROUP BY part ORDER BY t", (sid,))]

    def part_times(self, sid: str, part: str) -> tuple[float | None, float | None, int]:
        """First start, last stop (None while it runs) and how many times it ran."""
        rows = self.q("SELECT started_at, stopped_at FROM parts WHERE session_id=? AND part=? "
                      "ORDER BY started_at", (sid, part))
        if not rows:
            return None, None, 0
        return rows[0]["started_at"], rows[-1]["stopped_at"], len(rows)

    def topic_period(self, class_id: str, topic: str, run_id: int | None) -> int | None:
        """The period of the class's first lesson of this topic in this run: the
        class session of the final test weeks later belongs to the same lesson."""
        r = self.one("SELECT period FROM sessions WHERE class_id=? AND topic=? AND run_id IS ? "
                     "AND condition IS NOT NULL ORDER BY created_at LIMIT 1",
                     (class_id, topic, run_id))
        return r["period"] if r else None

    def lesson_subjects_before(self, class_id: str, subject: str, run_id: int | None) -> int:
        r = self.one("SELECT COUNT(DISTINCT subject) AS n FROM sessions WHERE class_id=? "
                     "AND condition IS NOT NULL AND subject != ? AND run_id IS ?",
                     (class_id, subject, run_id))
        return r["n"] if r else 0

    def open_join_codes(self) -> set[str]:
        return {r["join_code"] for r in
                self.q("SELECT join_code FROM sessions WHERE closed_at IS NULL")}

    # --- consent and sittings ------------------------------------------------
    def consent_yes(self, sid: str, pseudonym: str, version: str) -> None:
        self.x("INSERT INTO consents(session_id, pseudonym, version, at) VALUES (?,?,?,?) "
               "ON CONFLICT(session_id, pseudonym) DO UPDATE SET version=excluded.version, "
               "at=excluded.at", (sid, pseudonym, version, time.time()))

    def consent_forget(self, sid: str, pseudonym: str) -> None:
        self.x("DELETE FROM consents WHERE session_id=? AND pseudonym=?", (sid, pseudonym))

    def consents_of(self, sid: str) -> set[str]:
        return {r["pseudonym"] for r in
                self.q("SELECT pseudonym FROM consents WHERE session_id=?", (sid,))}

    def sitting(self, run_id: int, school: str, pseudonym: str, form: str):
        return self.one("SELECT * FROM sittings WHERE run_id=? AND school=? AND pseudonym=? "
                        "AND form=?", (run_id or 0, school, pseudonym, form))

    def sitting_started(self, run_id: int, school: str, pseudonym: str, form: str,
                        sid: str) -> None:
        self.x("INSERT INTO sittings(run_id, school, pseudonym, form, session_id, finished, at) "
               "VALUES (?,?,?,?,?,0,?) ON CONFLICT(run_id, school, pseudonym, form) DO UPDATE "
               "SET session_id=excluded.session_id, finished=0, at=excluded.at",
               (run_id or 0, school, pseudonym, form, sid, time.time()))

    def sitting_finished(self, run_id: int, school: str, pseudonym: str, form: str,
                         sid: str) -> None:
        self.x("INSERT INTO sittings(run_id, school, pseudonym, form, session_id, finished, at) "
               "VALUES (?,?,?,?,?,1,?) ON CONFLICT(run_id, school, pseudonym, form) DO UPDATE "
               "SET session_id=excluded.session_id, finished=1, at=excluded.at",
               (run_id or 0, school, pseudonym, form, sid, time.time()))

    def sitting_forget(self, sid: str, pseudonym: str) -> None:
        self.x("DELETE FROM sittings WHERE session_id=? AND pseudonym=?", (sid, pseudonym))

    def forget_pupil(self, school: str, pseudonym: str) -> None:
        self.tx([("DELETE FROM sittings WHERE school=? AND pseudonym=?", (school, pseudonym)),
                 ("DELETE FROM consents WHERE pseudonym=? AND session_id IN "
                  "(SELECT id FROM sessions WHERE school=?)", (pseudonym, school))])

    # --- runs (runs.py) ---------------------------------------------------------
    def run_add(self, kind: str, school: str, class_id: str | None, folder: str,
                started_at: float, by: str) -> int:
        with self._write:
            cur = self.conn().execute(
                "INSERT INTO runs(kind, school, class_id, folder, started_at, started_by) "
                "VALUES (?,?,?,?,?,?)", (kind, school, class_id, folder, started_at, by))
            return int(cur.lastrowid)

    def run(self, run_id: int | None):
        if run_id is None:
            return None
        return self.one("SELECT * FROM runs WHERE id=?", (run_id,))

    def runs(self) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM runs ORDER BY started_at, id")

    def run_by_folder(self, folder: str):
        return self.one("SELECT * FROM runs WHERE folder=?", (folder,))

    def prod_run(self, school: str):
        return self.one("SELECT * FROM runs WHERE kind='prod' AND school=?", (school,))

    def active_test_run(self, school: str):
        return self.one("SELECT * FROM runs WHERE kind='test' AND school=? AND ended_at IS NULL",
                        (school,))

    def run_end(self, run_id: int, by: str) -> int:
        return self.x("UPDATE runs SET ended_at=?, ended_by=? WHERE id=? AND ended_at IS NULL",
                      (time.time(), by, run_id))

    def run_sessions(self) -> dict[int, int]:
        return {r["run_id"]: r["n"] for r in
                self.q("SELECT run_id, COUNT(*) AS n FROM sessions WHERE run_id IS NOT NULL "
                       "GROUP BY run_id")}

    def set_session_run(self, sid: str, run_id: int) -> None:
        self.x("UPDATE sessions SET run_id=? WHERE id=?", (run_id, sid))

    def sessions_of_run(self, run_id: int) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM sessions WHERE run_id=? ORDER BY created_at", (run_id,))

    def part_folder(self, sid: str, part: str) -> str | None:
        r = self.one("SELECT folder FROM part_folders WHERE session_id=? AND part=?", (sid, part))
        return r["folder"] if r else None

    def folder_taken(self, folder: str) -> bool:
        return self.one("SELECT 1 FROM part_folders WHERE folder=?", (folder,)) is not None

    def add_part_folder(self, sid: str, part: str, folder: str) -> None:
        self.x("INSERT INTO part_folders(session_id, part, folder, created_at) VALUES (?,?,?,?)",
               (sid, part, folder, time.time()))

    def part_folders_of(self, sid: str) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM part_folders WHERE session_id=? ORDER BY created_at", (sid,))

    def part_folders_of_school(self, school: str) -> list[sqlite3.Row]:
        return self.q("SELECT p.* FROM part_folders p JOIN sessions s ON s.id = p.session_id "
                      "WHERE s.school=? ORDER BY p.created_at", (school,))

    def entry_parts(self, class_id: str, topic: str, run_id: int | None,
                    part: str) -> list[sqlite3.Row]:
        """Where this class sat a part of a topic in a run (the entry test a
        later test is compared with)."""
        return self.q("SELECT p.session_id, p.folder FROM part_folders p JOIN sessions s "
                      "ON s.id = p.session_id WHERE s.class_id=? AND s.topic=? AND s.run_id IS ? "
                      "AND p.part=? ORDER BY p.created_at", (class_id, topic, run_id, part))

    # --- tokens ---------------------------------------------------------------
    def token_put(self, h: str, subject: dict, hours: float) -> None:
        now = time.time()
        self.x("INSERT INTO tokens(hash, subject, created_at, expires_at) VALUES (?,?,?,?)",
               (h, json.dumps(subject), now, now + hours * 3600))

    def token_get(self, h: str) -> dict | None:
        r = self.one("SELECT subject, expires_at FROM tokens WHERE hash=?", (h,))
        if not r:
            return None
        if r["expires_at"] < time.time():
            self.x("DELETE FROM tokens WHERE hash=?", (h,))
            return None
        return json.loads(r["subject"])

    def token_drop(self, h: str) -> None:
        self.x("DELETE FROM tokens WHERE hash=?", (h,))

    def tokens_prune(self) -> int:
        return self.x("DELETE FROM tokens WHERE expires_at < ?", (time.time(),))

    # --- audit ----------------------------------------------------------------
    def audit(self, actor: str | None, role: str | None, action: str, target: str = "",
              detail: dict | None = None, ip: str = "") -> None:
        self.x("INSERT INTO audit(at, actor, role, action, target, detail, ip) "
               "VALUES (?,?,?,?,?,?,?)",
               (time.time(), actor, role, action, target,
                json.dumps(detail or {}, ensure_ascii=False), ip))

    def audit_list(self, limit: int = 200) -> list[dict]:
        out = []
        for r in self.q("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)):
            d = dict(r)
            try:
                d["detail"] = json.loads(d["detail"] or "{}")
            except ValueError:
                pass
            out.append(d)
        return out

    # --- the school's own activities ------------------------------------------
    def save_activity(self, school: str, subject: str, definition: dict, by: str) -> None:
        self.x("INSERT INTO activities(id, school, subject, definition, created_at, created_by) "
               "VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
               "definition=excluded.definition", (definition["id"], school, subject,
                                                  json.dumps(definition, ensure_ascii=False),
                                                  time.time(), by))

    def activities_of(self, school: str) -> list[dict]:
        out = []
        for r in self.q("SELECT definition FROM activities WHERE school=? ORDER BY created_at",
                        (school,)):
            try:
                out.append(json.loads(r["definition"]))
            except ValueError:
                continue
        return out

    # --- the assistant's budget and counter ------------------------------------
    USAGE_KINDS = ("calls", "blocked", "failed", "limited")
    TOKEN_COLS = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
                  "cache_read_input_tokens": "cache_read_tokens",
                  "cache_creation_input_tokens": "cache_write_tokens"}

    def usage(self, month: str) -> int:
        """The model calls of a month (what the monthly limit counts)."""
        r = self.one("SELECT COALESCE(SUM(calls), 0) AS n FROM assistant_usage WHERE month=?",
                     (month,))
        return r["n"] if r else 0

    def add_usage(self, month: str, n: int = 1, *, model: str = "?", condition: str = "?",
                  kind: str = "calls", tokens: dict | None = None) -> None:
        if kind not in self.USAGE_KINDS:
            raise ValueError(kind)
        cols, vals = [kind], [int(n)]
        for k, col in self.TOKEN_COLS.items():
            v = (tokens or {}).get(k)
            if isinstance(v, int) and v > 0:
                cols.append(col)
                vals.append(v)
        names = ", ".join(cols)
        marks = ", ".join("?" * len(cols))
        upd = ", ".join(f"{c} = {c} + excluded.{c}" for c in cols)
        self.x(f"INSERT INTO assistant_usage(month, model, condition, {names}) "
               f"VALUES (?, ?, ?, {marks}) ON CONFLICT(month, model, condition) "
               f"DO UPDATE SET {upd}", (month, model or "?", condition or "?", *vals))

    def usage_rows(self) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM assistant_usage "
                                        "ORDER BY month DESC, model, condition")]

    # --- data checks ------------------------------------------------------------
    def save_check(self, sid: str, ok: bool, report: dict) -> None:
        self.x("INSERT INTO checks(session_id, at, ok, report) VALUES (?,?,?,?) "
               "ON CONFLICT(session_id) DO UPDATE SET at=excluded.at, ok=excluded.ok, "
               "report=excluded.report", (sid, time.time(), 1 if ok else 0,
                                          json.dumps(report, ensure_ascii=False)))

    def check_of(self, sid: str) -> dict | None:
        r = self.one("SELECT * FROM checks WHERE session_id=?", (sid,))
        if not r:
            return None
        return dict(at=r["at"], ok=bool(r["ok"]), report=json.loads(r["report"]))


def _split(script: str) -> list[str]:
    return [s.strip() for s in script.split(";") if s.strip()]

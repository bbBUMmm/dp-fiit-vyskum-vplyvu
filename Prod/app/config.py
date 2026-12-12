"""config.py -- the environment and the configuration file.

Two sources, on purpose:

  * the CONFIGURATION FILE (TOML) says who and what: schools, classes,
    teachers, the assistant. It is versioned with the study and reviewed like
    code (answer 16: "configuration file"). The way a lesson is taught (K, G,
    A) is not configured: the teacher picks it when starting the lesson.
  * the ENVIRONMENT carries what must not be in a file in git: the schools'
    salts (school GY: SALT_GY), the model API key, ports. Secrets are read
    from environment variables or from files (Docker secrets: SALT_GY_FILE),
    never from the TOML itself.

There is one kind of school. Data of a trial are kept apart by a TEST RUN the
researcher switches on in the application (runs.py), not by the configuration.

Everything is validated at start-up. A school code with a confusable
character, a teacher assigned to a class of another school: each stops the
start with a message, instead of surfacing in a classroom.
"""
from __future__ import annotations

import ipaddress
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import linkage

from .auth import hash_password

ROLES = ("admin", "viewer", "teacher")
SUBJECTS = ("informatika", "matematika", "fyzika")
CONDITIONS = ("K", "G", "A")
PROVIDERS = ("stub", "echo", "openai", "anthropic")
# the model when STUDY_MODEL is not set; Claude: the cheapest current model
DEFAULT_MODEL = {"openai": "gpt-4o-mini", "anthropic": "claude-haiku-5-5"}
HASH_RE = re.compile(r"^pbkdf2_sha256\$(\d{3,7})\$[A-Za-z0-9_\-=]+\$[A-Za-z0-9_\-=]+$")
MIN_ITERATIONS = 100_000
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,39}$")
ROOT = Path(__file__).resolve().parent.parent          # Prod/: RUNS/ is made here
# keys an older configuration had; each now stops the start with what to do
OBSOLETE_SCHOOL_KEYS = {
    "kind": "kľúč kind už neexistuje (study, pilot, demo): skúšobné dáta oddeľuje "
            "testovací beh, ktorý zapína výskumník v aplikácii (Výskum → Prehľad); vymažte ho",
    "salt": "soľ nepatrí do súboru: nastavte premennú prostredia SALT_{id} a riadok salt vymažte",
    "salt_env": "kľúč salt_env už netreba: soľ školy je vždy v premennej prostredia SALT_{id}; "
                "riadok vymažte",
}


class ConfigError(ValueError):
    """The configuration cannot be trusted. The message names the place."""


@dataclass
class School:
    id: str
    name: str
    salt: str                      # from SALT_<id>; never shown, never exported
    networks: list = field(default_factory=list)   # ip_network; empty = any
    topics: list | None = None     # topic ids the school runs; None = every topic

    def runs_topic(self, topic_id: str) -> bool:
        return self.topics is None or topic_id in self.topics

    def allows(self, ip: str) -> bool:
        if not self.networks:
            return True
        try:
            a = ipaddress.ip_address((ip or "").strip())
        except ValueError:
            return False
        return any(a in n for n in self.networks)


@dataclass
class Klass:
    id: str
    school: str
    label: str
    roster: Path | None = None     # names for scrubbing; never shown, never exported


@dataclass
class User:
    code: str
    name: str
    role: str
    password_hash: str
    school: str | None = None
    classes: list = field(default_factory=list)
    subjects: list = field(default_factory=list)

    def public(self) -> dict:
        return dict(code=self.code, name=self.name, role=self.role, school=self.school,
                    classes=list(self.classes), subjects=list(self.subjects))


@dataclass
class Assistant:
    provider: str = "stub"
    model: str = "gpt-4o-mini"
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    timeout: float = 20.0
    max_tokens: int = 300
    monthly_limit: int = 0          # assistant calls per calendar month; 0 = no limit
    per_pupil_session_limit: int = 0  # per pupil and class session; 0 = no limit


@dataclass
class Config:
    path: Path | None
    data_dir: Path
    content_dir: Path
    runs_dir: Path
    public_url: str
    metrics_visible_to_teachers: bool
    log_answer_text: bool
    show_qr: bool
    token_hours: int
    schools: dict
    classes: dict
    users: dict
    assistant: Assistant
    backup_keep_days: int = 14
    auto_close_hours: float = 10.0

    def school_of_class(self, class_id: str) -> School:
        return self.schools[self.classes[class_id].school]

    def check_topics(self, known) -> None:
        """Every topic a school lists must exist in the content (topics.toml).
        Called once the content is loaded: at start and by check-config."""
        for sch in self.schools.values():
            for tid in sch.topics or []:
                if tid not in known:
                    raise ConfigError(
                        f"škola {sch.id}: téma '{tid}' v topics nie je v obsahu "
                        f"(content/topics.toml má {', '.join(sorted(known)) or 'žiadnu tému'})")


# ---------------------------------------------------------------------------
def _secret(name: str) -> str:
    """An environment variable, or the content of the file NAME_FILE points at
    (the Docker secrets convention)."""
    v = os.environ.get(name, "")
    if v:
        return v.strip()
    f = os.environ.get(name + "_FILE", "")
    if f and Path(f).is_file():
        return Path(f).read_text(encoding="utf-8").strip()
    return ""


def _bool(v, where: str) -> bool:
    if isinstance(v, bool):
        return v
    raise ConfigError(f"{where}: očakáva sa true alebo false")


def _str(d: dict, key: str, where: str, default: str | None = None) -> str:
    v = d.get(key, default)
    if v is None:
        raise ConfigError(f"{where}: chýba '{key}'")
    if not isinstance(v, str):
        raise ConfigError(f"{where}: '{key}' musí byť text")
    return v


def _list(d: dict, key: str, where: str) -> list:
    v = d.get(key, [])
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ConfigError(f"{where}: '{key}' musí byť zoznam textov")
    return v


def load(path: str | Path | None = None) -> Config:
    """Read and check the configuration. `path` defaults to $APP_CONFIG."""
    p = Path(path or os.environ.get("APP_CONFIG", "") or "config/config.toml")
    if not p.is_file():
        raise ConfigError(f"konfiguračný súbor {p} neexistuje "
                          f"(skopírujte config/config.example.toml)")
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{p}: {e}") from None
    return from_dict(raw, p)


def from_dict(raw: dict, path: Path | None = None) -> Config:
    base = path.parent if path else Path.cwd()
    app = raw.get("app", {})
    data_dir = Path(os.environ.get("APP_DATA_DIR") or app.get("data_dir") or "data")
    content_dir = Path(os.environ.get("APP_CONTENT_DIR") or app.get("content_dir")
                       or ROOT / "content")
    runs_dir = Path(os.environ.get("APP_RUNS_DIR") or app.get("runs_dir") or ROOT / "RUNS")

    # --- schools -----------------------------------------------------------
    schools: dict[str, School] = {}
    for i, s in enumerate(raw.get("schools", [])):
        where = f"[[schools]] č. {i + 1}"
        sid = _str(s, "id", where).upper()
        if len(sid) != 2 or any(c not in linkage.SAFE for c in sid):
            raise ConfigError(f"{where}: kód školy '{sid}' musí mať 2 znaky bez "
                              f"zameniteľných (O 0 I 1 L S 5 Z 2 B 8)")
        if sid in schools:
            raise ConfigError(f"{where}: škola {sid} je uvedená dvakrát")
        for key, msg in OBSOLETE_SCHOOL_KEYS.items():
            if key in s:
                raise ConfigError(f"{where}: {msg.format(id=sid)}")
        salt = _secret(f"SALT_{sid}")
        if not salt:
            raise ConfigError(f"{where}: chýba soľ školy {sid}: nastavte premennú prostredia "
                              f"SALT_{sid} (v súbore .env), aspoň 16 znakov")
        if len(salt) < 16:
            raise ConfigError(f"{where}: soľ školy {sid} (SALT_{sid}) je prikrátka "
                              f"(aspoň 16 znakov)")
        nets = []
        for n in _list(s, "allowed_networks", where):
            try:
                nets.append(ipaddress.ip_network(n, strict=False))
            except ValueError:
                raise ConfigError(f"{where}: '{n}' nie je sieť (napr. 203.0.113.0/24)") from None
        topics = None
        if "topics" in s:
            topics = []
            for tid in _list(s, "topics", where):
                tid = tid.strip().upper()
                if tid in topics:
                    raise ConfigError(f"{where}: téma {tid} je v topics dvakrát")
                topics.append(tid)
        schools[sid] = School(sid, _str(s, "name", where, sid), salt, nets, topics)
    if not schools:
        raise ConfigError("v konfigurácii nie je žiadna škola ([[schools]])")

    # --- classes -----------------------------------------------------------
    classes: dict[str, Klass] = {}
    for i, c in enumerate(raw.get("classes", [])):
        where = f"[[classes]] č. {i + 1}"
        cid = _str(c, "id", where)
        if not ID_RE.match(cid):
            raise ConfigError(f"{where}: id triedy '{cid}' smie mať len písmená, číslice, . _ -")
        if cid in classes:
            raise ConfigError(f"{where}: trieda {cid} je uvedená dvakrát")
        sch = _str(c, "school", where).upper()
        if sch not in schools:
            raise ConfigError(f"{where}: neznáma škola {sch}")
        label = _str(c, "label", where, cid)
        if any(k.school == sch and k.label == label for k in classes.values()):
            # the label names the class's folder in RUNS (CLASS_<label>)
            raise ConfigError(f"{where}: škola {sch} už má triedu s označením {label}")
        roster = None
        if c.get("roster_file"):
            roster = Path(_str(c, "roster_file", where))
            if not roster.is_absolute():
                roster = (base / roster).resolve()
            if not roster.is_file():
                raise ConfigError(f"{where}: súbor so zoznamom mien {roster} neexistuje")
        classes[cid] = Klass(cid, sch, label, roster)

    # --- users -------------------------------------------------------------
    users: dict[str, User] = {}
    for i, u in enumerate(raw.get("users", [])):
        where = f"[[users]] č. {i + 1}"
        code = _str(u, "code", where).strip().upper()
        if not ID_RE.match(code):
            raise ConfigError(f"{where}: kód používateľa '{code}' smie mať len písmená, číslice, . _ -")
        if code in users:
            raise ConfigError(f"{where}: používateľ {code} je uvedený dvakrát")
        role = _str(u, "role", where, "teacher")
        if role not in ROLES:
            raise ConfigError(f"{where}: rola musí byť jedno z {ROLES}")
        if "password" in u and "password_hash" in u:
            raise ConfigError(f"{where}: uveďte password alebo password_hash, nie oboje")
        if "password" in u:
            # the password as plain text in this file: simple, for now. It is hashed
            # in memory only, so a login works exactly as with password_hash.
            pw = _str(u, "password", where)
            if not pw:
                raise ConfigError(f"{where}: heslo je prázdne")
            ph = hash_password(pw, iterations=1000, min_len=1)
        else:
            ph = _str(u, "password_hash", where, "")
            m = HASH_RE.match(ph)
            if not m:
                raise ConfigError(f"{where}: chýba password (heslo) alebo password_hash v tvare "
                                  f"pbkdf2_sha256$... (make password)")
            if int(m.group(1)) < MIN_ITERATIONS and not os.environ.get("APP_TEST_MODE"):
                raise ConfigError(f"{where}: hash hesla je príliš slabý (menej ako "
                                  f"{MIN_ITERATIONS} iterácií); vytvorte nový")
        school = (u.get("school") or "").upper() or None
        if school and school not in schools:
            raise ConfigError(f"{where}: neznáma škola {school}")
        ucls = _list(u, "classes", where)
        subj = _list(u, "subjects", where)
        if role == "teacher":
            if not school:
                raise ConfigError(f"{where}: učiteľ musí mať školu")
            for c in ucls:
                if c not in classes:
                    raise ConfigError(f"{where}: neznáma trieda {c}")
                if classes[c].school != school:
                    raise ConfigError(f"{where}: trieda {c} nie je zo školy {school}")
            if not subj:
                raise ConfigError(f"{where}: učiteľ musí mať aspoň jeden predmet")
        for s in subj:
            if s not in SUBJECTS:
                raise ConfigError(f"{where}: neznámy predmet {s} (možnosti: {SUBJECTS})")
        users[code] = User(code, _str(u, "name", where, code), role, ph, school, ucls, subj)
    if not any(u.role == "admin" for u in users.values()):
        raise ConfigError("v konfigurácii chýba aspoň jeden používateľ s rolou admin")

    # --- assistant ---------------------------------------------------------
    a = raw.get("assistant", {})
    prov = (os.environ.get("STUDY_PROVIDER") or a.get("provider") or "stub").lower()
    if prov not in PROVIDERS:
        raise ConfigError(f"[assistant] provider musí byť jedno z {PROVIDERS}")
    asst = Assistant(
        provider=prov,
        model=(os.environ.get("STUDY_MODEL") or a.get("model")
               or DEFAULT_MODEL.get(prov, "gpt-4o-mini")),
        base_url=(os.environ.get("STUDY_BASE_URL") or a.get("base_url")
                  or "https://api.openai.com/v1").rstrip("/"),
        api_key=_secret("STUDY_API_KEY"),
        timeout=float(a.get("timeout", 20.0)),
        max_tokens=int(a.get("max_tokens", 300)),
        monthly_limit=int(a.get("monthly_limit", 0)),
        per_pupil_session_limit=int(a.get("per_pupil_session_limit", 0)))
    if asst.provider in ("openai", "anthropic") and not asst.api_key:
        raise ConfigError(f"[assistant] provider = {asst.provider}, ale chýba STUDY_API_KEY "
                          "(premenná prostredia alebo STUDY_API_KEY_FILE)")
    if asst.provider == "anthropic" and not asst.model.startswith("claude-"):
        raise ConfigError(f"[assistant] provider = anthropic, ale model {asst.model!r} nie je "
                          "model Claude (napr. STUDY_MODEL=claude-haiku-5-5)")

    return Config(
        path=path, data_dir=data_dir, content_dir=content_dir, runs_dir=runs_dir,
        public_url=str(app.get("public_url", "")).rstrip("/"),
        metrics_visible_to_teachers=_bool(app.get("metrics_visible_to_teachers", True),
                                          "[app] metrics_visible_to_teachers"),
        log_answer_text=_bool(app.get("log_answer_text", False), "[app] log_answer_text"),
        show_qr=_bool(app.get("show_qr", False), "[app] show_qr"),
        token_hours=int(app.get("token_hours", 12)),
        backup_keep_days=int(app.get("backup_keep_days", 14)),
        auto_close_hours=float(app.get("auto_close_hours", 10)),
        schools=schools, classes=classes, users=users,
        assistant=asst)

"""support.py -- an in-process client for the WSGI application, and fixtures.

The tests call the application exactly as a WSGI server would (environ in,
status, headers and body out), so every layer runs: routing, body limits,
security headers, JSON errors. No network, no port, no third-party package.
"""
from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.auth import hash_password                       # noqa: E402
from app.config import from_dict                          # noqa: E402
from app.main import make_app                             # noqa: E402

PASSWORDS = {"ADMIN": "admin-heslo-123", "UCITEL": "ucitel-heslo-123",
             "FYZIKAR": "fyzikar-heslo-1", "VEDUCI": "veduci-heslo-12",
             "INY": "iny-ucitel-123"}
_HASHES: dict[str, str] = {}


def _hash(code: str) -> str:
    if code not in _HASHES:
        _HASHES[code] = hash_password(PASSWORDS[code], iterations=1000)
    return _HASHES[code]


def config_dict(**over) -> dict:
    d = {
        "app": {"public_url": "http://test", "metrics_visible_to_teachers": True,
                "log_answer_text": False, "show_qr": False},
        "assistant": {"provider": "echo", "monthly_limit": 0, "per_pupil_session_limit": 0},
        "schools": [
            {"id": "GY", "name": "Gymnázium"},
            {"id": "TC", "name": "SOŠ technická"},
        ],
        "classes": [
            {"id": "GY-2A", "school": "GY", "label": "2.A"},
            {"id": "GY-2B", "school": "GY", "label": "2.B"},
            {"id": "TC-1", "school": "TC", "label": "I.A"},
        ],
        "users": [
            {"code": "ADMIN", "name": "Výskumník", "role": "admin",
             "password_hash": _hash("ADMIN")},
            {"code": "UCITEL", "name": "Učiteľ", "role": "teacher", "school": "GY",
             "classes": ["GY-2A", "GY-2B"],
             "subjects": ["informatika", "matematika", "fyzika"],
             "password_hash": _hash("UCITEL")},
            {"code": "FYZIKAR", "name": "Fyzikár", "role": "teacher", "school": "GY",
             "classes": ["GY-2A"], "subjects": ["fyzika"],
             "password_hash": _hash("FYZIKAR")},
            {"code": "VEDUCI", "name": "Vedúci", "role": "viewer",
             "password_hash": _hash("VEDUCI")},
            {"code": "INY", "name": "Iný učiteľ", "role": "teacher", "school": "TC",
             "classes": ["TC-1"], "subjects": ["informatika"],
             "password_hash": _hash("INY")},
        ],
    }
    for k, v in over.items():
        d[k] = v
    return d


class Resp:
    def __init__(self, status: str, headers: list, body: bytes):
        self.status = int(status.split()[0])
        self.headers = {k.lower(): v for k, v in headers}
        self.body = body

    @property
    def json(self):
        return json.loads(self.body.decode("utf-8"))

    @property
    def text(self) -> str:
        return self.body.decode("utf-8")


class Client:
    def __init__(self, app, ip: str = "10.0.0.5"):
        self.app = app
        self.ip = ip
        self.headers: dict[str, str] = {}

    def call(self, method: str, path: str, body=None, headers: dict | None = None,
             raw: bytes | None = None, ctype: str = "application/json") -> Resp:
        q = ""
        if "?" in path:
            path, q = path.split("?", 1)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
        env = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": q,
               "CONTENT_LENGTH": str(len(data)), "CONTENT_TYPE": ctype if data else "",
               "REMOTE_ADDR": self.ip, "wsgi.input": io.BytesIO(data),
               "SERVER_NAME": "test", "SERVER_PORT": "80", "wsgi.url_scheme": "http"}
        for k, v in {**self.headers, **(headers or {})}.items():
            env["HTTP_" + k.upper().replace("-", "_")] = v
        out = {}

        def start_response(status, hdrs):
            out["status"], out["headers"] = status, hdrs

        body_bytes = b"".join(self.app(env, start_response))
        return Resp(out["status"], out["headers"], body_bytes)

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body if body is not None else {}, **kw)


SALTS = {"SALT_GY": "gy-test-salt-0123456789", "SALT_TC": "tc-test-salt-0123456789"}


def test_env() -> None:
    import os
    os.environ.update(SALTS)
    os.environ["APP_TEST_MODE"] = "1"
    os.environ["APP_LOG_LEVEL"] = "warn"
    for k in ("APP_DATA_DIR", "APP_RUNS_DIR", "STUDY_PROVIDER"):
        os.environ.pop(k, None)


def release_all(staff: "Client", sid: str) -> list[str]:
    """The teacher launches every mandatory task of the lesson (U1-U8), one by
    one, as on the dashboard. The lesson part must be running."""
    ov = staff.get(f"/api/t/sessions/{sid}")
    assert ov.status == 200, ov.text
    ids = [x["id"] for x in ov.json["lesson"]["mandatory"]]
    for tid in ids:
        r = staff.post(f"/api/t/sessions/{sid}/task/release", {"taskId": tid})
        assert r.status == 200, r.text
    return ids


class World:
    """A fresh application in a temporary folder (its RUNS too)."""

    def __init__(self, **over):
        test_env()
        self.tmp = Path(tempfile.mkdtemp(prefix="vyskum-test-"))
        raw = config_dict(**over)
        raw["app"] = dict(raw.get("app", {}), data_dir=str(self.tmp / "data"),
                          runs_dir=str(self.tmp / "RUNS"))
        self.raw = raw
        self.cfg = from_dict(raw, None)
        self.app, self.ctx = make_app(self.cfg, quiet=True)

    def restart(self):
        """The same data, a new process: what a crash or a deploy does."""
        self.ctx.store.close()
        self.cfg = from_dict(self.raw, None)
        self.app, self.ctx = make_app(self.cfg, quiet=True)
        return self

    def staff(self, code: str) -> Client:
        c = Client(self.app)
        r = c.post("/api/t/login", {"code": code, "password": PASSWORDS[code]})
        assert r.status == 200, r.text
        c.headers["X-Auth"] = r.json["token"]
        return c

    def pupil(self, join_code: str, code: str, device: str = "dev1",
              ip: str = "10.0.0.7") -> Client:
        c = Client(self.app, ip=ip)
        r = c.post("/api/p/login", {"joinCode": join_code, "code": code, "device": device})
        assert r.status == 200, r.text
        c.headers["X-Token"] = r.json["token"]
        c.login = r.json
        return c

    def close(self):
        self.ctx.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

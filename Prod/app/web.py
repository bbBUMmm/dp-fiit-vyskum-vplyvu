"""web.py -- a small WSGI layer: requests, responses, routing, static files.

No framework. The application has ~60 routes, JSON in and out, and static
pages; a dependency for that would be one more thing to patch in a school year.
Any WSGI server runs it: waitress in production (Dockerfile), a threaded
stdlib server for development and tests.

What every response carries, whatever the handler did:
  * a strict Content-Security-Policy (no inline script, no other origin),
    X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
    Cache-Control: no-store on everything dynamic;
  * a JSON error body with a Slovak message for the user, never a traceback.

Request bodies are capped (64 kB by default); a larger body is refused before
it is read.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import parse_qs

MAX_BODY = 64 * 1024

# fonts are part of the page (static/fonts); Python 3.12 does not know .woff2
mimetypes.add_type("font/woff2", ".woff2")

CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
       "form-action 'self'")

STATUS = {200: "200 OK", 201: "201 Created", 204: "204 No Content", 400: "400 Bad Request",
          401: "401 Unauthorized", 403: "403 Forbidden", 404: "404 Not Found",
          405: "405 Method Not Allowed", 409: "409 Conflict", 413: "413 Payload Too Large",
          415: "415 Unsupported Media Type", 423: "423 Locked", 429: "429 Too Many Requests",
          304: "304 Not Modified",
          500: "500 Internal Server Error", 503: "503 Service Unavailable"}


class HttpError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


class Request:
    def __init__(self, environ: dict):
        self.environ = environ
        self.method = environ.get("REQUEST_METHOD", "GET").upper()
        self.path = environ.get("PATH_INFO", "/") or "/"
        self.query = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING", "")).items()}
        self.ip = (environ.get("REMOTE_ADDR") or "").strip()
        self.params: dict = {}
        self._body: bytes | None = None
        self._json = None

    def header(self, name: str) -> str:
        key = "HTTP_" + name.upper().replace("-", "_")
        return self.environ.get(key, "") or ""

    @property
    def user_agent(self) -> str:
        return self.header("User-Agent")

    @property
    def origin(self) -> str:
        """scheme://host as the browser sees it (waitress applies the proxy's
        X-Forwarded-Proto and X-Forwarded-Host when TRUSTED_PROXY is set)."""
        e = self.environ
        host = e.get("HTTP_HOST") or f"{e.get('SERVER_NAME', 'localhost')}:{e.get('SERVER_PORT', '80')}"
        return f"{e.get('wsgi.url_scheme', 'http')}://{host}"

    @property
    def url(self) -> str:
        qs = self.environ.get("QUERY_STRING", "")
        return self.origin + self.path + (("?" + qs) if qs else "")

    def body(self) -> bytes:
        if self._body is None:
            try:
                n = int(self.environ.get("CONTENT_LENGTH") or 0)
            except ValueError:
                raise HttpError(400, "neplatná dĺžka požiadavky")
            if n > MAX_BODY:
                raise HttpError(413, "požiadavka je príliš veľká")
            self._body = self.environ["wsgi.input"].read(n) if n > 0 else b""
        return self._body

    def json(self) -> dict:
        if self._json is None:
            raw = self.body()
            if not raw:
                self._json = {}
            else:
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    raise HttpError(400, "neplatný JSON")
                if not isinstance(data, dict):
                    raise HttpError(400, "očakáva sa objekt JSON")
                self._json = data
        return self._json


class Response:
    def __init__(self, body: bytes = b"", status: int = 200,
                 ctype: str = "application/json; charset=utf-8",
                 headers: list | None = None, cache: str = "no-store"):
        self.body, self.status, self.ctype = body, status, ctype
        self.headers = list(headers or [])
        self.cache = cache

    @staticmethod
    def json(obj, status: int = 200) -> "Response":
        return Response(json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"), status)

    @staticmethod
    def text(s: str, ctype: str = "text/plain; charset=utf-8", status: int = 200,
             filename: str | None = None) -> "Response":
        r = Response(s.encode("utf-8"), status, ctype)
        if filename:
            r.headers.append(("Content-Disposition", f'attachment; filename="{filename}"'))
        return r

    @staticmethod
    def file_bytes(data: bytes, ctype: str, filename: str) -> "Response":
        return Response(data, 200, ctype,
                        [("Content-Disposition", f'attachment; filename="{filename}"')])


class Router:
    """`/api/t/sessions/{sid}/part` style patterns, one handler per method."""

    def __init__(self):
        self.routes: list[tuple[str, re.Pattern, str, callable]] = []

    def add(self, method: str, pattern: str, fn) -> None:
        rx = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "$")
        self.routes.append((method.upper(), rx, pattern, fn))

    def get(self, pattern):
        return lambda fn: (self.add("GET", pattern, fn), fn)[1]

    def post(self, pattern):
        return lambda fn: (self.add("POST", pattern, fn), fn)[1]

    def match(self, method: str, path: str):
        allowed = False
        for m, rx, pattern, fn in self.routes:
            g = rx.match(path)
            if g:
                if m == method:
                    return fn, g.groupdict(), pattern
                allowed = True
        if allowed:
            raise HttpError(405, "metóda nie je povolená")
        raise HttpError(404, "nenájdené")


class StaticFiles:
    """Pages and assets from one folder. Unknown paths are 404, never a listing."""

    PAGES = {"/": "index.html", "/hodina": "hodina.html", "/test": "test.html",
             "/cakaj": "cakaj.html", "/ucitel": "ucitel.html", "/teacher": "ucitel.html"}

    def __init__(self, folder: Path):
        self.folder = folder.resolve()
        self.cache: dict[str, tuple[bytes, str]] = {}

    def get(self, path: str, if_none_match: str = "") -> Response | None:
        rel = self.PAGES.get(path, path.lstrip("/"))
        if not rel or rel.startswith(".") or "/." in rel:
            return None
        f = (self.folder / rel).resolve()
        if not f.is_relative_to(self.folder) or not f.is_file():
            return None
        mtime = f.stat().st_mtime_ns
        hit = self.cache.get(str(f))
        if hit is None or hit[0] != mtime:
            data = f.read_bytes()
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if f.suffix == ".js":
                ctype = "text/javascript"
            if ctype.startswith("text/") or ctype in ("application/json", "image/svg+xml"):
                ctype += "; charset=utf-8"
            etag = '"' + hashlib.sha256(data).hexdigest()[:24] + '"'
            hit = self.cache[str(f)] = (mtime, data, ctype, etag)
        _, data, ctype, etag = hit
        # pages and scripts change with every release; "no-cache" revalidates,
        # and an unchanged file answers 304 without its body
        if if_none_match and etag in [x.strip() for x in if_none_match.split(",")]:
            return Response(b"", 304, ctype, [("ETag", etag)], cache="no-cache")
        return Response(data, 200, ctype, [("ETag", etag)], cache="no-cache")


def log(level: str, msg: str, **fields) -> None:
    """One JSON line on stdout: the container's log driver collects it.
    APP_LOG_LEVEL=warn leaves out the info lines (the tests set it)."""
    if level == "info" and os.environ.get("APP_LOG_LEVEL") == "warn":
        return
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "level": level,
           "msg": msg, **fields}
    try:
        sys.stdout.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


class App:
    """The WSGI callable."""

    def __init__(self, router: Router, static: StaticFiles, quiet: bool = False):
        self.router, self.static, self.quiet = router, static, quiet

    def __call__(self, environ, start_response):
        t0 = time.perf_counter()
        req = Request(environ)
        pattern = "-"
        try:
            if req.path.startswith(("/api/", "/seb/")) or req.path == "/healthz":
                fn, req.params, pattern = self.router.match(req.method, req.path)
                if req.method == "POST":
                    ctype = (environ.get("CONTENT_TYPE") or "").split(";")[0].strip().lower()
                    if req.body() and ctype not in ("application/json", ""):
                        raise HttpError(415, "očakáva sa application/json")
                resp = fn(req)
                if not isinstance(resp, Response):
                    resp = Response.json(resp if resp is not None else {"ok": True})
            elif req.method in ("GET", "HEAD"):
                resp = self.static.get(req.path, req.header("If-None-Match"))
                pattern = "static"
                if resp is None:
                    raise HttpError(404, "nenájdené")
            else:
                raise HttpError(405, "metóda nie je povolená")
        except HttpError as e:
            resp = Response.json({"error": e.message, **e.extra}, e.status)
        except Exception as e:                       # never a traceback to the browser
            traceback.print_exc(file=sys.stderr)
            log("error", "unhandled", path=req.path, error=type(e).__name__, detail=str(e)[:300])
            resp = Response.json({"error": "Nastala chyba servera. Skúste to znova; ak sa "
                                           "opakuje, povedzte to výskumníkovi."}, 500)
        headers = [("Content-Type", resp.ctype), ("Content-Length", str(len(resp.body))),
                   ("Cache-Control", resp.cache), ("X-Content-Type-Options", "nosniff"),
                   ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
                   ("Content-Security-Policy", CSP),
                   ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
                   ("Cross-Origin-Opener-Policy", "same-origin")] + resp.headers
        start_response(STATUS.get(resp.status, f"{resp.status} Status"), headers)
        if not self.quiet and pattern != "static":
            log("info", "request", method=req.method, route=pattern, status=resp.status,
                ms=round((time.perf_counter() - t0) * 1000, 1))
        return [b"" if req.method == "HEAD" else resp.body]

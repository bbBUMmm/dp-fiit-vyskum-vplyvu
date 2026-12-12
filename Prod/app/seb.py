"""seb.py -- Safe Exam Browser: the configuration file of a class session and the
check that a request really comes from SEB running that configuration.

Safe Exam Browser (safeexambrowser.org, Windows, macOS, iPadOS) is a locked-down
browser: full screen, no other applications, no addresses outside the allowed
ones, no developer tools, and it quits only with a password or when it loads the
quit address. A web page alone cannot do any of that; SEB can, and it tells the
server which configuration it is running.

The configuration (.seb) is generated here, one per class session:
  * startURL   = <origin>/?join=<the session's code> (the code is filled in),
  * quitURL    = <origin>/seb/koniec, loaded by the pupil's page when the teacher
                 ends the session: SEB closes without asking,
  * a URL filter that allows this host only,
  * a quit password (hashed) only the teacher sees, for an emergency.

The CONFIG KEY is a SHA-256 over the configuration in "SEB-JSON". The rules are
those of SEB for Windows (SafeExamBrowser.Configuration/ConfigurationData/Json.cs
and DataProcessor.cs, seb-win-refactoring): keys ordered with the invariant
culture (for ASCII keys: case-insensitive, lower case first on a tie), the key
originatorVersion and empty dictionaries left out, no whitespace and no escaping,
true/false, integers as digits, data as quoted Base64, hex digest in lower case.
The implementation was checked on 2026-12-08 against the two real configuration
files and expected keys in Moodle's tests (mod/quiz/accessrule/seb/tests:
unencrypted_mac_001.seb -> 4fa9af8e..., unencrypted_win_223.seb -> 2534e4e9...).

SEB proves the key per request URL: SHA-256(url without fragment + config key),
lower-case hex -- in the header X-SafeExamBrowser-ConfigKeyHash (SEB for Windows,
same-host requests) and in the JavaScript value SafeExamBrowser.security.configKey
(every platform since SEB 3.x; the page sends it with its own URL in X-Seb-Ck and
X-Seb-Url, because SEB for macOS and iPadOS cannot add headers).

What this does NOT prove: someone who downloads the .seb file and computes the key
could forge the JavaScript value in an ordinary browser. That takes deliberate
work with developer tools, and the in-browser lock (lockdown.py) still watches
that browser. Documented in docs/LOCKDOWN.md.
"""
from __future__ import annotations

import base64
import datetime
import gzip
import hashlib
import hmac
import plistlib
import re

QUIT_PATH = "/seb/koniec"
SEB_DOWNLOAD = "https://safeexambrowser.org/download_en.html"
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"        # no 0/o, 1/l/i: read aloud safely


# ---------------------------------------------------------------- the config key
def _order(key: str):
    """.NET StringComparer.InvariantCulture for ASCII setting names: alphabetic
    without regard to case; on a tie the lower-case letter first (allowWlan
    before allowWLAN)."""
    return key.lower(), key.swapcase()


def _ser(v, out: list[str]) -> None:
    if isinstance(v, dict):
        keys = sorted(v, key=_order)
        out.append("{")
        for k in keys:
            val = v[k]
            if k.lower() == "originatorversion" or (isinstance(val, dict) and not val):
                continue
            out.append('"' + k + '":')
            _ser(val, out)
            if k != keys[-1]:                 # SEB's rule, kept exactly (see Json.cs)
                out.append(",")
        out.append("}")
    elif isinstance(v, list):
        out.append("[")
        for i, x in enumerate(v):
            _ser(x, out)
            if i != len(v) - 1:
                out.append(",")
        out.append("]")
    elif isinstance(v, bool):
        out.append("true" if v else "false")
    elif isinstance(v, int):
        out.append(str(v))
    elif isinstance(v, float):
        out.append(repr(v))
    elif isinstance(v, (bytes, bytearray)):
        out.append('"' + base64.b64encode(bytes(v)).decode("ascii") + '"')
    elif isinstance(v, datetime.datetime):
        out.append(v.isoformat())
    elif v is None:
        out.append('""')
    else:
        out.append('"' + str(v) + '"')


def seb_json(settings: dict) -> str:
    out: list[str] = []
    _ser(settings, out)
    return "".join(out)


def config_key(settings: dict) -> str:
    return hashlib.sha256(seb_json(settings).encode("utf-8")).hexdigest()


def url_hash(url: str, key: str) -> str:
    return hashlib.sha256((url.split("#")[0] + key).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- the file
def quit_password(secret: str, session_id: str) -> str:
    """Eight letters and digits only the teacher's screen shows; the same for the
    whole session (derived, so a restart does not change the file's key)."""
    d = hmac.new(secret.encode("utf-8"), f"seb-quit:{session_id}".encode("utf-8"),
                 hashlib.sha256).digest()
    letters = "".join(_ALPHABET[b % len(_ALPHABET)] for b in d[:8])
    return letters[:4] + "-" + letters[4:]


def settings_for(origin: str, join_code: str, quit_pw: str) -> dict:
    """The configuration of one class session. Every key is written to the file
    (the key is computed over exactly what SEB reads)."""
    m = re.match(r"^(https?)://([^/:]+)(?::(\d+))?$", origin)
    if not m:
        raise ValueError(f"neplatná adresa servera: {origin!r}")
    host = re.escape(m.group(2))
    return {
        "startURL": f"{origin}/?join={join_code}",
        "quitURL": f"{origin}{QUIT_PATH}",
        "quitURLConfirm": False,
        "allowQuit": True,
        "hashedQuitPassword": hashlib.sha256(quit_pw.encode("utf-8")).hexdigest(),
        "sebConfigPurpose": 0,                 # start an exam (1 would configure the client)
        "sebMode": 0,
        "browserViewMode": 1,                  # full screen
        "allowedDisplaysMaxNumber": 1,
        "enablePrintScreen": False,
        "allowSpellCheck": False,
        "allowDictionaryLookup": False,
        "allowDeveloperConsole": False,
        "allowBrowsingBackForward": False,
        "browserWindowAllowReload": True,
        "browserWindowAllowAddressBar": False,
        "newBrowserWindowByLinkPolicy": 0,     # links never open a new window
        "newBrowserWindowByScriptPolicy": 0,
        "allowDownUploads": False,
        "allowSwitchToApplications": False,
        "allowVirtualMachine": False,
        "allowScreenSharing": False,
        "allowSiri": False,
        "allowDictation": False,
        "enableRightMouse": False,
        "examSessionClearCookiesOnStart": True,
        "examSessionClearCookiesOnEnd": True,
        "sendBrowserExamKey": True,            # the config key hash in every same-host request
        "browserWindowWebView": 3,             # macOS/iPadOS: the modern engine (JS API)
        "URLFilterEnable": True,
        "URLFilterEnableContentFilter": False,  # True would switch the JS API off on macOS
        "urlFilterRegex": True,
        "URLFilterRules": [{"action": 1, "active": True, "regex": True,
                            "expression": f"^https?://{host}(:[0-9]+)?(/.*)?$"}],
    }


def file_bytes(settings: dict) -> bytes:
    """The .seb container: gzip("plnd" + gzip(XML plist)), as SEB saves an
    unencrypted file (seb-file-format.html; BinaryParser.cs reads it)."""
    xml = plistlib.dumps(settings, fmt=plistlib.FMT_XML, sort_keys=True)
    return gzip.compress(b"plnd" + gzip.compress(xml, mtime=0), mtime=0)


def read_file(data: bytes) -> dict:
    """The settings back from a .seb file this module wrote (tests, diagnostics)."""
    raw = gzip.decompress(data)
    if raw[:4] != b"plnd":
        raise ValueError("not an unencrypted SEB file")
    inner = raw[4:]
    if inner[:2] == b"\x1f\x8b":
        inner = gzip.decompress(inner)
    return plistlib.loads(inner)


# ---------------------------------------------------------------- the proof
def proves(key: str, origin: str, request_url: str, header_hash: str,
           js_url: str, js_hash: str) -> bool:
    """True if the request carries a valid proof of the configuration `key`:
    SEB's own header for this request's URL, or the page's JavaScript value for
    a page of this same origin."""
    if header_hash and hmac.compare_digest(header_hash.lower(), url_hash(request_url, key)):
        return True
    if js_hash and js_url and (js_url == origin or js_url.startswith(origin + "/")):
        return hmac.compare_digest(js_hash.lower(), url_hash(js_url, key))
    return False


def seb_link(origin: str, join_code: str) -> str:
    """seb:// (http) or sebs:// (https): the link that opens SEB with the file."""
    scheme = "sebs" if origin.startswith("https://") else "seb"
    return f"{scheme}://{origin.split('://', 1)[1]}/seb/{join_code}.seb"

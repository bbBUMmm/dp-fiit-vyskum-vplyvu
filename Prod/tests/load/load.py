"""load.py -- a light load test of one busy hour (answer 6, 46).

N pupils (default 100: four classes at once, the design target) log in to one
class session, agree, sit the entry test, then work in the lesson: the next
task, an attempt, a question to the assistant and the pulses the page sends,
with the screen lock's heartbeat (static/lockdown.js) all along: a pupil whose
page stays silent is locked, as in a real lesson.
Everything goes over HTTP through the real server (behind the proxy if BASE
points at it). Prints the error count and latency percentiles; exits 1 when
anything failed or p95 is over the budget.

    make load          (starts tests/stack.sh, runs this, removes the stack)
    python3 tests/load/load.py --base http://127.0.0.1:18080 --pupils 100
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

LAT: dict[str, list[float]] = {}
ERRORS: list[str] = []
LOCK = threading.Lock()


def call(base: str, method: str, path: str, body=None, headers=None, name=None, ok=(200,)):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except Exception as e:                       # noqa: BLE001
        with LOCK:
            ERRORS.append(f"{path}: {type(e).__name__} {e}")
        return None
    ms = (time.perf_counter() - t0) * 1000
    with LOCK:
        LAT.setdefault(name or path, []).append(ms)
    if status not in ok:
        with LOCK:
            ERRORS.append(f"{path}: HTTP {status} {raw[:200]!r}")
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return {}


def beat(base, h, i):
    """The screen lock's heartbeat of the pupil's page (one page per pupil)."""
    d = call(base, "POST", "/api/p/guard", {"page": f"load{i}", "nav": "navigate",
                                            "state": {"vis": "visible", "fs": True, "armed": True}},
             h, name="guard")
    if d and d.get("locked"):
        with LOCK:
            ERRORS.append(f"guard: pupil {i} locked")


def pupil_test(base, join, code, i, results):
    d = call(base, "POST", "/api/p/login", {"joinCode": join, "code": code, "device": f"load{i}"}, name="login")
    if not d:
        return
    h = {"X-Token": d["token"]}
    beat(base, h, i)
    call(base, "POST", "/api/p/consent", {"choice": "yes"}, h, name="consent")
    part = d["state"]["part"]
    if not call(base, "POST", "/api/p/test/start", {"part": part}, h, name="test/start"):
        return
    n = 0
    while True:
        it = call(base, "POST", "/api/p/test/item", {"part": part}, h, name="test/item")
        if not it:
            return
        if it["done"]:
            break
        call(base, "POST", "/api/p/test/answer", {"part": part, "item_id": it["item"]["id"], "raw": "?"}, h,
             name="test/answer")
        n += 1
        if n % 3 == 0:
            beat(base, h, i)
    results[i] = h


def pupil_lesson(base, h, i):
    beat(base, h, i)
    for _ in range(3):
        call(base, "GET", "/api/p/lesson/pulse", None, h, name="lesson/pulse")
    t = call(base, "POST", "/api/p/lesson/next", {}, h, name="lesson/next")
    if not t or t.get("done"):
        return
    call(base, "POST", "/api/p/lesson/attempt", {"taskId": t["taskId"], "answer": "pokus", "correct": False,
                                                  "confidence": 40}, h, name="lesson/attempt")
    call(base, "POST", "/api/p/lesson/ask", {"taskId": t["taskId"], "prompt": "Ako mám začať?"}, h,
         name="lesson/ask")
    beat(base, h, i)
    call(base, "POST", "/api/p/lesson/telemetry", {"clicks": 12, "keys": 40, "activeMs": 30000}, h,
         name="lesson/telemetry")
    for _ in range(3):
        call(base, "GET", "/api/p/lesson/pulse", None, h, name="lesson/pulse")


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:18080")
    ap.add_argument("--teacher", default="UCITEL")
    ap.add_argument("--password", default="ucitel-heslo-1")
    ap.add_argument("--class", dest="klass", default="GY-2A")
    ap.add_argument("--topic", default="I1")
    ap.add_argument("--condition", default="G", help="the way of teaching: K, G or A")
    ap.add_argument("--pupils", type=int, default=100)
    ap.add_argument("--p95-budget-ms", type=float, default=800)
    a = ap.parse_args()
    base = a.base.rstrip("/")

    t = call(base, "POST", "/api/t/login", {"code": a.teacher, "password": a.password})
    if not t:
        print("login failed", ERRORS)
        return 1
    th = {"X-Auth": t["token"]}
    codes: list[str] = []
    while len(codes) < a.pupils:
        n = min(60, a.pupils - len(codes))
        codes += call(base, "POST", f"/api/t/classes/{a.klass}/codes", {"count": n}, th)["codes"]
    s = call(base, "POST", "/api/t/sessions", {"classId": a.klass, "topic": a.topic,
                                               "condition": a.condition}, th)["session"]
    sid, join = s["id"], s["joinCode"]
    call(base, "POST", f"/api/t/sessions/{sid}/part", {"part": f"{a.topic}-T1"}, th)

    t0 = time.perf_counter()
    results: dict[int, dict] = {}
    threads = [threading.Thread(target=pupil_test, args=(base, join, c, i, results))
               for i, c in enumerate(codes)]
    for x in threads:
        x.start()
    for x in threads:
        x.join()
    t_test = time.perf_counter() - t0

    call(base, "POST", f"/api/t/sessions/{sid}/part", {"part": "lesson"}, th)
    t1 = time.perf_counter()
    threads = [threading.Thread(target=pupil_lesson, args=(base, h, i)) for i, h in results.items()]
    for x in threads:
        x.start()
    for x in threads:
        x.join()
    t_lesson = time.perf_counter() - t1
    ov = call(base, "GET", f"/api/t/sessions/{sid}", None, th)
    chk = call(base, "POST", f"/api/t/sessions/{sid}/close", {}, th)

    total = sum(len(v) for v in LAT.values())
    allms = [x for v in LAT.values() for x in v]
    print(f"pupils {a.pupils}: finished the test {len(results)}; "
          f"test phase {t_test:.1f} s, lesson phase {t_lesson:.1f} s; requests {total}; errors {len(ERRORS)}")
    print(f"{'endpoint':22} {'n':>6} {'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'max ms':>8}")
    for k in sorted(LAT):
        v = LAT[k]
        print(f"{k:22} {len(v):6d} {statistics.median(v):8.1f} {pct(v, 95):8.1f} {pct(v, 99):8.1f} {max(v):8.1f}")
    p95 = pct(allms, 95)
    print(f"{'ALL':22} {total:6d} {statistics.median(allms):8.1f} {p95:8.1f} {pct(allms, 99):8.1f} {max(allms):8.1f}")
    if ov:
        print("teacher panel:", ov["pupils"], [(x["part"], x["started"], x["finished"]) for x in ov["tests"]])
    if chk:
        print("data check on close:", "OK" if chk.get("ok") else "ERRORS", chk.get("report", {}).get("errors"))
    for e in ERRORS[:10]:
        print("  ERROR", e)
    return 0 if not ERRORS and len(results) == a.pupils and p95 <= a.p95_budget_ms \
        and chk and chk.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

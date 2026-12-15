"""test_app.py -- the merged application, end to end, every role and scenario.

    python -m unittest discover -s tests -v        (from Prod/)

Each test builds a fresh application in a temporary folder and talks to it
through WSGI exactly as a browser would through the server. The research
invariants of the kit are checked again here, because moving code from 30
processes into one is exactly the kind of change that breaks them silently:
the conditions differ only in the assistant, nothing is written before a yes,
a withdrawal deletes, the assistant is unreachable during a test, the logs
keep the format the analysis reads.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

import support
from support import Client, World, config_dict, release_all

import consent as cs                                  # noqa: E402  (app/core)
import datacheck                                      # noqa: E402
import linkage                                        # noqa: E402
import providers                                      # noqa: E402
from app import seb                                   # noqa: E402
from app.lockdown import LOST_AFTER                   # noqa: E402
from app.config import ConfigError, from_dict         # noqa: E402
from events import pseudonymise                       # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent


def lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


class Recorder(providers.Provider):
    """A model that records what it was sent and answers a fixed text."""
    name = "recorder"

    def __init__(self, text="Čo už o úlohe vieš?"):
        self.text, self.calls = text, []

    def complete(self, messages, max_tokens=300):
        self.calls.append([dict(m) for m in messages])
        return providers.Reply(self.text, self.name, "rec-1", 5)


class Base(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.t = self.w.staff("UCITEL")

    def tearDown(self):
        self.w.close()

    # --- helpers -----------------------------------------------------------------
    def codes(self, cid="GY-2A", n=6):
        r = self.t.post(f"/api/t/classes/{cid}/codes", {"count": n})
        self.assertEqual(r.status, 200, r.text)
        return r.json["codes"]

    # the way of teaching the tests use for each topic, unless a test says otherwise
    WAY = {"I1": "A", "F1": "K"}

    def session(self, cid="GY-2A", topic="I1", staff=None, **extra):
        staff = staff or self.t
        extra.setdefault("condition", self.WAY.get(topic))
        r = staff.post("/api/t/sessions", dict(classId=cid, topic=topic, **extra))
        self.assertEqual(r.status, 200, r.text)
        return r.json["session"]

    def part(self, sid, part, staff=None, confirm=False, release=True):
        """Start a part. The lesson: the teacher also launches every mandatory task
        (release=False: none, as when the lesson has just started)."""
        r = (staff or self.t).post(f"/api/t/sessions/{sid}/part", {"part": part, "confirm": confirm})
        self.assertEqual(r.status, 200, r.text)
        if part == "lesson" and release and r.json.get("lesson"):
            release_all(staff or self.t, sid)
        return r.json

    def room(self, sid):
        return self.w.ctx.registry.open[sid]

    def school_dir(self, school="GY") -> Path:
        return self.w.ctx.data_dir / "schools" / school

    def pupil_yes(self, jc, code, **kw):
        p = self.w.pupil(jc, code, **kw)
        r = p.post("/api/p/consent", {"choice": "yes"})
        self.assertEqual(r.status, 200, r.text)
        return p

    def sit_test(self, p, part, answer_all=True):
        r = p.post("/api/p/test/start", {"part": part})
        self.assertEqual(r.status, 200, r.text)
        n = 0
        while True:
            r = p.post("/api/p/test/item", {"part": part})
            self.assertEqual(r.status, 200, r.text)
            if r.json["done"]:
                return n
            it = r.json["item"]
            raw = "?" if it.get("skip") else ("0" if it["format"] in ("mc4", "mc3", "choice") else "neviem")
            body = {"part": part, "item_id": it["id"], "raw": raw}
            if it["jol"] and raw != "?":
                body["jol"] = 50
            r = p.post("/api/p/test/answer", body)
            self.assertEqual(r.status, 200, r.text)
            n += 1
            if not answer_all and n >= 2:
                return n


# =========================================================================
class TestConfig(unittest.TestCase):
    def setUp(self):
        support.test_env()

    def err(self, raw, frag):
        with self.assertRaises(ConfigError) as cm:
            from_dict(raw, None)
        self.assertIn(frag, str(cm.exception))

    def test_plain_password(self):
        """password = "bocm" in the file: any length, the login is case-blind in
        the code and exact in the password; not together with password_hash."""
        plain = {"code": "bocm", "name": "bocm", "role": "teacher", "school": "GY",
                 "classes": ["GY-2A"], "subjects": ["informatika"], "password": "bocm"}
        w = World(users=config_dict()["users"] + [plain])
        try:
            self.assertEqual(Client(w.app).post("/api/t/login", {"code": "bocm", "password": "bocm"}).status, 200)
            self.assertEqual(Client(w.app).post("/api/t/login", {"code": "BOCM", "password": "bocm"}).status, 200)
            self.assertNotEqual(Client(w.app).post("/api/t/login", {"code": "bocm", "password": "BOCM"}).status, 200)
        finally:
            w.close()
        both = dict(config_dict()["users"][0], password="x")
        self.err(config_dict(users=[both]), "nie oboje")
        self.err(config_dict(users=[dict(plain, password="")]), "heslo je prázdne")
        neither = {k: v for k, v in config_dict()["users"][0].items() if k != "password_hash"}
        self.err(config_dict(users=[neither]), "chýba password")

    def test_valid(self):
        cfg = from_dict(config_dict(), None)
        self.assertEqual(sorted(cfg.schools), ["GY", "TC"])
        self.assertEqual(cfg.schools["GY"].salt, support.SALTS["SALT_GY"])
        self.assertEqual(cfg.runs_dir, ROOT / "RUNS")              # Prod/RUNS
        os.environ["APP_RUNS_DIR"] = "/somewhere/RUNS"
        try:
            self.assertEqual(from_dict(config_dict(), None).runs_dir, Path("/somewhere/RUNS"))
        finally:
            os.environ.pop("APP_RUNS_DIR", None)

    def test_confusable_school_code(self):
        d = config_dict()
        d["schools"][0]["id"] = "GO"
        self.err(d, "zameniteľných")

    def test_old_school_keys_are_refused_with_what_to_do(self):
        for key, value, frag in (("kind", "study", "testovací beh"),
                                 ("salt", "abcdefghijklmnopq", "SALT_GY"),
                                 ("salt_env", "SALT_GY", "SALT_GY")):
            d = config_dict()
            d["schools"][0][key] = value
            self.err(d, frag)

    def test_missing_salt(self):
        os.environ.pop("SALT_GY")
        self.err(config_dict(), "SALT_GY")

    def test_short_salt(self):
        os.environ["SALT_GY"] = "short"
        self.err(config_dict(), "prikrátka")

    def test_salt_from_a_file(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("salt-from-a-docker-secret-file\n")
        os.environ.pop("SALT_GY")
        os.environ["SALT_GY_FILE"] = f.name
        try:
            self.assertEqual(from_dict(config_dict(), None).schools["GY"].salt,
                             "salt-from-a-docker-secret-file")
        finally:
            os.environ.pop("SALT_GY_FILE", None)
            os.unlink(f.name)

    def test_class_labels_unique_in_a_school(self):
        d = config_dict()
        d["classes"][1]["label"] = "2.A"
        self.err(d, "už má triedu s označením 2.A")

    def test_teacher_class_of_other_school(self):
        d = config_dict()
        d["users"][1]["classes"] = ["GY-2A", "TC-1"]
        self.err(d, "nie je zo školy")

    def test_needs_admin(self):
        d = config_dict()
        d["users"] = [u for u in d["users"] if u["role"] != "admin"]
        self.err(d, "admin")

    def test_weak_hash_refused_outside_tests(self):
        os.environ.pop("APP_TEST_MODE", None)
        try:
            self.err(config_dict(), "príliš slabý")
        finally:
            os.environ["APP_TEST_MODE"] = "1"

    def test_openai_without_key(self):
        os.environ.pop("STUDY_API_KEY", None)
        d = config_dict()
        d["assistant"] = {"provider": "openai"}
        self.err(d, "STUDY_API_KEY")

    def test_network(self):
        d = config_dict()
        d["schools"][0]["allowed_networks"] = ["not-a-net"]
        self.err(d, "nie je sieť")


# =========================================================================
class TestStaff(Base):
    def test_login_wrong_and_right(self):
        c = Client(self.w.app)
        r = c.post("/api/t/login", {"code": "UCITEL", "password": "zle-heslo-12345"})
        self.assertEqual(r.status, 401)
        r2 = c.post("/api/t/login", {"code": "NIKTO", "password": "zle-heslo-12345"})
        self.assertEqual(r2.status, 401)
        self.assertEqual(r.json["error"], r2.json["error"])      # no hint which codes exist
        r = c.post("/api/t/login", {"code": "ucitel", "password": support.PASSWORDS["UCITEL"]})
        self.assertEqual(r.status, 200)

    def test_rate_limit_per_code(self):
        c = Client(self.w.app)
        for _ in range(10):
            c.post("/api/t/login", {"code": "UCITEL", "password": "zle-heslo-12345"})
        r = c.post("/api/t/login", {"code": "UCITEL", "password": support.PASSWORDS["UCITEL"]})
        self.assertEqual(r.status, 429)

    def test_logout_and_no_token(self):
        self.assertEqual(Client(self.w.app).get("/api/t/me").status, 401)
        self.assertEqual(self.t.post("/api/t/logout").status, 200)
        self.assertEqual(self.t.get("/api/t/me").status, 401)

    def test_token_survives_restart(self):
        self.w.restart()
        self.t.app = self.w.app
        self.assertEqual(self.t.get("/api/t/me").status, 200)

    def test_me_and_classes_scope(self):
        f = self.w.staff("FYZIKAR")
        me = f.get("/api/t/me").json
        self.assertEqual({t["subject"] for t in me["topics"]}, {"fyzika"})
        cls = f.get("/api/t/classes").json["classes"]
        self.assertEqual([c["id"] for c in cls], ["GY-2A"])
        v = self.w.staff("VEDUCI")
        self.assertEqual(len(v.get("/api/t/classes").json["classes"]), 3)
        self.assertFalse(v.get("/api/t/me").json["can"]["write"])


class TestCodes(Base):
    def test_issue_and_format(self):
        codes = self.codes(n=12)
        self.assertEqual(len(set(codes)), 12)
        for c in codes:
            self.assertEqual(linkage.verify(c, "GY"), linkage.normalise(c))
            self.assertRegex(c, r"^GY-[A-Z0-9]{5}-[A-Z0-9]$")
        lst = self.t.get("/api/t/classes/GY-2A/codes").json["codes"]
        self.assertEqual(len(lst), 12)

    def test_permissions_and_bounds(self):
        f = self.w.staff("FYZIKAR")
        self.assertEqual(f.post("/api/t/classes/GY-2B/codes", {"count": 2}).status, 403)
        v = self.w.staff("VEDUCI")
        self.assertEqual(v.post("/api/t/classes/GY-2A/codes", {"count": 2}).status, 403)
        self.assertEqual(self.t.post("/api/t/classes/GY-2A/codes", {"count": 0}).status, 400)
        self.assertEqual(self.t.post("/api/t/classes/GY-2A/codes", {"count": 61}).status, 400)
        self.assertEqual(self.t.post("/api/t/classes/XX/codes", {"count": 2}).status, 404)


class TestSessions(Base):
    def test_teacher_picks_the_way_of_teaching(self):
        self.codes()
        for bad in (None, "", "X"):
            r = self.t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": bad})
            self.assertEqual(r.status, 400)
            self.assertIn("Vyberte spôsob hodiny", r.json["error"])
        s = self.session(topic="I1", condition="G")
        self.assertEqual(s["condition"], "G")
        self.assertEqual(len(s["joinCode"]), 6)
        self.assertEqual(s["period"], 1)
        # the choice is written into the lesson's record
        self.part(s["id"], "lesson")
        log = self.school_dir() / f"events_{s['id']}.jsonl"
        self.assertEqual({r["condition"] for r in lines(log)}, {"G"})
        self.assertEqual(self.room(s["id"]).lesson.condition, "G")

    def test_topic_without_lesson(self):
        # a topic with tests only: F1 in a copy of the content without its lesson
        tmp = Path(tempfile.mkdtemp(prefix="vyskum-content-"))
        w = None
        try:
            content = tmp / "content"
            shutil.copytree(ROOT / "content", content)
            toml = content / "topics.toml"
            text = toml.read_text(encoding="utf-8")
            self.assertIn('lesson = "tasks/f1_kruznica_a_slnecna_sustava.json"', text)
            toml.write_text(text.replace('lesson = "tasks/f1_kruznica_a_slnecna_sustava.json"', 'lesson = ""'),
                            encoding="utf-8")
            w = World(app=dict(config_dict()["app"], content_dir=str(content)))
            t = w.staff("UCITEL")
            t.post("/api/t/classes/GY-2A/codes", {"count": 2})
            topics = {x["id"]: x for x in t.get("/api/t/me").json["topics"]}
            self.assertFalse(topics["F1"]["hasLesson"])
            r = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "F1"})
            self.assertEqual(r.status, 200, r.text)
            s = r.json["session"]
            self.assertIsNone(s["condition"])
            self.assertFalse(s["hasLesson"])
            ids = [p["id"] for p in t.get(f"/api/t/sessions/{s['id']}").json["parts"]]
            self.assertNotIn("lesson", ids)
            self.assertIn("F1-T1", ids)
            self.assertIn("D0", ids)
        finally:
            if w:
                w.close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_permissions_and_guards(self):
        f = self.w.staff("FYZIKAR")
        self.codes()
        self.assertEqual(f.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1",
                                                    "condition": "A"}).status, 403)
        r = self.t.post("/api/t/sessions", {"classId": "GY-2B", "topic": "I1", "condition": "A"})
        self.assertEqual(r.status, 409)                               # no codes yet
        self.session()
        self.assertEqual(self.t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "F1",
                                                         "condition": "G"}).status, 409)

    def test_teacher_of_other_subject_cannot_see_session(self):
        self.codes()
        s = self.session(topic="I1")
        f = self.w.staff("FYZIKAR")
        self.assertEqual(f.get(f"/api/t/sessions/{s['id']}").status, 403)
        self.assertEqual(f.post(f"/api/t/sessions/{s['id']}/part", {"part": "I1-T1"}).status, 403)

    def test_part_validation(self):
        self.codes()
        s = self.session(topic="I1")
        r = self.t.post(f"/api/t/sessions/{s['id']}/part", {"part": "F1-T1"})
        self.assertEqual(r.status, 400)
        r = self.t.post(f"/api/t/sessions/{s['id']}/part", {"part": "BANK:BACKGROUND"})
        self.assertEqual(r.status, 403)
        a = self.w.staff("ADMIN")
        self.part(s["id"], "BANK:BACKGROUND", staff=a)

    def test_t4_warning(self):
        self.codes()
        s = self.session(topic="I1")
        r = self.t.post(f"/api/t/sessions/{s['id']}/part", {"part": "I1-T4"})
        self.assertEqual(r.status, 200)
        self.assertTrue(r.json["needConfirm"])
        self.assertIsNone(self.room(s["id"]).part)                    # nothing changed
        self.part(s["id"], "I1-T3")
        r = self.t.post(f"/api/t/sessions/{s['id']}/part", {"part": "I1-T4"})
        self.assertTrue(r.json["needConfirm"])                        # before 21 days
        self.assertIn("21 dní", r.json["warning"])
        self.part(s["id"], "I1-T4", confirm=True)
        self.assertEqual(self.room(s["id"]).part, "I1-T4")

    def test_viewer_cannot_change(self):
        self.codes()
        s = self.session()
        v = self.w.staff("VEDUCI")
        self.assertEqual(v.get(f"/api/t/sessions/{s['id']}").status, 200)
        self.assertEqual(v.post(f"/api/t/sessions/{s['id']}/part", {"part": "lesson"}).status, 403)
        self.assertEqual(v.post(f"/api/t/sessions/{s['id']}/close").status, 403)


# =========================================================================
class TestPupilLogin(Base):
    def setUp(self):
        super().setUp()
        self.c = self.codes()
        self.s = self.session()

    def test_wrong_join_code(self):
        c = Client(self.w.app)
        r = c.post("/api/p/login", {"joinCode": "999999", "code": self.c[0]})
        self.assertEqual(r.status, 400)
        self.assertEqual(r.json["field"], "joinCode")

    def test_typo_in_code_is_explained(self):
        code = linkage.normalise(self.c[0])
        bad = code[:-1] + ("A" if code[-1] != "A" else "C")
        r = Client(self.w.app).post("/api/p/login", {"joinCode": self.s["joinCode"], "code": bad})
        self.assertEqual(r.status, 400)
        self.assertIn("preklep", r.json["error"])

    def test_code_of_other_class(self):
        other = self.codes("GY-2B", 1)[0]
        r = Client(self.w.app).post("/api/p/login", {"joinCode": self.s["joinCode"], "code": other})
        self.assertEqual(r.status, 400)
        self.assertIn("nepatrí", r.json["error"])

    def test_any_typed_form_is_the_same_pupil(self):
        a = self.w.pupil(self.s["joinCode"], self.c[0])
        b = self.w.pupil(" " + self.s["joinCode"][:3] + " " + self.s["joinCode"][3:],
                         self.c[0].lower().replace("-", ""), device="dev2")
        self.assertEqual(len(self.room(self.s["id"]).pupils), 1)
        self.assertEqual(self.room(self.s["id"]).overview(False)["pupils"]["multiDevice"], 1)
        self.assertNotEqual(a.headers["X-Token"], b.headers["X-Token"])

    def test_failed_codes_are_rate_limited(self):
        c = Client(self.w.app, ip="10.9.9.9")
        for _ in range(60):
            c.post("/api/p/login", {"joinCode": "111111", "code": self.c[0]})
        r = c.post("/api/p/login", {"joinCode": self.s["joinCode"], "code": self.c[0]})
        self.assertEqual(r.status, 429)

    def test_school_network(self):
        raw = config_dict()
        raw["schools"][0]["allowed_networks"] = ["192.0.2.0/24"]
        w = World(schools=raw["schools"])
        try:
            t = w.staff("UCITEL")
            code = t.post("/api/t/classes/GY-2A/codes", {"count": 1}).json["codes"][0]
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A"}).json["session"]
            r = Client(w.app, ip="10.1.1.1").post("/api/p/login", {"joinCode": s["joinCode"], "code": code})
            self.assertEqual(r.status, 403)
            r = Client(w.app, ip="192.0.2.15").post("/api/p/login", {"joinCode": s["joinCode"], "code": code})
            self.assertEqual(r.status, 200)
        finally:
            w.close()

    def test_closed_session(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.t.post(f"/api/t/sessions/{self.s['id']}/close")
        r = p.get("/api/p/state")                       # polling: a state, not an error
        self.assertEqual(r.status, 200)
        self.assertTrue(r.json["closed"])
        self.assertTrue(p.get("/api/p/lesson/pulse").json["closed"])
        self.assertTrue(p.post("/api/p/test/ping", {"part": "I1-T1"}).json["closed"])
        r = p.post("/api/p/lesson/next")                # an action: refused
        self.assertEqual(r.status, 409)
        self.assertTrue(r.json["closed"])
        r = Client(self.w.app).post("/api/p/login", {"joinCode": self.s["joinCode"], "code": self.c[0]})
        self.assertEqual(r.status, 400)

    def test_bad_token(self):
        r = Client(self.w.app).get("/api/p/state", headers={"X-Token": "nope"})
        self.assertEqual(r.status, 401)


# =========================================================================
class TestConsent(Base):
    def setUp(self):
        super().setUp()
        self.c = self.codes()
        self.s = self.session(topic="I1")          # condition A
        self.log = self.school_dir() / f"events_{self.s['id']}.jsonl"

    def mine(self, p_code):
        p = self.room(self.s["id"]).pseudonym(p_code)
        return [r for r in lines(self.log) if r.get("pseudonym") == p]

    def test_the_words_of_the_rights(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        t = p.post("/api/p/consent", {}).json["text"]
        self.assertFalse([x for x in t["rights"] if "známku" in x])
        self.assertEqual(t["rightsNote"],
                         "Tieto tvoje práva vyplývajú zo základných GDPR pravidiel narábania s údajmi v EÚ.")

    def test_nothing_before_yes(self):
        self.part(self.s["id"], "lesson")
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertEqual(p.login["consent"]["state"], "pending")
        p.post("/api/p/lesson/next")
        self.assertEqual(self.mine(self.c[0]), [])
        p.post("/api/p/consent", {"choice": "yes"})
        kinds = [r["kind"] for r in self.mine(self.c[0])]
        self.assertEqual(kinds[:2], ["consent", "login"])
        rec = self.mine(self.c[0])[0]
        self.assertEqual(rec["version"], self.room(self.s["id"]).consent_version)
        self.assertEqual(rec["scope"], "session")
        for k in ("school", "classId", "topicId", "appVersion", "contentVersion"):
            self.assertIn(k, rec)

    def test_no_records_nothing_but_works(self):
        self.part(self.s["id"], "lesson")
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertEqual(p.post("/api/p/consent", {"choice": "no"}).json["state"], "no")
        t = p.post("/api/p/lesson/next").json
        self.assertEqual(p.post("/api/p/lesson/attempt", {"taskId": t["taskId"], "answer": "x",
                                                          "rating": "sure_wrong"}).status, 200)
        self.assertEqual(self.mine(self.c[0]), [])

    def test_withdraw_purges_lesson_and_tests(self):
        self.part(self.s["id"], "I1-T1")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.sit_test(p, "I1-T1", answer_all=False)
        tlog = self.school_dir() / f"odpovede_{self.s['id']}_I1-T1.jsonl"
        self.assertTrue(any(r["ev"] == "answer" for r in lines(tlog)))
        self.part(self.s["id"], "lesson")
        p.post("/api/p/lesson/next")
        r = p.post("/api/p/consent", {"choice": "no"})
        self.assertTrue(r.json["purged"])
        self.assertEqual([x["kind"] for x in self.mine(self.c[0])], ["consent_withdrawn"])
        self.assertEqual([x["ev"] for x in lines(tlog)], ["withdraw"])
        pseud = self.room(self.s["id"]).pseudonym(self.c[0])
        self.assertNotIn(pseud, self.w.ctx.store.consents_of(self.s["id"]))
        # the data check is happy: nothing left before the marker
        rep = datacheck.Report()
        datacheck.check_lesson(self.log, rep)
        datacheck.check_test(tlog, rep)
        self.assertTrue(rep.ok, rep.errors)

    def test_paper_list_without_code_never_records(self):
        a = self.w.staff("ADMIN")
        r = a.post("/api/a/classes/GY-2A/consent", {"enabled": True, "codes": [self.c[1]]})
        self.assertEqual(r.status, 200, r.text)
        self.part(self.s["id"], "lesson")
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertEqual(p.login["consent"]["state"], "none")
        self.assertEqual(p.post("/api/p/consent", {"choice": "yes"}).status, 403)
        p.post("/api/p/lesson/next")
        self.assertEqual(self.mine(self.c[0]), [])
        q = self.w.pupil(self.s["joinCode"], self.c[1])
        self.assertEqual(q.login["consent"]["state"], "pending")

    def test_paper_list_validation(self):
        a = self.w.staff("ADMIN")
        r = a.post("/api/a/classes/GY-2A/consent", {"enabled": True, "codes": "GY-ZZZZZ-Z\n" + self.c[0]})
        self.assertEqual(r.status, 400)
        self.assertEqual(self.t.post("/api/a/classes/GY-2A/consent", {"codes": []}).status, 403)
        self.assertEqual(self.t.get("/api/a/classes/GY-2A/consent").status, 403)


# =========================================================================
class TestTests(Base):
    def setUp(self):
        super().setUp()
        self.c = self.codes()
        self.s = self.session(topic="I1")
        self.part(self.s["id"], "I1-T1")
        self.tlog = self.school_dir() / f"odpovede_{self.s['id']}_I1-T1.jsonl"

    def test_full_sitting_and_record_order(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        info = p.get("/api/p/test/info").json
        self.assertEqual(info["part"], "I1-T1")
        self.assertEqual(info["section"], "testy")
        n = self.sit_test(p, "I1-T1")
        self.assertEqual(n, info["items"])
        evs = [r["ev"] for r in lines(self.tlog)]
        self.assertEqual(evs[:2], ["consent", "start"])
        self.assertEqual(evs[-1], "finish")
        self.assertEqual(evs.count("answer"), n)
        rec = lines(self.tlog)[2]
        for k in ("school", "classId", "topicId", "contentVersion"):
            self.assertIn(k, rec)
        rep = datacheck.Report()
        datacheck.check_test(self.tlog, rep)
        self.assertTrue(rep.ok, rep.errors)

    def test_answer_checks(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/test/start", {"part": "I1-T1"})
        it = p.post("/api/p/test/item", {"part": "I1-T1"}).json["item"]
        self.assertEqual(p.post("/api/p/test/answer", {"part": "I1-T1", "item_id": it["id"], "raw": ""}).status, 400)
        self.assertEqual(p.post("/api/p/test/answer", {"part": "I1-T1", "item_id": "A99", "raw": "1"}).status, 400)
        if it["format"] in ("choice", "mr"):
            self.assertEqual(p.post("/api/p/test/answer", {"part": "I1-T1", "item_id": it["id"], "raw": "9"}).status, 400)

    def test_jol_required_on_knowledge_items(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/test/start", {"part": "I1-T1"})
        while True:
            it = p.post("/api/p/test/item", {"part": "I1-T1"}).json["item"]
            if it["jol"]:
                break
            p.post("/api/p/test/answer", {"part": "I1-T1", "item_id": it["id"], "raw": "?"})
        raw = "0" if it["format"] in ("mr", "choice") else "moja odpoveď"
        r = p.post("/api/p/test/answer", {"part": "I1-T1", "item_id": it["id"], "raw": raw})
        self.assertEqual(r.status, 400)
        r = p.post("/api/p/test/answer", {"part": "I1-T1", "item_id": it["id"], "raw": raw, "jol": 70})
        self.assertEqual(r.status, 200)

    def test_one_code_one_sitting_across_sessions(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.sit_test(p, "I1-T1")
        r = p.post("/api/p/test/start", {"part": "I1-T1"})
        self.assertEqual(r.status, 409)
        self.t.post(f"/api/t/sessions/{self.s['id']}/close")
        s2 = self.session(topic="I1")
        self.part(s2["id"], "I1-T1")
        q = self.pupil_yes(s2["joinCode"], self.c[0])
        r = q.post("/api/p/test/start", {"part": "I1-T1"})
        self.assertEqual(r.status, 409)
        self.assertTrue(r.json["done"])

    def test_second_device_and_takeover(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0], device="aaa")
        p.post("/api/p/test/start", {"part": "I1-T1"})
        q = self.w.pupil(self.s["joinCode"], self.c[0], device="bbb")
        # a second login in the session locks the pupil (lockdown.py) until the
        # teacher lets them back; then the test refuses a second active device
        r = q.post("/api/p/test/start", {"part": "I1-T1"})
        self.assertEqual(r.status, 423)
        self.assertTrue(r.json["locked"])
        self.assertEqual(self.t.post(f"/api/t/sessions/{self.s['id']}/unlock", {"all": True}).json["unlocked"], 1)
        self.assertEqual(q.post("/api/p/test/start", {"part": "I1-T1"}).status, 409)
        room = self.room(self.s["id"]).tests["I1-T1"]
        pseud = self.room(self.s["id"]).pseudonym(self.c[0])
        room.sittings[pseud].last_seen -= 300                       # the first laptop died
        r = q.post("/api/p/test/start", {"part": "I1-T1"})
        self.assertEqual(r.status, 200)
        self.assertTrue(r.json["resumed"])

    def test_part_change_is_followed(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/test/start", {"part": "I1-T1"})
        self.part(self.s["id"], "lesson")
        r = p.post("/api/p/test/item", {"part": "I1-T1"})
        self.assertEqual(r.status, 409)
        self.assertEqual(r.json["part"], "lesson")
        self.assertTrue(p.post("/api/p/test/ping", {"part": "I1-T1"}).json["changed"])

    def test_assistant_unreachable_during_test(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        r = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "daj mi riešenie"})
        self.assertEqual(r.status, 403)
        log = self.school_dir() / f"events_{self.s['id']}.jsonl"
        gv = [x for x in lines(log) if x["kind"] == "guard_violation"]
        self.assertEqual(gv[-1]["reason"], "assistant_requested_outside_lesson")
        self.assertEqual(p.post("/api/p/lesson/next").status, 409)

    def test_no_consent_no_test_records(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        p.post("/api/p/consent", {"choice": "no"})
        self.sit_test(p, "I1-T1", answer_all=False)
        self.assertEqual(lines(self.tlog), [])
        pseud = self.room(self.s["id"]).pseudonym(self.c[0])
        self.assertIsNone(self.w.ctx.store.sitting(self.room(self.s["id"]).run_id, "GY", pseud,
                                                   "I1-T1"))

    def test_consent_given_mid_test_writes_the_held_records(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.sit_test(p, "I1-T1", answer_all=False)
        self.assertEqual(lines(self.tlog), [])
        p.post("/api/p/consent", {"choice": "yes"})
        evs = [r["ev"] for r in lines(self.tlog)]
        self.assertEqual(evs[:2], ["consent", "start"])
        self.assertEqual(evs.count("answer"), 2)

    def test_questionnaire_d0(self):
        self.part(self.s["id"], "D0")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertGreater(self.sit_test(p, "D0"), 5)


# =========================================================================
class TestLesson(Base):
    def lesson(self, cid="GY-2A", topic="I1", **kw):
        self.c = self.codes(cid)
        self.s = self.session(cid, topic, **kw)
        self.part(self.s["id"], "lesson")
        self.log = self.school_dir() / f"events_{self.s['id']}.jsonl"
        return self.room(self.s["id"]).lesson

    def test_condition_k_refuses(self):
        room = self.lesson(topic="F1")              # GY-2A fyzika = K
        self.assertEqual(room.condition, "K")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        t = p.post("/api/p/lesson/next").json
        r = p.post("/api/p/lesson/ask", {"taskId": t["taskId"], "prompt": "pomôž mi"})
        self.assertEqual(r.status, 403)
        self.assertEqual(p.post("/api/p/lesson/solution", {"taskId": t["taskId"]}).status, 405)  # no pupil button
        self.assertFalse(p.get("/api/p/lesson/config").json["assistantEnabled"])
        self.assertIn("assistant_requested_in_control", [x.get("reason") for x in lines(self.log)])

    def test_g_has_no_system_prompt_a_has_one(self):
        rec_g = Recorder()
        room = self.lesson("GY-2A", "F1", condition="G")
        room.provider = rec_g
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        t = p.post("/api/p/lesson/next").json
        p.post("/api/p/lesson/ask", {"taskId": t["taskId"], "prompt": "ako mám začať?"})
        self.assertEqual([m["role"] for m in rec_g.calls[0]], ["user"])
        self.t.post(f"/api/t/sessions/{self.s['id']}/close")
        s2 = self.session("GY-2A", "I1")              # informatika = A
        self.part(s2["id"], "lesson")
        rec_a = Recorder()
        self.room(s2["id"]).lesson.provider = rec_a
        q = self.pupil_yes(s2["joinCode"], self.c[0])
        t = q.post("/api/p/lesson/next").json
        q.post("/api/p/lesson/ask", {"taskId": t["taskId"], "prompt": "ako mám začať?"})
        msgs = rec_a.calls[0]
        self.assertEqual(msgs[0]["role"], "system")
        self.assertIn("ABSOLÚTNE PRAVIDLÁ", msgs[0]["content"])
        self.assertEqual(msgs[-1], {"role": "user", "content": "ako mám začať?"})

    def test_guard_replaces_a_finished_answer(self):
        room = self.lesson(topic="I1")
        task = room.by_id["U1"]
        room.provider = Recorder(f"Výsledok je {task.answer}.")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        r = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "daj mi výsledok"})
        self.assertNotIn(task.answer, r.json["text"])
        gv = [x for x in lines(self.log) if x["kind"] == "guard_violation"]
        self.assertTrue(gv and "contains_reference_answer" in gv[-1]["violations"])
        reply = [x for x in lines(self.log) if x["kind"] == "assistant_reply"][-1]
        self.assertTrue(reply["guarded"])
        self.assertNotIn("text", reply)                               # replies are never stored

    def test_no_gate_and_peqi_label(self):
        self.lesson(topic="I1")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        # the pupil has no way to the solution: only the teacher shows it
        self.assertEqual(p.post("/api/p/lesson/explain", {"taskId": "U1", "text": "x"}).status, 404)
        self.assertIsNone(p.get("/api/p/lesson/solution").json["solution"])
        p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "napíš mi celý kód"})
        prompt = [x for x in lines(self.log) if x["kind"] == "prompt"][-1]
        self.assertEqual(prompt["peqiLevel"], "L0")

    def test_adaptive_scaffold(self):
        self.lesson(topic="I1")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        t = p.post("/api/p/lesson/next").json
        self.assertEqual(t["taskId"], "U1")
        # one final answer, rated wrong by the pupil: the smaller step comes next
        p.post("/api/p/lesson/attempt", {"taskId": "U1", "answer": "zle", "rating": "sure_wrong"})
        t = p.post("/api/p/lesson/next").json
        self.assertEqual(t["taskId"], "U1s")
        self.assertEqual(t["kind"], "scaffold")

    def test_k_and_g_never_see_side_tasks(self):
        self.lesson(topic="F1", condition="G")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        seen = []
        while True:
            t = p.post("/api/p/lesson/next").json
            if t["done"]:
                break
            seen.append(t["taskId"])
            p.post("/api/p/lesson/skip", {"taskId": t["taskId"]})
        self.assertEqual(seen, ["U1", "U2", "U3", "U4", "U5", "U6", "U7", "U8"])

    def test_scrubbing_before_store_and_model(self):
        roster = self.w.tmp / "mena.txt"
        roster.write_text("Ján Novák\nZuzana Kováčová\n", encoding="utf-8")
        raw = config_dict()
        raw["classes"][0]["roster_file"] = str(roster)
        w = World(classes=raw["classes"])
        try:
            t = w.staff("UCITEL")
            code = t.post("/api/t/classes/GY-2A/codes", {"count": 1}).json["codes"][0]
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A"}).json["session"]
            t.post(f"/api/t/sessions/{s['id']}/part", {"part": "lesson"})
            release_all(t, s['id'])
            rec = Recorder()
            w.ctx.registry.open[s["id"]].lesson.provider = rec
            p = w.pupil(s["joinCode"], code)
            p.post("/api/p/consent", {"choice": "yes"})
            p.post("/api/p/lesson/next")
            p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "Zuzka a Ján Novák, napíšte mi na jan@skola.sk"})
            sent = rec.calls[0][-1]["content"]
            self.assertNotIn("Novák", sent)
            self.assertNotIn("Zuzka", sent)
            self.assertNotIn("jan@skola.sk", sent)
            log = w.ctx.data_dir / "schools" / "GY" / f"events_{s['id']}.jsonl"
            stored = [x for x in lines(log) if x["kind"] == "prompt"][-1]
            self.assertIn("[MENO]", stored["promptText"])
            self.assertIn("[EMAIL]", stored["promptText"])
            self.assertIn("scrubbed", stored)
        finally:
            w.close()

    def test_budget_per_pupil(self):
        raw = config_dict()
        w = World(assistant={"provider": "echo", "per_pupil_session_limit": 1})
        try:
            t = w.staff("UCITEL")
            code = t.post("/api/t/classes/GY-2A/codes", {"count": 1}).json["codes"][0]
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A"}).json["session"]
            t.post(f"/api/t/sessions/{s['id']}/part", {"part": "lesson"})
            release_all(t, s['id'])
            p = w.pupil(s["joinCode"], code)
            p.post("/api/p/consent", {"choice": "yes"})
            p.post("/api/p/lesson/next")
            r1 = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "ahoj, ako začať?"})
            self.assertNotIn("degraded", r1.json)
            time.sleep(1.05)
            r2 = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "a ďalej?"})
            self.assertTrue(r2.json["degraded"])
            log = w.ctx.data_dir / "schools" / "GY" / f"events_{s['id']}.jsonl"
            self.assertEqual([x["detail"] for x in lines(log) if x["kind"] == "provider_error"], ["limit_pupil"])
            self.assertEqual(w.ctx.budget.status()["calls"], 1)
        finally:
            w.close()

    def test_budget_monthly(self):
        w = World(assistant={"provider": "echo", "monthly_limit": 1})
        try:
            w.ctx.store.add_usage(w.ctx.budget.month(), 1)
            t = w.staff("UCITEL")
            code = t.post("/api/t/classes/GY-2A/codes", {"count": 1}).json["codes"][0]
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A"}).json["session"]
            t.post(f"/api/t/sessions/{s['id']}/part", {"part": "lesson"})
            release_all(t, s['id'])
            p = w.pupil(s["joinCode"], code)
            p.post("/api/p/lesson/next")
            self.assertTrue(p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "pomoc"}).json["degraded"])
        finally:
            w.close()

    def test_assistant_counter(self):
        """The admin's counter: per month, model and condition, every kind of question."""
        w = World(assistant={"provider": "echo", "per_pupil_session_limit": 3})
        try:
            t = w.staff("UCITEL")
            codes = t.post("/api/t/classes/GY-2A/codes", {"count": 2}).json["codes"]
            month = w.ctx.budget.month()

            def lesson(cond):
                s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1",
                                               "condition": cond}).json["session"]
                t.post(f"/api/t/sessions/{s['id']}/part", {"part": "lesson"})
                release_all(t, s['id'])
                return s

            def ask(p, text):
                time.sleep(1.05)                       # ASK_MIN_INTERVAL
                r = p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": text})
                self.assertEqual(r.status, 200, r.text)
                return r.json

            s = lesson("A")
            p = w.pupil(s["joinCode"], codes[0])
            p.post("/api/p/lesson/next")
            self.assertNotIn("degraded", ask(p, "ako začať?"))            # a call
            self.assertEqual(ask(p, "napíš niečo o sexe")["safety"], "block")   # the filter
            room = w.ctx.registry.open[s["id"]].lesson
            real = room.provider.complete
            room.provider.complete = lambda *a, **k: providers.Reply("", "echo", "echo-1", 5,
                                                                     error="bez spojenia s API")
            self.assertTrue(ask(p, "a ďalej?")["degraded"])               # a failed call
            room.provider.complete = real
            self.assertNotIn("degraded", ask(p, "a potom?"))              # a call
            self.assertTrue(ask(p, "ešte?")["degraded"])                  # over the limit (3)
            t.post(f"/api/t/sessions/{s['id']}/close")
            g = lesson("G")
            q = w.pupil(g["joinCode"], codes[1])
            q.post("/api/p/lesson/next")
            self.assertNotIn("degraded", ask(q, "čo je premenná?"))

            u = w.staff("ADMIN").get("/api/a/overview").json["assistant"]
            rows = {(r["model"], r["condition"]): r for r in u["usage"]["rows"]}
            a = rows[("echo", "A")]
            self.assertEqual((a["month"], a["calls"], a["blocked"], a["failed"], a["limited"],
                              a["questions"]), (month, 2, 1, 1, 1, 5))
            self.assertIsNone(a["priceUsd"])                              # echo: no price
            self.assertEqual(rows[("echo", "G")]["calls"], 1)
            self.assertEqual(u["usage"]["total"]["calls"], 3)
            self.assertEqual(u["usage"]["thisMonth"]["questions"], 6)
            self.assertEqual(u["calls"], 3)                               # the monthly limit's count
            self.assertEqual(w.staff("VEDUCI").get("/api/a/overview").status, 200)

            # Claude's tokens and the estimate (Haiku 5.5: $0.10 in, $0.125 cache write,
            # $0.01 cache read, $0.50 out per million tokens)
            w.ctx.budget.count("claude-haiku-5-5", "A", {
                "input_tokens": 1_000_000, "output_tokens": 1_000_000,
                "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 1_000_000})
            r = w.ctx.budget.report()
            c = [x for x in r["rows"] if x["model"] == "claude-haiku-5-5"][0]
            self.assertEqual((c["input_tokens"], c["cache_write_tokens"]), (1_000_000, 1_000_000))
            self.assertAlmostEqual(c["priceUsd"], 0.735)
            self.assertAlmostEqual(r["total"]["priceUsd"], 0.735)
        finally:
            w.close()

    def test_the_old_monthly_totals_survive_the_new_counter(self):
        import sqlite3
        from app import store as st
        d = Path(tempfile.mkdtemp())
        try:
            db = d / "app.db"
            c = sqlite3.connect(str(db))
            for script in st.SCHEMA[:4]:
                for stmt in st._split(script):
                    c.execute(stmt)
            c.execute("PRAGMA user_version=4")
            c.execute("INSERT INTO usage(month, calls) VALUES ('2026-11', 120)")
            c.commit()
            c.close()
            s = st.Store(db)
            self.assertEqual(s.version(), len(st.SCHEMA))
            self.assertEqual(s.usage("2026-11"), 120)
            self.assertEqual([(r["model"], r["condition"], r["calls"]) for r in s.usage_rows()],
                             [("?", "?", 120)])
            s.add_usage("2026-11", 1)
            self.assertEqual(s.usage("2026-11"), 121)
            s.close()
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_activities_live_and_school_library(self):
        self.lesson(topic="I1")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        sid = self.s["id"]
        lib = self.t.get(f"/api/t/sessions/{sid}/library").json
        packs = {x["pack"] for x in lib["packs"]}
        self.assertIn("python", packs)
        self.assertNotIn("kruznica", packs)
        self.assertEqual(self.t.post(f"/api/t/sessions/{sid}/activity/start", {"id": "PY-POLL-TYP"}).status, 200)
        pulse = p.get("/api/p/lesson/pulse").json
        self.assertEqual(pulse["activity"]["id"], "PY-POLL-TYP")
        view = p.get("/api/p/lesson/activity").json
        self.assertNotIn("key", view["activity"])                     # no answer before reveal
        r = p.post("/api/p/lesson/activity/respond", {"activityId": "PY-POLL-TYP", "version": view["version"],
                                                       "response": {"choice": 0, "confidence": 60}})
        self.assertEqual(r.status, 200, r.text)
        self.assertEqual(self.t.post(f"/api/t/sessions/{sid}/activity/reveal").status, 200)
        self.assertEqual(self.t.post(f"/api/t/sessions/{sid}/activity/close").status, 200)
        d = {"type": "poll", "title": "Otázka školy", "question": "Ktoré?", "options": ["a", "b"], "key": 1}
        r = self.t.post(f"/api/t/sessions/{sid}/activity/create", {"definition": d, "start": True, "save": True})
        self.assertEqual(r.status, 200, r.text)
        aid = r.json["activity"]["id"]
        self.assertTrue(aid.startswith("SK-"))
        kinds = [x["kind"] for x in lines(self.log)]
        for k in ("activity_started", "activity_response", "activity_revealed", "activity_closed", "activity_defined"):
            self.assertIn(k, kinds)
        self.t.post(f"/api/t/sessions/{sid}/close")
        s2 = self.session("GY-2A", "I1")
        lib2 = self.t.get(f"/api/t/sessions/{s2['id']}/library").json
        school = [x for x in lib2["packs"] if x["pack"] == "skola"]
        self.assertEqual([a["id"] for a in school[0]["activities"]], [aid])

    def test_teacher_shows_the_solution(self):
        self.c = self.codes()
        self.s = self.session(topic="F1")                    # K: the same as G and A
        sid = self.s["id"]
        self.part(sid, "lesson", release=False)              # nothing launched yet
        room = self.room(sid).lesson
        self.log = self.school_dir() / f"events_{sid}.jsonl"
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertIsNone(p.get("/api/p/lesson/pulse").json["solution"])
        show = lambda tid: self.t.post(f"/api/t/sessions/{sid}/solution/show", {"taskId": tid})
        self.assertEqual(show("U1").status, 409)             # not launched yet
        self.assertEqual(show("X9").status, 400)
        self.t.post(f"/api/t/sessions/{sid}/task/release", {"taskId": "U1"})
        self.t.post(f"/api/t/sessions/{sid}/task/release", {"taskId": "U2"})
        self.assertEqual(self.w.staff("VEDUCI").post(f"/api/t/sessions/{sid}/solution/show",
                                                      {"taskId": "U1"}).status, 403)
        self.assertEqual(show("U1").status, 200)
        self.assertTrue(show("U1").json["already"])
        self.assertEqual(p.get("/api/p/lesson/pulse").json["solution"], {"taskId": "U1", "version": 1})
        sol = p.get("/api/p/lesson/solution").json["solution"]
        self.assertEqual((sol["label"], sol["text"]), ("Ú1", room.by_id["U1"].solution))
        p.get("/api/p/lesson/solution")
        dash = self.t.get(f"/api/t/sessions/{sid}").json["lesson"]
        self.assertEqual(dash["solution"]["seen"], 1)
        self.assertEqual([m["solutionShown"] for m in dash["mandatory"]][:2], [True, False])
        self.assertEqual(show("U2").status, 200)              # replaces the first one
        self.assertEqual(p.get("/api/p/lesson/pulse").json["solution"]["version"], 2)
        self.assertEqual(self.t.post(f"/api/t/sessions/{sid}/solution/hide").status, 200)
        self.assertIsNone(p.get("/api/p/lesson/pulse").json["solution"])
        show("U1")
        self.part(sid, "F1-T3", confirm=True)                # the lesson stops: it goes too
        self.assertIsNone(self.t.get(f"/api/t/sessions/{sid}").json["lesson"]["solution"])
        self.assertEqual(show("U1").status, 409)              # not outside the lesson
        recs = lines(self.log)
        views = [x for x in recs if x["kind"] == "solution_view"]
        self.assertEqual([(x["taskId"], x["version"]) for x in views], [("U1", 1)])
        hidden = [(x["taskId"], x["reason"], x["seen"]) for x in recs if x["kind"] == "solution_hidden"]
        self.assertEqual(hidden, [("U1", "replaced", 1), ("U2", "teacher", 0), ("U1", "part", 0)])
        self.assertEqual([x["taskId"] for x in recs if x["kind"] == "solution_shown"], ["U1", "U2", "U1"])
        # the pupil's metrics row: one worked solution reached the screen
        rows = self.t.get(f"/api/t/sessions/{sid}/metrics").json["rows"]
        self.assertEqual([r["solutions_seen"] for r in rows], [1])
        self.assertFalse({"solutions_requested", "solutions_unlocked", "self_explanations"} & set(rows[0]))

    def test_an_activity_answer_is_final(self):
        self.lesson(topic="I1")
        sid = self.s["id"]
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        respond = lambda aid, v, r: p.post("/api/p/lesson/activity/respond",
                                           {"activityId": aid, "version": v, "response": r})
        self.t.post(f"/api/t/sessions/{sid}/activity/start", {"id": "PY-POLL-TYP"})
        v = p.get("/api/p/lesson/activity").json["version"]
        self.assertEqual(respond("PY-POLL-TYP", v, {"choice": 0, "confidence": 60}).status, 200)
        r = respond("PY-POLL-TYP", v, {"choice": 2, "confidence": 90})
        self.assertEqual(r.status, 400)
        self.assertIn("nedá sa zmeniť", r.json["error"])
        self.assertEqual(p.get("/api/p/lesson/activity").json["mine"]["choice"], 0)
        # a prediction: its "why" once afterwards, with the same prediction
        self.t.post(f"/api/t/sessions/{sid}/activity/start", {"id": "PY-PRED-PLUS"})
        v = p.get("/api/p/lesson/activity").json["version"]
        self.assertEqual(respond("PY-PRED-PLUS", v, {"choice": 1, "confidence": 50}).status, 200)
        self.assertEqual(respond("PY-PRED-PLUS", v, {"choice": 0, "confidence": 50, "text": "lebo"}).status, 400)
        r = respond("PY-PRED-PLUS", v, {"choice": 1, "confidence": 50, "text": "lebo sú to texty"})
        self.assertEqual(r.status, 200, r.text)
        self.assertTrue(r.json["mine"]["explanation"])
        self.assertEqual(respond("PY-PRED-PLUS", v, {"choice": 1, "confidence": 50, "text": "iné"}).status, 400)
        resp = [x for x in lines(self.log) if x["kind"] == "activity_response"
                and x["activityId"] == "PY-PRED-PLUS"]
        self.assertEqual([x["revision"] for x in resp], [0, 1])

    def test_reveal_shows_the_class_a_real_result(self):
        self.lesson(topic="I1")
        sid = self.s["id"]
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        q = self.pupil_yes(self.s["joinCode"], self.c[1])
        start = lambda aid: self.t.post(f"/api/t/sessions/{sid}/activity/start", {"id": aid})
        reveal = lambda: self.t.post(f"/api/t/sessions/{sid}/activity/reveal")
        # the hands-on task of the complaint: its answer and the class's results
        start("PY-LAB-IF")
        view = p.get("/api/p/lesson/activity").json
        self.assertNotIn("explain", view["activity"])         # not before the reveal
        p.post("/api/p/lesson/activity/respond", {"activityId": "PY-LAB-IF", "version": view["version"],
               "response": {"result": {"completed": True, "value": 11}, "text": "Batéria vydrží."}})
        self.assertTrue(self.t.get(f"/api/t/sessions/{sid}").json["lesson"]["live"]["revealable"])
        self.assertEqual(reveal().status, 200)
        view = q.get("/api/p/lesson/activity").json
        self.assertTrue(view["revealed"])
        self.assertIn("Batéria vydrží", view["activity"]["explain"])
        res = view["results"]
        self.assertEqual((res["n"], res["viewers"], res["completed"], res["n_text"]), (1, 2, 1, 1))
        self.assertNotIn("texts", res)                       # the class never gets anyone's text
        # an open question with a model answer, and the class's confidence
        start("VS-EXIT")
        v = p.get("/api/p/lesson/activity").json["version"]
        p.post("/api/p/lesson/activity/respond", {"activityId": "VS-EXIT", "version": v,
                                                   "response": {"text": "premenné", "confidence": 85}})
        reveal()
        res = q.get("/api/p/lesson/activity").json["results"]
        self.assertEqual((res["confidence_mean"], res["confidence_bins"]), (85.0, [0, 0, 0, 0, 1]))
        start("PY-REFL-ALGORITMUS")
        reveal()
        self.assertIn("postup krokov", q.get("/api/p/lesson/activity").json["activity"]["explain"])
        # an animation has nothing to publish
        start("PY-ANIM-PROGRAM")
        self.assertFalse(self.t.get(f"/api/t/sessions/{sid}").json["lesson"]["live"]["revealable"])
        self.assertEqual(reveal().status, 400)

    def test_no_lesson_phase(self):
        """The teacher's lesson phase is gone: no endpoint, nothing on the pulse,
        in the overview, the library or any record."""
        self.lesson()
        sid = self.s["id"]
        self.assertEqual(self.t.post(f"/api/t/sessions/{sid}/phase", {"phase": "vyklad"}).status, 404)
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertNotIn("phase", p.get("/api/p/lesson/pulse").json)
        L = self.t.get(f"/api/t/sessions/{sid}").json["lesson"]
        self.assertNotIn("phase", L)
        self.assertNotIn("phases", L)
        lib = self.t.get(f"/api/t/sessions/{sid}/library").json
        self.assertNotIn("phases", lib)
        self.assertFalse([a for pk in lib["packs"] for a in pk["activities"] if "phase" in a])
        self.t.post(f"/api/t/sessions/{sid}/activity/start", {"id": "PY-POLL-TYP"})
        t = p.post("/api/p/lesson/next").json
        p.post("/api/p/lesson/attempt", {"taskId": t["taskId"], "answer": "x", "rating": "unsure"})
        self.assertFalse([x for x in lines(self.log) if "phase" in x or x.get("kind") == "phase"])

    def test_metrics_switch(self):
        self.lesson()
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        p.post("/api/p/lesson/next")
        r = self.t.get(f"/api/t/sessions/{self.s['id']}/metrics")
        self.assertEqual(r.status, 200)
        self.assertEqual(len(r.json["rows"]), 1)
        self.assertEqual(self.t.get(f"/api/t/sessions/{self.s['id']}/metrics.csv").status, 200)
        raw = config_dict()
        w = World(app=dict(raw["app"], metrics_visible_to_teachers=False))
        try:
            t = w.staff("UCITEL")
            t.post("/api/t/classes/GY-2A/codes", {"count": 1})
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A"}).json["session"]
            self.assertEqual(t.get(f"/api/t/sessions/{s['id']}/metrics").status, 403)
            self.assertEqual(w.staff("VEDUCI").get(f"/api/t/sessions/{s['id']}/metrics").status, 200)
        finally:
            w.close()

    def test_lesson_endpoints_need_the_lesson_part(self):
        self.c = self.codes()
        self.s = self.session(topic="I1")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        r = p.post("/api/p/lesson/next")
        self.assertEqual(r.status, 409)
        self.assertIsNone(r.json["part"])
        self.assertEqual(p.get("/api/p/state").json["kind"], "wait")


# =========================================================================
class TestRecovery(Base):
    def test_restart_mid_lesson_and_test(self):
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        p = self.pupil_yes(s["joinCode"], c[0])
        answered = self.sit_test(p, "I1-T1", answer_all=False)
        self.part(s["id"], "lesson")
        p.post("/api/p/lesson/next")
        p.post("/api/p/lesson/attempt", {"taskId": "U1", "answer": "9 20 13", "rating": "sure_correct"})
        self.w.restart()
        self.t.app = self.w.app
        room = self.room(s["id"])
        self.assertEqual(room.part, "lesson")
        p2 = self.w.pupil(s["joinCode"], c[0])
        self.assertEqual(p2.login["consent"]["state"], "yes")         # not asked again
        self.assertTrue(p2.login["resumed"])
        t = p2.post("/api/p/lesson/next").json
        self.assertNotEqual(t["taskId"], "U1")                         # U1 stays completed
        self.part(s["id"], "I1-T1")
        r = p2.post("/api/p/test/start", {"part": "I1-T1"})
        self.assertTrue(r.json["resumed"])
        self.assertEqual(r.json["answered"], answered)

    def test_the_shown_solution_survives_a_restart(self):
        c = self.codes()
        s = self.session(topic="I1")
        sid = s["id"]
        self.part(sid, "lesson", release=False)
        p = self.pupil_yes(s["joinCode"], c[0])
        for tid in ("U1", "U2"):
            self.t.post(f"/api/t/sessions/{sid}/task/release", {"taskId": tid})
        self.t.post(f"/api/t/sessions/{sid}/solution/show", {"taskId": "U1"})
        self.t.post(f"/api/t/sessions/{sid}/solution/show", {"taskId": "U2"})   # replaces U1
        seen = p.get("/api/p/lesson/solution").json["solution"]
        self.assertEqual((seen["taskId"], seen["version"]), ("U2", 2))
        self.w.restart()
        self.t.app = self.w.app
        room = self.room(sid)
        self.assertEqual(room.lesson.pulse("X")["solution"], {"taskId": "U2", "version": 2})
        self.assertEqual(room.lesson.solution_state()["seen"], 1)         # the view is not lost
        p2 = self.w.pupil(s["joinCode"], c[0])
        self.assertEqual(p2.get("/api/p/lesson/solution").json["solution"]["taskId"], "U2")
        views = [e for e in lines(self.school_dir() / f"events_{sid}.jsonl") if e["kind"] == "solution_view"]
        self.assertEqual(len(views), 1)                                  # not written again
        self.t.post(f"/api/t/sessions/{sid}/solution/show", {"taskId": "U1"})
        self.assertEqual(p2.get("/api/p/lesson/solution").json["solution"]["version"], 3)
        self.t.post(f"/api/t/sessions/{sid}/solution/hide", {})
        self.w.restart()
        self.t.app = self.w.app
        self.assertIsNone(self.room(sid).lesson.pulse("X")["solution"])  # hidden stays hidden


# =========================================================================
class TestAdmin(Base):
    def flow(self):
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        p = self.pupil_yes(s["joinCode"], c[0])
        self.sit_test(p, "I1-T1")
        self.part(s["id"], "lesson")
        p.post("/api/p/lesson/next")
        p.post("/api/p/lesson/ask", {"taskId": "U1", "prompt": "prečo stred?"})
        return c, s, p

    def test_close_runs_the_data_check(self):
        c, s, p = self.flow()
        out = self.t.post(f"/api/t/sessions/{s['id']}/close").json
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["report"]["errors"], [])
        self.assertTrue(self.t.get(f"/api/t/sessions/{s['id']}").json["closed"])

    def test_export(self):
        c, s, p = self.flow()
        other = self.w.staff("INY")
        code = other.post("/api/t/classes/TC-1/codes", {"count": 1}).json["codes"][0]
        ts = other.post("/api/t/sessions", {"classId": "TC-1", "topic": "I1", "condition": "A"}).json["session"]
        other.post(f"/api/t/sessions/{ts['id']}/part", {"part": "lesson"})
        release_all(other, ts['id'])
        self.pupil_yes(ts["joinCode"], code).post("/api/p/lesson/next")
        a = self.w.staff("ADMIN")
        r = a.get("/api/a/export.zip")
        self.assertEqual(r.status, 200)
        z = zipfile.ZipFile(io.BytesIO(r.body))
        names = z.namelist()
        gy = self.w.ctx.store.prod_run("GY")["folder"]
        tc = self.w.ctx.store.prod_run("TC")["folder"]
        an = f"{gy}/_ANALYSIS"
        for n in (f"events_{s['id']}.jsonl", f"odpovede_{s['id']}_I1-T1.jsonl",
                  "metriky-hodin.csv", "vysledky/scored.csv", "hodiny.csv", "kontrola.txt"):
            self.assertIn(f"{an}/{n}", names)
        lesson = [n for n in names if n.startswith(f"{gy}/CLASS_2.A/INFORMATICS/LESSON_A_")]
        self.assertIn(f"{c[0]}.json", {n.rsplit("/", 1)[-1] for n in lesson})
        self.assertIn(f"{gy}/CLASS_2.A/PHYSICS/", names)            # the empty folders too
        self.assertTrue(any(n.startswith(f"{tc}/") for n in names))  # every school's run
        blob = b"".join(z.read(n) for n in names if not n.endswith("/"))
        self.assertNotIn(c[0].encode(), z.read(f"{an}/events_{s['id']}.jsonl"))  # journal: pseudonyms
        self.assertNotIn(os.environ["SALT_GY"].encode(), blob)      # the salt never leaves
        self.assertEqual(self.t.get("/api/a/export.zip").status, 403)
        self.assertEqual(self.w.staff("VEDUCI").get("/api/a/export.zip").status, 403)

    def test_withdraw_by_code_open_and_closed(self):
        c, s, p = self.flow()
        self.t.post(f"/api/t/sessions/{s['id']}/close")
        s2 = self.session(topic="I1")
        self.part(s2["id"], "lesson")
        q = self.pupil_yes(s2["joinCode"], c[0])
        q.post("/api/p/lesson/next")
        a = self.w.staff("ADMIN")
        r = a.post("/api/a/withdraw", {"code": c[0]})
        self.assertEqual(r.status, 200, r.text)
        self.assertGreater(r.json["removedRecords"], 0)
        pseud = self.room(s2["id"]).pseudonym(c[0])
        for f in self.school_dir().glob("*.jsonl"):
            mine = [x for x in lines(f) if x.get("pseudonym") == pseud]
            self.assertTrue(all((x.get("kind") or x.get("ev")) in ("consent_withdrawn", "withdraw")
                                for x in mine), (f.name, mine))
        audit = a.get("/api/a/audit").json["audit"]
        self.assertTrue(any(x["action"] == "pupil_data_deleted" for x in audit))
        self.assertNotIn(c[0], json.dumps(audit))
        self.assertTrue(datacheck.check_directory(self.school_dir()).ok)
        self.assertEqual(list(self.w.ctx.runs.root.rglob(f"{c[0]}.json")), [])   # RUNS too
        self.assertGreaterEqual(r.json["pupilFiles"], 2)

    def test_overview_and_roles(self):
        a = self.w.staff("ADMIN")
        o = a.get("/api/a/overview").json
        self.assertEqual(o["assistant"]["provider"], "echo")
        self.assertNotIn("password_hash", json.dumps(o))
        self.assertNotIn("salt", json.dumps(o["schools"]))
        self.assertEqual(self.w.staff("VEDUCI").get("/api/a/overview").status, 200)
        self.assertEqual(self.t.get("/api/a/overview").status, 403)
        self.assertEqual(a.get("/api/a/print/I1-T1").status, 200)
        self.assertNotIn("ČASŤ PRE HODNOTITEĽA", a.get("/api/a/print/I1-T1").text)
        self.assertEqual(self.t.get("/api/a/print/I1-T1").status, 403)

    def test_audit_records_actions(self):
        self.flow()
        acts = {x["action"] for x in self.w.staff("ADMIN").get("/api/a/audit").json["audit"]}
        for k in ("login", "codes_issued", "session_created", "part"):
            self.assertIn(k, acts)


# =========================================================================
class TestWeb(Base):
    def test_security_headers(self):
        for r in (self.t.get("/api/t/me"), Client(self.w.app).get("/")):
            self.assertEqual(r.status, 200)
            self.assertIn("default-src 'self'", r.headers["content-security-policy"])
            self.assertEqual(r.headers["x-frame-options"], "DENY")
            self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_body_limit_type_and_routes(self):
        r = self.t.call("POST", "/api/t/classes/GY-2A/codes", raw=b"{" + b" " * 70000 + b"}")
        self.assertEqual(r.status, 413)
        r = self.t.call("POST", "/api/t/classes/GY-2A/codes", raw=b"count=1",
                        ctype="application/x-www-form-urlencoded")
        self.assertEqual(r.status, 415)
        self.assertEqual(self.t.get("/api/nothing").status, 404)
        self.assertEqual(self.t.get("/api/t/login").status, 405)
        self.assertEqual(self.t.post("/api/t/sessions", raw=b"[1]").status, 400)

    def test_static_pages_and_traversal(self):
        c = Client(self.w.app)
        for path in ("/", "/hodina", "/test", "/cakaj", "/ucitel", "/style.css", "/app.js"):
            self.assertEqual(c.get(path).status, 200, path)
        for path in ("/../app/config.py", "/%2e%2e/app/config.py", "/.hidden"):
            self.assertEqual(c.get(path).status, 404, path)

    def test_health(self):
        r = Client(self.w.app).get("/healthz")
        self.assertEqual(r.status, 200)
        self.assertTrue(r.json["ok"])


class TestConcurrency(Base):
    def test_a_class_at_once(self):
        c = self.codes(n=30)
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        errors = []

        def one(code, i):
            try:
                p = self.pupil_yes(s["joinCode"], code, device=f"d{i}", ip="10.0.0.9")
                self.sit_test(p, "I1-T1")
            except Exception as e:                      # noqa: BLE001
                errors.append(repr(e))

        ths = [threading.Thread(target=one, args=(code, i)) for i, code in enumerate(c)]
        for th in ths:
            th.start()
        for th in ths:
            th.join()
        self.assertEqual(errors, [])
        tlog = self.school_dir() / f"odpovede_{s['id']}_I1-T1.jsonl"
        recs = lines(tlog)
        self.assertEqual(sum(1 for r in recs if r["ev"] == "finish"), 30)
        rep = datacheck.Report()
        datacheck.check_test(tlog, rep)
        self.assertTrue(rep.ok, rep.errors)


class TestBackup(Base):
    def test_backup_and_restore_round_trip(self):
        from app.main import backup_once, restore_archive
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        p = self.pupil_yes(s["joinCode"], c[0])
        self.sit_test(p, "I1-T1", answer_all=False)
        dest = self.w.tmp / "zalohy"
        arch = backup_once(self.w.ctx.data_dir, dest, keep_days=14)
        target = self.w.tmp / "obnovene"
        names = restore_archive(arch, target)
        self.assertIn("app.db", names)
        tlog = f"schools/GY/odpovede_{s['id']}_I1-T1.jsonl"
        self.assertEqual((target / tlog).read_bytes(), (self.w.ctx.data_dir / tlog).read_bytes())
        from app.store import Store
        st = Store(target / "app.db")
        try:
            self.assertIsNotNone(st.session(s["id"]))
            self.assertEqual(len(st.codes_of("GY-2A")), 6)
        finally:
            st.close()
        with self.assertRaises(SystemExit):                 # never over live data silently
            restore_archive(arch, target)
        restore_archive(arch, target, force=True)
        self.assertTrue(any(x.name.startswith("pred-obnovou-") for x in target.iterdir()))

    def test_old_backups_are_pruned(self):
        from app.main import backup_once
        dest = self.w.tmp / "zalohy"
        dest.mkdir()
        old = dest / "zaloha-20200101-000000.tar.gz"
        old.write_bytes(b"x")
        os.utime(old, (time.time() - 30 * 86400, time.time() - 30 * 86400))
        backup_once(self.w.ctx.data_dir, dest, keep_days=14)
        self.assertFalse(old.exists())
        self.assertEqual(len(list(dest.glob("zaloha-*.tar.gz"))), 1)


class TestOperations(Base):
    def test_server_start_record_like_the_kit(self):
        self.codes()
        s = self.session(topic="I1")
        log = self.school_dir() / f"events_{s['id']}.jsonl"
        starts = [r for r in lines(log) if r["kind"] == "server_start"]
        self.assertEqual(len(starts), 1)
        self.assertEqual(starts[0]["pseudonym"], "class")
        self.assertEqual(starts[0]["replayedEvents"], 0)
        self.assertEqual(starts[0]["consentVersion"], self.room(s["id"]).consent_version)
        self.w.restart()
        starts = [r for r in lines(log) if r["kind"] == "server_start"]
        self.assertEqual(len(starts), 2)
        self.assertGreater(starts[1]["replayedEvents"], 0)
        rep = datacheck.Report()
        datacheck.check_lesson(log, rep)
        self.assertEqual(rep.warnings, [])

    def test_janitor_closes_forgotten_sessions_only(self):
        self.codes()
        self.codes("GY-2B")
        old = self.session("GY-2A", "I1")
        fresh = self.session("GY-2B", "I1", condition="A")
        self.room(old["id"]).created_at -= 11 * 3600
        closed = self.w.ctx.registry.janitor()
        self.assertEqual(closed, [old["id"]])
        self.assertIn(fresh["id"], self.w.ctx.registry.open)
        self.assertIsNotNone(self.w.ctx.store.session(old["id"])["closed_at"])
        audit = self.w.ctx.store.audit_list(20)
        self.assertTrue(any(a["action"] == "session_auto_closed" and a["actor"] == "system"
                            for a in audit))
        self.assertIsNotNone(self.w.ctx.store.check_of(old["id"]))

    def test_janitor_respects_activity_and_switch(self):
        c = self.codes()
        s = self.session("GY-2A", "I1")
        p = self.w.pupil(s["joinCode"], c[0])
        self.room(s["id"]).created_at -= 11 * 3600
        p.get("/api/p/state")                               # a pupil is still here
        self.assertEqual(self.w.ctx.registry.janitor(), [])
        self.w.ctx.cfg.auto_close_hours = 0
        self.assertEqual(self.w.ctx.registry.janitor(now=time.time() + 10 ** 6), [])

    def test_two_creates_at_once_open_one_session(self):
        self.codes()
        results = []

        def make():
            results.append(self.t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1",
                                                             "condition": "A"}).status)

        ths = [threading.Thread(target=make) for _ in range(8)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        self.assertEqual(sorted(results), [200] + [409] * 7)
        self.assertEqual(len([x for x in self.w.ctx.registry.open.values() if x.class_id == "GY-2A"]), 1)

    def test_static_etag(self):
        c = Client(self.w.app)
        r = c.get("/app.js")
        etag = r.headers["etag"]
        self.assertTrue(etag.startswith('"'))
        r2 = c.get("/app.js", headers={"If-None-Match": etag})
        self.assertEqual(r2.status, 304)
        self.assertEqual(r2.body, b"")
        self.assertEqual(c.get("/app.js", headers={"If-None-Match": '"other"'}).status, 200)

    def test_export_times_are_utc(self):
        self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        a = self.w.staff("ADMIN")
        z = zipfile.ZipFile(io.BytesIO(a.get("/api/a/export.zip").body))
        gy = self.w.ctx.store.prod_run("GY")["folder"]
        rows = z.read(f"{gy}/_ANALYSIS/hodiny.csv").decode("utf-8")
        self.assertRegex(rows, r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
        self.assertIn("I1-T1@", rows)


class TestCommands(unittest.TestCase):
    """The commands the Makefile runs inside the container: `make check`
    (check-config) and `make runs` (rebuild-runs), on a configuration file."""

    def test_check_config_and_rebuild_runs(self):
        import contextlib
        import shutil
        import tempfile
        from app.main import main as app_main
        support.test_env()
        tmp = Path(tempfile.mkdtemp(prefix="cmd-"))
        try:
            cfg = tmp / "config.toml"
            cfg.write_text(f"""[app]
public_url = "http://localhost"
data_dir = "{(tmp / 'data').as_posix()}"
runs_dir = "{(tmp / 'RUNS').as_posix()}"

[assistant]
provider = "stub"

[[schools]]
id = "GY"
name = "Gymnázium"

[[classes]]
id = "GY-2A"
school = "GY"
label = "2.A"

[[users]]
code = "ADMIN"
name = "Výskumník"
role = "admin"
password_hash = "{support._hash('ADMIN')}"
""", encoding="utf-8")
            for argv, said in ((["check-config", "--config", str(cfg)], "konfigurácia v poriadku"),
                               (["rebuild-runs", "--config", str(cfg)], "RUNS:")):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = app_main(argv)
                self.assertEqual(rc, 0, buf.getvalue())
                self.assertIn(said, buf.getvalue())
                if argv[0] == "check-config":
                    self.assertIn("témy školy GY: všetky", buf.getvalue())
            text = cfg.read_text(encoding="utf-8")
            cfg.write_text(text.replace('name = "Gymnázium"\n', 'name = "Gymnázium"\ntopics = ["I1", "X7"]\n'),
                           encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = app_main(["check-config", "--config", str(cfg)])
            self.assertEqual(rc, 2, buf.getvalue())
            self.assertIn("X7", buf.getvalue())
        finally:
            support.test_env()
            shutil.rmtree(tmp, ignore_errors=True)


class TestSchoolTopics(unittest.TestCase):
    """Each school runs only the lessons made from its own materials:
    [[schools]] topics in config.toml; a school without the key runs every topic."""

    def setUp(self):
        support.test_env()

    def world(self, gy=None, tc=None) -> World:
        schools = [{"id": "GY", "name": "Gymnázium"}, {"id": "TC", "name": "SOŠ technická"}]
        if gy is not None:
            schools[0]["topics"] = gy
        if tc is not None:
            schools[1]["topics"] = tc
        return World(schools=schools)

    def test_parse(self):
        def schools(topics):
            return [{"id": "GY", "name": "G", "topics": topics}, {"id": "TC", "name": "T"}]
        cfg = from_dict(config_dict(schools=schools(["i1", " X7 "])), None)
        self.assertEqual(cfg.schools["GY"].topics, ["I1", "X7"])
        self.assertIsNone(cfg.schools["TC"].topics)
        self.assertTrue(cfg.schools["TC"].runs_topic("F1"))
        self.assertTrue(cfg.schools["GY"].runs_topic("X7"))
        self.assertFalse(cfg.schools["GY"].runs_topic("F1"))
        self.assertFalse(from_dict(config_dict(schools=schools([])), None).schools["GY"].runs_topic("I1"))
        for bad, frag in ((["I1", "i1"], "dvakrát"), ("I1", "zoznam textov"), ([1], "zoznam textov")):
            with self.assertRaises(ConfigError) as cm:
                from_dict(config_dict(schools=schools(bad)), None)
            self.assertIn(frag, str(cm.exception))

    def test_unknown_topic_stops_the_start(self):
        with self.assertRaises(ConfigError) as cm:
            self.world(gy=["I1", "M9"])
        self.assertIn("M9", str(cm.exception))
        self.assertIn("škola GY", str(cm.exception))

    def test_teacher_sees_and_runs_only_the_schools_topics(self):
        w = self.world(gy=["I1"])
        try:
            t = w.staff("UCITEL")
            self.assertEqual([x["id"] for x in t.get("/api/t/me").json["topics"]], ["I1"])
            cls = {c["id"]: c for c in t.get("/api/t/classes").json["classes"]}
            self.assertEqual(cls["GY-2A"]["topics"], ["I1"])
            self.assertEqual(w.staff("FYZIKAR").get("/api/t/me").json["topics"], [])
            t.post("/api/t/classes/GY-2A/codes", {"count": 2})
            r = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "F1", "condition": "K"})
            self.assertEqual(r.status, 403)
            self.assertIn("školu", r.json["error"])
            self.assertEqual(t.get("/api/t/topics/F1/lesson").status, 403)
            self.assertEqual(t.get("/api/t/topics/F1/lecture").status, 403)
            self.assertEqual(t.get("/api/t/topics/I1/lesson").status, 200)
            self.assertIn("Pythone", t.get("/api/t/topics/I1/lecture").text)
            # the admin sees every topic, but a lesson is held to the class's school
            a = w.staff("ADMIN")
            self.assertEqual([x["id"] for x in a.get("/api/t/me").json["topics"]], ["I1", "F1", "M1"])
            self.assertEqual(a.post("/api/t/sessions", {"classId": "GY-2A", "topic": "F1",
                                                        "condition": "K"}).status, 403)
            self.assertEqual(a.get("/api/t/topics/F1/lesson").status, 200)
            acls = {c["id"]: c for c in a.get("/api/t/classes").json["classes"]}
            self.assertEqual(acls["GY-2A"]["topics"], ["I1"])
            self.assertEqual(acls["TC-1"]["topics"], ["I1", "F1", "M1"])   # no key: every topic
            a.post("/api/t/classes/TC-1/codes", {"count": 1})
            self.assertEqual(a.post("/api/t/sessions", {"classId": "TC-1", "topic": "F1",
                                                        "condition": "K"}).status, 200)
            r = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A"})
            self.assertEqual(r.status, 200, r.text)
            over = {x["id"]: x for x in a.get("/api/a/overview").json["schools"]}
            self.assertEqual(over["GY"]["topics"], ["I1"])
            self.assertIsNone(over["TC"]["topics"])
        finally:
            w.close()

    def test_school_without_topics(self):
        w = self.world(gy=[])
        try:
            t = w.staff("UCITEL")
            self.assertEqual(t.get("/api/t/me").json["topics"], [])
            cls = {c["id"]: c for c in t.get("/api/t/classes").json["classes"]}
            self.assertEqual(cls["GY-2A"]["topics"], [])
            t.post("/api/t/classes/GY-2A/codes", {"count": 1})
            for tid, cond in (("I1", "A"), ("F1", "K"), ("F1", "G")):
                r = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": tid, "condition": cond})
                self.assertEqual(r.status, 403, tid)
        finally:
            w.close()

    def test_delayed_test_due_only_for_the_schools_topics(self):
        def due(client):
            return [d["topicId"] for c in client.get("/api/t/classes").json["classes"]
                    if c["id"] == "GY-2A" for d in c["t4Due"]]
        w = self.world(gy=["I1", "F1"])
        try:
            t = w.staff("UCITEL")
            t.post("/api/t/classes/GY-2A/codes", {"count": 1})
            s = t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1",
                                           "condition": "A"}).json["session"]
            self.assertEqual(t.post(f"/api/t/sessions/{s['id']}/part", {"part": "I1-T3"}).status, 200)
            t.post(f"/api/t/sessions/{s['id']}/close")
            self.assertEqual(due(t), ["I1"])
            w.raw["schools"][0]["topics"] = ["F1"]          # the school no longer runs I1
            w.restart()
            self.assertEqual(due(w.staff("UCITEL")), [])
        finally:
            w.close()


class TestSaltGuard(Base):
    def test_changed_salt_stops_the_start(self):
        os.environ["SALT_GY"] = "a-completely-different-salt-123"
        try:
            with self.assertRaises(ConfigError) as cm:
                self.w.restart()
            self.assertIn("soľ školy GY sa zmenila", str(cm.exception))
        finally:
            os.environ["SALT_GY"] = support.SALTS["SALT_GY"]
        self.w.restart()                                  # the original salt starts again

    def test_live_check_offline(self):
        from app.main import main as app_main
        cfg = self.w.tmp / "c.toml"
        cfg.write_text('[app]\n[[schools]]\nid="TC"\nname="x"\n'
                       '[[users]]\ncode="A"\nname="a"\nrole="admin"\npassword_hash="'
                       + support._hash("ADMIN") + '"\n', encoding="utf-8")
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = app_main(["live-check", "--config", str(cfg), "--provider", "stub"])
        self.assertEqual(rc, 0, buf.getvalue()[-500:])


class TestRuns(Base):
    """RUNS/: a production run per school, test runs switched on by the
    researcher, the folder of every part, one JSON file per pupil and part."""

    STAMP = r"_\d\d-\d\d-\d{4}_\d\d-\d\d-\d\d(_\d+)?$"

    def root(self) -> Path:
        return self.w.ctx.runs.root

    def flush(self):
        return self.w.ctx.runs.flush()

    def runs_named(self, prefix):
        return sorted(d.name for d in self.root().iterdir() if d.name.startswith(prefix))

    def folder(self, sid, part) -> Path:
        rel = self.w.ctx.store.part_folder(sid, part)
        self.assertIsNotNone(rel, (sid, part))
        return Path(rel)

    def doc(self, sid, part, code):
        return json.loads((self.root() / self.folder(sid, part) / f"{code}.json")
                          .read_text(encoding="utf-8"))

    def admin(self):
        return self.w.staff("ADMIN")

    def test_names(self):
        from app.runs import safe, stamp
        self.assertEqual(safe("Gymnázium (príklad)"), "Gymnazium_priklad")
        self.assertEqual(safe("SOŠ technická, Košice"), "SOS_technicka_Kosice")
        self.assertEqual(safe("III.A"), "III.A")
        t = time.mktime((2026, 12, 4, 13, 45, 23, 0, 0, -1))
        self.assertEqual(stamp(t), "04-12-2026_13-45-23")

    def test_production_run_is_made_with_the_first_lesson(self):
        self.codes()
        self.codes("GY-2B")
        self.assertEqual(self.runs_named("prod_run_"), [])
        s = self.session(topic="I1")
        prod = self.runs_named("prod_run_")
        self.assertEqual(len(prod), 1)
        self.assertRegex(prod[0], r"^prod_run_Gymnazium" + self.STAMP)
        self.assertEqual(s["run"], dict(id=s["run"]["id"], kind="prod", folder=prod[0]))
        cls = self.root() / prod[0] / "CLASS_2.A"
        self.assertEqual(sorted(x.name for x in cls.iterdir()),
                         ["INFORMATICS", "MATHEMATICS", "PHYSICS"])
        self.session("GY-2B", topic="F1")
        self.assertEqual(self.runs_named("prod_run_"), prod)            # one per school
        self.assertTrue((self.root() / prod[0] / "CLASS_2.B" / "PHYSICS").is_dir())

    def test_part_folders(self):
        self.codes()
        s = self.session(topic="I1")                                    # A
        for part in ("I1-T1", "lesson", "I1-T3"):
            self.part(s["id"], part)
        self.part(s["id"], "I1-T4", confirm=True)
        self.part(s["id"], "D0")
        f = {p: self.folder(s["id"], p) for p in ("I1-T1", "lesson", "I1-T3", "I1-T4", "D0")}
        self.assertRegex(f["I1-T1"].name, "^INTRODUCTION_ASSIGNMENT" + self.STAMP)
        self.assertRegex(f["lesson"].name, "^LESSON_A" + self.STAMP)
        self.assertRegex(f["I1-T3"].name, "^END_LESSON_ASSIGNMENT" + self.STAMP)
        self.assertRegex(f["I1-T4"].name, "^FINAL_ASSIGNMENT" + self.STAMP)
        self.assertRegex(f["D0"].name, "^QUESTIONNAIRE" + self.STAMP)
        for x in f.values():
            self.assertEqual(x.parts[1:3], ("CLASS_2.A", "INFORMATICS"))
            self.assertTrue((self.root() / x).is_dir())
        self.part(s["id"], "lesson")                    # back after a pause: the same folder
        self.assertEqual(self.folder(s["id"], "lesson"), f["lesson"])
        self.t.post(f"/api/t/sessions/{s['id']}/close")
        for topic, cond, name, subject in (("F1", "K", "LESSON_None", "PHYSICS"),
                                           ("F1", "G", "LESSON_G", "PHYSICS")):
            x = self.session(topic=topic, condition=cond)
            self.part(x["id"], "lesson")
            self.assertRegex(self.folder(x["id"], "lesson").name, f"^{name}" + self.STAMP)
            self.assertEqual(self.folder(x["id"], "lesson").parent.name, subject)
            self.t.post(f"/api/t/sessions/{x['id']}/close")

    def test_lesson_file_of_a_pupil(self):
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "lesson")
        p = self.pupil_yes(s["joinCode"], c[0])
        self.w.pupil(s["joinCode"], c[1])                       # no consent: never a file
        t = p.post("/api/p/lesson/next").json
        p.post("/api/p/lesson/ask", {"taskId": t["taskId"], "prompt": "Prečo sa porovnáva stred?"})
        p.post("/api/p/lesson/attempt", {"taskId": t["taskId"], "answer": "x", "rating": "sure_wrong"})
        p.post("/api/p/lesson/telemetry", {"clicks": 5, "keys": 30, "activeMs": 20000})
        self.assertGreaterEqual(self.flush(), 1)
        d = self.root() / self.folder(s["id"], "lesson")
        pseud = self.room(s["id"]).pseudonym(c[0])
        self.assertEqual({x.name for x in d.iterdir()},
                         {"_PART.json", "_PROMPTS.json", "_PROMPTS.txt", f"{c[0]}.json"})
        doc = self.doc(s["id"], "lesson", c[0])
        self.assertEqual((doc["code"], doc["pseudonym"]), (c[0], pseud))
        self.assertEqual((doc["condition"], doc["assistant"]), ("A", "adaptive"))
        self.assertEqual(doc["part"]["type"], "LESSON")
        self.assertEqual(doc["run"]["kind"], "prod")
        self.assertEqual((doc["class"]["label"], doc["subject"]), ("2.A", "informatika"))
        for k in ("n_prompts", "peqi", "offload_rate", "n_attempts", "clicks", "active_ratio",
                  "engagement_index", "abhr", "copied_answer_rate"):
            self.assertIn(k, doc["measures"])
        self.assertEqual(doc["measures"]["n_prompts"], 1)
        self.assertEqual(doc["measures"]["n_attempts"], 1)
        self.assertIn("prompt", [r["kind"] for r in doc["records"]])
        self.assertTrue(all(r["pseudonym"] == pseud for r in doc["records"]))
        part = json.loads((d / "_PART.json").read_text(encoding="utf-8"))
        self.assertEqual((part["pupils"], part["pupilFiles"]), (1, [f"{c[0]}.json"]))
        self.assertIn("server_start", [r["kind"] for r in part["classRecords"]])

    def test_test_file_of_a_pupil(self):
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        p = self.pupil_yes(s["joinCode"], c[0])
        n = self.sit_test(p, "I1-T1")
        self.flush()
        doc = self.doc(s["id"], "I1-T1", c[0])
        self.assertEqual((doc["part"]["type"], doc["part"]["test"]), ("INTRODUCTION_ASSIGNMENT", "T1"))
        self.assertTrue(doc["sitting"]["finished"])
        self.assertEqual(doc["sitting"]["answered"], n)
        for k in ("closed_items", "closed_correct", "closed_share", "open_pending", "calib_bias",
                  "calib_brier", "rte_nt10", "integrity_families", "seconds_total", "paste_events"):
            self.assertIn(k, doc["measures"])
        self.assertNotIn("measuresError", doc)
        self.assertEqual(len(doc["items"]) + len(doc["questionnaire"]), n)
        self.assertTrue(doc["items"] and doc["questionnaire"])     # D1 is inside T1
        self.assertNotIn("comparedWithEntryTest", doc)
        part = json.loads((self.root() / self.folder(s["id"], "I1-T1") / "_PART.json")
                          .read_text(encoding="utf-8"))
        self.assertTrue(part["itemStats"])

    def test_end_test_is_compared_with_the_entry_test(self):
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        p = self.pupil_yes(s["joinCode"], c[0])
        self.sit_test(p, "I1-T1")
        self.part(s["id"], "I1-T3")
        self.sit_test(p, "I1-T3")
        self.flush()
        cmp_ = self.doc(s["id"], "I1-T3", c[0])["comparedWithEntryTest"]
        self.assertIn("INTRODUCTION_ASSIGNMENT_", cmp_["entryFolder"])
        for k in ("entryShare", "thisShare", "difference"):
            self.assertIn(k, cmp_)

    def test_test_run_switch(self):
        c = self.codes()
        a = self.admin()
        before = self.session(topic="I1")                       # started before the switch
        r = a.post("/api/a/test-run", {"school": "GY", "on": True})
        self.assertEqual(r.status, 200, r.text)
        folder = r.json["run"]["folder"]
        self.assertRegex(folder, r"^test_run_Gymnazium" + self.STAMP)
        self.assertTrue((self.root() / folder).is_dir())        # made when switched on
        self.assertEqual(a.post("/api/a/test-run", {"school": "GY", "on": True}).status, 409)
        self.part(before["id"], "lesson")                       # it stays where it started
        self.assertEqual(self.folder(before["id"], "lesson").parts[0], before["run"]["folder"])
        self.t.post(f"/api/t/sessions/{before['id']}/close")
        gy = [x for x in self.t.get("/api/t/classes").json["classes"] if x["school"] == "GY"]
        self.assertTrue(all(x["testRun"] for x in gy))
        s = self.session(topic="I1")
        self.assertEqual(s["run"]["kind"], "test")
        self.part(s["id"], "I1-T1")
        p = self.pupil_yes(s["joinCode"], c[0])
        self.sit_test(p, "I1-T1")
        self.t.post(f"/api/t/sessions/{s['id']}/close")         # writes the files at once
        doc = self.doc(s["id"], "I1-T1", c[0])
        self.assertEqual((doc["run"]["kind"], doc["run"]["folder"]), ("test", folder))
        r = a.post("/api/a/test-run", {"school": "GY", "on": False})
        self.assertEqual(r.status, 200, r.text)
        self.assertIsNotNone(r.json["run"]["endedAt"])
        self.assertEqual(a.post("/api/a/test-run", {"school": "GY", "on": False}).status, 409)
        s2 = self.session(topic="I1")
        self.assertEqual(s2["run"]["kind"], "prod")
        self.part(s2["id"], "I1-T1")
        # the sitting of the test run does not block the real one
        p2 = self.pupil_yes(s2["joinCode"], c[0])
        self.assertEqual(p2.post("/api/p/test/start", {"part": "I1-T1"}).status, 200)
        actions = {x["action"] for x in a.get("/api/a/audit").json["audit"]}
        self.assertTrue({"test_run_on", "test_run_off"} <= actions)

    def test_test_run_of_one_class(self):
        self.codes()
        self.codes("GY-2B")
        r = self.admin().post("/api/a/test-run", {"school": "GY", "classId": "GY-2B", "on": True})
        self.assertEqual(r.status, 200, r.text)
        self.assertTrue((self.root() / r.json["run"]["folder"] / "CLASS_2.B" / "PHYSICS").is_dir())
        self.assertEqual(self.session("GY-2A", topic="I1")["run"]["kind"], "prod")
        self.assertEqual(self.session("GY-2B", topic="I1")["run"]["kind"], "test")

    def test_test_run_permissions_and_checks(self):
        a, v = self.admin(), self.w.staff("VEDUCI")
        self.assertEqual(self.t.post("/api/a/test-run", {"school": "GY"}).status, 403)
        self.assertEqual(v.post("/api/a/test-run", {"school": "GY"}).status, 403)
        self.assertEqual(self.t.get("/api/a/runs").status, 403)
        self.assertEqual(a.post("/api/a/test-run", {"school": "XX"}).status, 400)
        self.assertEqual(a.post("/api/a/test-run", {"school": "GY", "classId": "TC-1"}).status, 400)
        self.assertEqual(a.post("/api/a/test-run", {"school": "GY"}).status, 200)
        self.assertEqual(a.post("/api/a/test-run", {"school": "TC"}).status, 200)   # independent
        d = v.get("/api/a/runs").json
        self.assertEqual(sorted((x["school"], x["kind"], x["on"]) for x in d["runs"]),
                         [("GY", "test", True), ("TC", "test", True)])
        self.assertEqual({x["id"] for x in d["schools"]}, {"GY", "TC"})
        self.assertEqual([k["id"] for k in d["schools"][0]["classes"]], ["GY-2A", "GY-2B"])

    def test_periods_and_delayed_tests_count_per_run(self):
        self.codes()
        a = self.admin()
        s = self.session(topic="I1")
        self.assertEqual(s["period"], 1)
        self.part(s["id"], "I1-T3")
        self.t.post(f"/api/t/sessions/{s['id']}/close")
        a.post("/api/a/test-run", {"school": "GY"})
        cls = [x for x in self.t.get("/api/t/classes").json["classes"] if x["id"] == "GY-2A"][0]
        self.assertEqual(cls["t4Due"], [])          # the production T3 is not the test run's
        s2 = self.session(topic="F1")
        self.assertEqual(s2["period"], 1)           # the test run counts on its own
        r = self.t.post(f"/api/t/sessions/{s2['id']}/part", {"part": "I1-T4"})
        self.t.post(f"/api/t/sessions/{s2['id']}/close")
        a.post("/api/a/test-run", {"school": "GY", "on": False})
        cls = [x for x in self.t.get("/api/t/classes").json["classes"] if x["id"] == "GY-2A"][0]
        self.assertEqual([d["topicId"] for d in cls["t4Due"]], ["I1"])
        s3 = self.session(topic="F1")
        self.assertEqual(s3["period"], 2)
        self.assertIn(r.status, (200, 400))
        self.t.post(f"/api/t/sessions/{s3['id']}/close")
        # the final test weeks later: a new class session of the same topic, the same period
        self.assertEqual(self.session(topic="I1")["period"], 1)

    def test_withdrawal_removes_the_pupil_files(self):
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "I1-T1")
        p, q = self.pupil_yes(s["joinCode"], c[0]), self.pupil_yes(s["joinCode"], c[1])
        self.sit_test(p, "I1-T1")
        self.sit_test(q, "I1-T1")
        self.flush()
        d = self.root() / self.folder(s["id"], "I1-T1")
        self.assertTrue((d / f"{c[0]}.json").exists() and (d / f"{c[1]}.json").exists())
        self.assertTrue(p.post("/api/p/consent", {"choice": "no"}).json["purged"])
        self.flush()
        self.assertFalse((d / f"{c[0]}.json").exists())
        self.assertTrue((d / f"{c[1]}.json").exists())
        self.assertEqual(json.loads((d / "_PART.json").read_text(encoding="utf-8"))["pupils"], 1)
        self.t.post(f"/api/t/sessions/{s['id']}/close")
        out = self.admin().post("/api/a/withdraw", {"code": c[1]}).json
        self.assertEqual(out["pupilFiles"], 1)
        self.assertFalse((d / f"{c[1]}.json").exists())

    def test_restart_and_rebuild(self):
        import shutil
        c = self.codes()
        s = self.session(topic="I1")
        self.part(s["id"], "lesson")
        p = self.pupil_yes(s["joinCode"], c[0])
        p.post("/api/p/lesson/next")
        before = self.folder(s["id"], "lesson")
        self.w.restart()                                # what was not written yet is, at start
        self.assertEqual(self.folder(s["id"], "lesson"), before)
        self.assertTrue((self.root() / before / f"{c[0]}.json").exists())
        self.t = self.w.staff("UCITEL")
        self.t.post(f"/api/t/sessions/{s['id']}/close")
        shutil.rmtree(self.root())                      # RUNS deleted or moved away
        out = self.w.ctx.runs.rebuild()
        self.assertGreaterEqual(out["files"], 1)
        self.assertTrue((self.root() / before / f"{c[0]}.json").exists())
        self.assertTrue((self.root() / before.parts[0] / "CLASS_2.A" / "PHYSICS").is_dir())

    def test_export_and_check_per_run(self):
        c = self.codes()
        a = self.admin()
        s = self.session(topic="I1")
        self.part(s["id"], "lesson")
        self.pupil_yes(s["joinCode"], c[0]).post("/api/p/lesson/next")
        self.t.post(f"/api/t/sessions/{s['id']}/close")
        tr = a.post("/api/a/test-run", {"school": "GY"}).json["run"]
        s2 = self.session(topic="I1")
        self.part(s2["id"], "I1-T1")
        self.sit_test(self.pupil_yes(s2["joinCode"], c[1]), "I1-T1")     # still open
        prod = self.w.ctx.store.prod_run("GY")["folder"]
        names = zipfile.ZipFile(io.BytesIO(a.get("/api/a/export.zip").body)).namelist()
        self.assertTrue(any(n.startswith(f"{prod}/CLASS_2.A/INFORMATICS/LESSON_A_")
                            and n.endswith(".json") for n in names))
        self.assertIn(f"{prod}/_ANALYSIS/events_{s['id']}.jsonl", names)
        self.assertFalse(any(n.startswith(tr["folder"]) for n in names))   # production only
        names = zipfile.ZipFile(io.BytesIO(a.get(f"/api/a/export.zip?run={tr['id']}").body)).namelist()
        self.assertTrue(any("/INTRODUCTION_ASSIGNMENT_" in n and n.endswith(".json")
                            and not n.endswith("_PART.json") for n in names))
        self.assertIn(f"{tr['folder']}/_ANALYSIS/vysledky/scored.csv", names)
        self.assertFalse(any(n.startswith(prod) for n in names))
        names = zipfile.ZipFile(io.BytesIO(a.get("/api/a/export.zip?run=all").body)).namelist()
        self.assertTrue(any(n.startswith(prod) for n in names)
                        and any(n.startswith(tr["folder"]) for n in names))
        self.assertEqual(a.get("/api/a/export.zip?run=999").status, 404)
        chk = a.get("/api/a/check").json["runs"]
        self.assertEqual({x["folder"] for x in chk}, {prod, tr["folder"]})
        self.assertTrue(all(x["ok"] for x in chk), chk)


class TestJournal(unittest.TestCase):
    """Group commit (events.JournalWriter): every line written once, whole,
    and before its writer returns; a purge never loses a concurrent line."""

    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp(prefix="journal-"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_many_writers(self):
        from events import writer_for
        path = self.dir / "x.jsonl"
        w = writer_for(path)
        seen_before_return = []

        def run(k):
            for i in range(50):
                w.append([json.dumps({"k": k, "i": i})])
                # durable before return: the line is in the file now
                if i == 49:
                    seen_before_return.append(f'"k": {k}, "i": 49' in path.read_text())

        ths = [threading.Thread(target=run, args=(k,)) for k in range(40)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        recs = lines(path)
        self.assertEqual(len(recs), 2000)
        self.assertEqual(len({(r["k"], r["i"]) for r in recs}), 2000)
        self.assertTrue(all(seen_before_return))
        for k in range(40):                         # each writer's lines stay in order
            mine = [r["i"] for r in recs if r["k"] == k]
            self.assertEqual(mine, sorted(mine))

    def test_purge_while_writing(self):
        from events import EventLog
        log = EventLog(self.dir / "e.jsonl", session="S", condition="A")
        stop = threading.Event()

        def noise(k):
            i = 0
            while not stop.is_set():
                log.emit("interaction", "keep", clicks=i, keys=k)
                i += 1

        for i in range(30):
            log.emit("attempt", "gone", n=i)
        ths = [threading.Thread(target=noise, args=(k,)) for k in range(6)]
        for t in ths:
            t.start()
        time.sleep(0.05)
        self.assertTrue(log.purge("gone", keep=("consent_withdrawn",)))
        time.sleep(0.05)
        stop.set()
        for t in ths:
            t.join()
        recs = log.read()
        self.assertFalse([r for r in recs if r["pseudonym"] == "gone"])
        kept = [(r["keys"], r["clicks"]) for r in recs if r["pseudonym"] == "keep"]
        self.assertEqual(len(kept), len(set(kept)))                 # nothing written twice
        for k in range(6):                                          # nothing lost in a thread
            mine = sorted(c for kk, c in kept if kk == k)
            self.assertEqual(mine, list(range(len(mine))))
        self.assertGreater(len(kept), 10)
        self.assertEqual(sum(log.counts.values()), len(recs))


# =========================================================================
class TestLockdown(Base):
    """The screen lock (lockdown.py): every way out of the lesson locks the pupil
    on the server until the teacher unlocks."""

    def setUp(self):
        super().setUp()
        self.c = self.codes()
        self.s = self.session(topic="I1")          # A: the lesson has a log
        self.sid = self.s["id"]
        self.part(self.sid, "I1-T1")
        self.now = [time.time()]
        self.room(self.sid).guard.clock = lambda: self.now[0]

    def tick(self, seconds):
        self.now[0] += seconds

    def beat(self, p, page="A", nav="navigate", events=None, state=None):
        b = {"page": page, "nav": nav}
        if events is not None:
            b["events"] = events
        if state is not None:
            b["state"] = state
        r = p.post("/api/p/guard", b)
        self.assertEqual(r.status, 200, r.text)
        return r.json

    def start(self, p):
        return p.post("/api/p/test/start", {"part": "I1-T1"})

    def unlock(self, **b):
        r = self.t.post(f"/api/t/sessions/{self.sid}/unlock", b)
        self.assertEqual(r.status, 200, r.text)
        return r.json

    def guard(self):
        return self.t.get(f"/api/t/sessions/{self.sid}").json["guard"]

    def test_a_violation_locks_and_blocks_the_work_until_the_teacher_unlocks(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.assertFalse(self.beat(p, state={"vis": "visible", "fs": True, "armed": True})["locked"])
        self.assertEqual(self.start(p).status, 200)
        out = self.beat(p, events=[{"seq": 1, "kind": "blur"}])
        self.assertTrue(out["locked"])
        self.assertEqual(out["ack"], 1)
        self.assertIn("mimo okna", out["reason"])
        r = p.post("/api/p/test/item", {"part": "I1-T1"})
        self.assertEqual(r.status, 423)
        self.assertTrue(r.json["guard"]["locked"])
        # what still answers: polling, consent, the page's state
        self.assertEqual(p.get("/api/p/state").status, 200)
        self.assertTrue(p.get("/api/p/state").json["guard"]["locked"])
        self.assertEqual(p.post("/api/p/consent", {}).status, 200)
        self.assertEqual(p.post("/api/p/test/ping", {"part": "I1-T1"}).status, 200)
        g = self.guard()
        self.assertEqual(g["lockedCount"], 1)
        row = g["locked"][0]
        self.assertEqual(row["tag"], out["tag"])
        self.assertIn("klikol/a mimo okna", row["reason"])
        self.assertEqual(self.unlock(ids=[row["id"]])["unlocked"], 1)
        self.assertEqual(p.post("/api/p/test/item", {"part": "I1-T1"}).status, 200)
        self.assertFalse(self.beat(p)["locked"])

    def test_every_kind_of_leaving_locks(self):
        for i, kind in enumerate(("hidden", "blur", "fullscreen", "extension", "restored")):
            p = self.w.pupil(self.s["joinCode"], self.c[i])
            self.beat(p)
            out = self.beat(p, events=[{"seq": 1, "kind": kind, "detail": "x-ai-panel"}])
            self.assertTrue(out["locked"], kind)
        self.assertEqual(self.guard()["lockedCount"], 5)

    def test_what_the_page_reports_in_its_state_locks_too(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertTrue(self.beat(p, state={"vis": "hidden"})["locked"])
        q = self.w.pupil(self.s["joinCode"], self.c[1])
        self.assertFalse(self.beat(q, state={"vis": "visible", "fs": False, "armed": False})["locked"])
        self.assertTrue(self.beat(q, state={"vis": "visible", "fs": False, "armed": True})["locked"])
        # a browser that refused full screen: watched for the rest, the teacher sees it
        r = self.w.pupil(self.s["joinCode"], self.c[2])
        self.beat(r, events=[{"seq": 1, "kind": "fs_failed"}])
        self.assertFalse(self.beat(r, state={"vis": "visible", "fs": False, "armed": True})["locked"])
        self.assertIn(r.login["state"]["guard"]["tag"], self.guard()["noFullscreen"])

    def test_reports_are_acknowledged_once_and_late_ones_still_lock(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p)
        # the page was offline (network off in the developer tools): its queue comes later
        out = self.beat(p, events=[{"seq": 1, "kind": "hidden"}, {"seq": 2, "kind": "blur"}])
        self.assertTrue(out["locked"])
        self.assertEqual(out["ack"], 2)
        self.unlock(all=True)
        self.assertFalse(self.beat(p, events=[{"seq": 1, "kind": "hidden"}, {"seq": 2, "kind": "blur"}])["locked"])
        self.assertTrue(self.beat(p, events=[{"seq": 3, "kind": "blur"}])["locked"])

    def test_an_extension_locks_once_per_kind(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertTrue(self.beat(p, events=[{"seq": 1, "kind": "extension", "detail": "sider-app"}])["locked"])
        self.unlock(all=True)
        self.assertFalse(self.beat(p, events=[{"seq": 2, "kind": "extension", "detail": "sider-app"}])["locked"])
        self.assertTrue(self.beat(p, events=[{"seq": 3, "kind": "extension", "detail": "monica-root"}])["locked"])

    def test_a_reload_is_not_leaving(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.beat(p, page="A")
        self.beat(p, page="A", events=[{"seq": 1, "kind": "pagehide"}])
        self.tick(3)
        self.assertFalse(self.beat(p, page="B", nav="reload")["locked"])
        self.tick(22)                                          # past the grace: still fine
        self.assertFalse(self.beat(p, page="B")["locked"])
        log = self.school_dir() / f"events_{self.sid}.jsonl"
        acts = [x["action"] for x in lines(log) if x["kind"] == "lockdown"]
        self.assertIn("reload", acts)

    def test_leaving_the_page_and_coming_back_locks(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p, page="A")
        self.beat(p, page="A", events=[{"seq": 1, "kind": "pagehide"}])
        self.tick(5)
        out = self.beat(p, page="B", nav="navigate")
        self.assertTrue(out["locked"])
        self.assertEqual(self.guard()["locked"][0]["reason"], "zatvoril/a alebo opustil/a stránku hodiny")
        # a reload claimed too late is leaving as well
        q = self.w.pupil(self.s["joinCode"], self.c[1])
        self.beat(q, page="A")
        self.beat(q, page="A", events=[{"seq": 1, "kind": "pagehide"}])
        self.tick(21)
        self.assertTrue(self.beat(q, page="B", nav="reload")["locked"])

    def test_leaving_and_never_coming_back_locks(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p, page="A")
        self.beat(p, page="A", events=[{"seq": 1, "kind": "pagehide"}])
        self.tick(21)
        self.assertEqual(self.guard()["lockedCount"], 1)

    def test_a_late_pagehide_of_the_old_page_is_ignored(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p, page="A")
        self.beat(p, page="B", nav="reload")                   # the new page was faster
        self.beat(p, page="A", events=[{"seq": 1, "kind": "pagehide"}])
        for _ in range(3):
            self.tick(10)
            self.assertFalse(self.beat(p, page="B")["locked"])
        self.assertEqual(self.guard()["lockedCount"], 0)

    def test_two_windows_with_one_login_lock(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p, page="A")
        self.beat(p, page="B")                                # a duplicated tab (same token)
        self.tick(1)
        self.assertFalse(self.beat(p, page="A")["locked"])     # in flight from before: tolerated
        self.tick(4)
        self.assertFalse(self.beat(p, page="B")["locked"])     # B is still the page
        out = self.beat(p, page="A")                           # still alive: two windows
        self.assertTrue(out["locked"])
        self.assertIn("dvoch oknách", self.guard()["locked"][0]["reason"])
        # a page that went away for good is not "alive": a reload is fine
        q = self.w.pupil(self.s["joinCode"], self.c[1])
        self.beat(q, page="X")
        self.beat(q, page="X", events=[{"seq": 1, "kind": "pagehide"}])
        self.beat(q, page="Y", nav="reload")
        self.tick(10)
        self.beat(q, page="X", events=[{"seq": 1, "kind": "pagehide"}, {"seq": 2, "kind": "pagehide"}])
        self.assertFalse(self.beat(q, page="Y")["locked"])

    def test_silence_locks(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p)
        self.tick(20)
        self.assertFalse(self.beat(p)["locked"])
        self.tick(26)
        out = self.beat(p)
        self.assertTrue(out["locked"])
        self.assertIn("neozvala", self.guard()["locked"][0]["reason"])
        # a pupil who logged in and whose page never beat
        self.w.pupil(self.s["joinCode"], self.c[1])
        self.tick(26)
        self.assertEqual(self.guard()["lockedCount"], 2)

    def test_quiet_pupils_are_shown_before_they_are_locked(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p)
        self.tick(15)
        g = self.guard()
        self.assertEqual(g["lockedCount"], 0)
        self.assertEqual(g["quiet"][0]["seconds"], 15)

    def test_a_second_login_locks_both_devices(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0], device="aaa")
        self.beat(p)
        q = self.w.pupil(self.s["joinCode"], self.c[0], device="bbb")
        self.assertTrue(q.login["state"]["guard"]["locked"])
        self.assertEqual(self.start(p).status, 423)
        self.assertIn("prihlásil/a sa znova", self.guard()["locked"][0]["reason"])

    def test_logout_is_not_silence_but_coming_back_locks(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p)
        self.assertEqual(p.post("/api/p/logout").status, 200)
        self.tick(120)
        g = self.guard()
        self.assertEqual(g["lockedCount"], 0)
        self.assertEqual(len(g["loggedOut"]), 1)
        q = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertTrue(q.login["state"]["guard"]["locked"])

    def test_who_may_unlock(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p, events=[{"seq": 1, "kind": "blur"}])
        url = f"/api/t/sessions/{self.sid}/unlock"
        self.assertEqual(self.w.staff("VEDUCI").post(url, {"all": True}).status, 403)
        self.assertEqual(self.w.staff("FYZIKAR").post(url, {"all": True}).status, 403)
        self.assertEqual(self.t.post(url, {}).status, 400)
        self.assertEqual(self.t.post(url, {"ids": ["nobody"]}).json["unlocked"], 0)
        self.assertEqual(self.w.staff("ADMIN").post(url, {"all": True}).json["unlocked"], 1)
        audit = self.w.ctx.store.q("SELECT detail FROM audit WHERE action='pupils_unlocked'")
        self.assertEqual([json.loads(a["detail"])["count"] for a in audit], [0, 1])

    def test_the_end_of_the_session_releases_everyone(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p, events=[{"seq": 1, "kind": "blur"}])
        self.t.post(f"/api/t/sessions/{self.sid}/close")
        r = p.post("/api/p/guard", {"page": "A"})
        self.assertEqual(r.status, 200)
        self.assertTrue(r.json["released"])
        self.assertFalse(r.json["locked"])

    def test_a_restart_starts_everyone_fresh(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p, events=[{"seq": 1, "kind": "blur"}])
        self.w.restart()
        old = Client(self.w.app, ip="10.0.0.7")
        old.headers = dict(p.headers)
        self.assertEqual(old.post("/api/p/guard", {"page": "A"}).status, 401)  # tokens are memory
        q = self.w.pupil(self.s["joinCode"], self.c[0])                      # the page logs in again
        self.assertFalse(q.login["state"]["guard"]["locked"])

    def test_the_log_holds_locks_of_consenting_pupils_only(self):
        yes = self.pupil_yes(self.s["joinCode"], self.c[0])
        no = self.w.pupil(self.s["joinCode"], self.c[1])
        for p in (yes, no):
            self.beat(p, events=[{"seq": 1, "kind": "hidden"}])
        self.unlock(all=True)
        log = self.school_dir() / f"events_{self.sid}.jsonl"
        recs = [x for x in lines(log) if x["kind"] == "lockdown"]
        mine = self.room(self.sid).pseudonym(self.c[0])
        self.assertEqual({x["pseudonym"] for x in recs}, {mine})
        self.assertEqual([x["action"] for x in recs], ["locked", "unlocked"])
        self.assertEqual(recs[0]["reason"], "hidden")
        self.assertEqual(recs[0]["part"], "I1-T1")
        rep = datacheck.Report()
        datacheck.check_lesson(log, rep)
        self.assertFalse([w for w in rep.warnings if "lockdown" in w], rep.warnings)

    def test_a_locked_pupil_cannot_use_the_lesson_or_the_assistant(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.part(self.sid, "lesson")
        self.assertEqual(p.post("/api/p/lesson/next").status, 200)
        self.beat(p, events=[{"seq": 1, "kind": "blur"}])
        for path in ("next", "ask", "attempt", "skip", "activity/respond"):
            self.assertEqual(p.post(f"/api/p/lesson/{path}", {"taskId": "U1"}).status, 423, path)
        self.assertEqual(p.get("/api/p/lesson/solution").status, 423)
        self.assertEqual(p.get("/api/p/lesson/pulse").status, 200)

    def test_purge_forgets_the_lock(self):
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.beat(p, events=[{"seq": 1, "kind": "blur"}])
        r = self.w.staff("ADMIN").post("/api/a/withdraw", {"code": self.c[0]})
        self.assertEqual(r.status, 200, r.text)
        self.assertEqual(self.guard()["lockedCount"], 0)

    def test_the_protection_is_chosen_with_the_session(self):
        self.t.post(f"/api/t/sessions/{self.sid}/close")
        r = self.t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A",
                                            "lockdown": "nothing"})
        self.assertEqual(r.status, 400)
        r = self.t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A",
                                            "lockdown": "seb"})
        self.assertEqual(r.status, 200, r.text)
        self.assertEqual(r.json["session"]["lockdown"], "seb")
        self.assertEqual(r.json["guard"]["mode"], "seb")
        self.assertRegex(r.json["guard"]["sebQuitPassword"], r"^[a-z2-9]{4}-[a-z2-9]{4}$")
        self.w.restart()                                   # the choice is stored
        self.assertEqual(self.room(r.json["session"]["id"]).lockdown, "seb")


class TestNoProtection(Base):
    """The teacher's third choice, "Bez ochrany" (lockdown "none"): the lesson runs
    without any restriction -- nothing the page reports locks, nobody gets 423."""

    def setUp(self):
        super().setUp()
        self.c = self.codes()
        self.s = self.session(topic="I1", lockdown="none")
        self.sid = self.s["id"]
        self.now = [time.time()]
        self.room(self.sid).guard.clock = lambda: self.now[0]

    def beat(self, p, **b):
        b.setdefault("page", "A")
        r = p.post("/api/p/guard", b)
        self.assertEqual(r.status, 200, r.text)
        return r.json

    def guard(self):
        return self.t.get(f"/api/t/sessions/{self.sid}").json["guard"]

    def test_the_choice_is_stored_and_shown(self):
        self.assertEqual(self.s["lockdown"], "none")
        g = self.guard()
        self.assertEqual(g["mode"], "none")
        self.assertTrue(g["off"])
        self.assertIsNone(g["sebQuitPassword"])
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.assertEqual(p.login["state"]["lockdown"], "none")
        self.assertEqual(self.beat(p)["mode"], "none")
        self.w.restart()
        self.assertEqual(self.room(self.sid).lockdown, "none")
        self.assertTrue(self.room(self.sid).guard.off)

    def test_nothing_locks_and_the_work_goes_on(self):
        self.part(self.sid, "I1-T1")
        p = self.pupil_yes(self.s["joinCode"], self.c[0], device="aaa")
        self.assertEqual(p.post("/api/p/test/start", {"part": "I1-T1"}).status, 200)
        kinds = ("hidden", "blur", "fullscreen", "extension", "restored", "fs_failed", "pagehide")
        out = self.beat(p, events=[{"seq": i + 1, "kind": k} for i, k in enumerate(kinds)],
                        state={"vis": "hidden", "fs": False, "armed": True})
        self.assertFalse(out["locked"])
        self.assertEqual(out["ack"], len(kinds))          # the queue empties
        self.tick(LOST_AFTER * 4)                          # silence, a page that left
        self.assertFalse(self.beat(p, page="B", nav="navigate")["locked"])
        q = self.w.pupil(self.s["joinCode"], self.c[0], device="bbb")   # a second login
        self.assertFalse(q.login["state"]["guard"]["locked"])
        self.assertFalse(self.beat(p, page="A")["locked"])              # two windows
        self.assertEqual(p.post("/api/p/test/item", {"part": "I1-T1"}).status, 200)
        # not the lock: one test sitting stays on one computer (testroom.py), as always
        r = q.post("/api/p/test/item", {"part": "I1-T1"})
        self.assertEqual(r.status, 409)
        self.assertIn("inom počítači", r.json["error"])
        g = self.guard()
        self.assertEqual((g["lockedCount"], g["quiet"], g["loggedOut"], g["noFullscreen"]),
                         (0, [], [], []))

    def test_the_lesson_and_the_assistant_answer(self):
        self.part(self.sid, "lesson")
        p = self.pupil_yes(self.s["joinCode"], self.c[0])
        self.beat(p, events=[{"seq": 1, "kind": "blur"}])
        self.assertEqual(p.post("/api/p/lesson/next").status, 200)
        r = p.post("/api/p/lesson/ask", {"taskId": "U1", "text": "Ako začať?"})
        self.assertNotEqual(r.status, 423, r.text)
        log = self.school_dir() / f"events_{self.sid}.jsonl"
        recs = lines(log)
        self.assertFalse([x for x in recs if x["kind"] == "lockdown"])
        start = [x for x in recs if x["kind"] == "server_start"]
        self.assertEqual(start[0]["lockdown"], "none")

    def test_the_end_of_the_session_still_reaches_the_page(self):
        p = self.w.pupil(self.s["joinCode"], self.c[0])
        self.beat(p)
        self.t.post(f"/api/t/sessions/{self.sid}/close")
        out = self.beat(p)
        self.assertTrue(out["released"])
        self.assertFalse(out["locked"])

    def tick(self, seconds):
        self.now[0] += seconds


class TestSeb(Base):
    """Safe Exam Browser: the session's file, its key, and the proof per request."""

    ORIGIN = "http://test:80"

    def setUp(self):
        super().setUp()
        self.c = self.codes()
        r = self.t.post("/api/t/sessions", {"classId": "GY-2A", "topic": "I1", "condition": "A",
                                            "lockdown": "seb"})
        self.assertEqual(r.status, 200, r.text)
        self.s = r.json["session"]
        self.jc = self.s["joinCode"]
        self.key = self.room(self.s["id"]).seb_key(self.ORIGIN)

    def js_proof(self, key=None, url=None):
        url = url or f"{self.ORIGIN}/?join={self.jc}"
        return {"X-Seb-Url": url, "X-Seb-Ck": seb.url_hash(url, key or self.key)}

    def login(self, headers):
        c = Client(self.w.app, ip="10.0.0.7")
        r = c.post("/api/p/login", {"joinCode": self.jc, "code": self.c[0], "device": "s1"},
                   headers=headers)
        return c, r

    def test_the_file_is_this_sessions_configuration(self):
        r = self.w.staff("UCITEL").get(f"/seb/{self.jc}.seb")     # SEB fetches it, no login
        self.assertEqual(r.status, 200)
        self.assertIn("application/seb", r.headers["content-type"])
        st = seb.read_file(r.body)
        self.assertEqual(st["startURL"], f"{self.ORIGIN}/?join={self.jc}")
        self.assertEqual(st["quitURL"], f"{self.ORIGIN}/seb/koniec")
        self.assertFalse(st["quitURLConfirm"])
        self.assertFalse(st["URLFilterEnableContentFilter"])
        self.assertEqual(seb.config_key(st), self.key)
        pw = self.room(self.s["id"]).seb_quit_password()
        self.assertEqual(st["hashedQuitPassword"], __import__("hashlib").sha256(pw.encode()).hexdigest())
        import re as _re
        rx = _re.compile(st["URLFilterRules"][0]["expression"])
        self.assertTrue(rx.match(f"{self.ORIGIN}/test"))
        self.assertTrue(rx.match("http://test/"))
        self.assertFalse(rx.match("https://chatgpt.com/"))
        self.assertFalse(rx.match("http://test.evil.com/"))

    def test_an_ordinary_browser_is_sent_to_seb(self):
        _, r = self.login({})
        self.assertEqual(r.status, 403)
        self.assertTrue(r.json["seb"])
        self.assertEqual(r.json["sebUrl"], f"seb://test:80/seb/{self.jc}.seb")

    def test_the_javascript_proof_lets_the_pupil_in(self):
        c, r = self.login(self.js_proof())
        self.assertEqual(r.status, 200, r.text)
        c.headers.update(self.js_proof())
        c.headers["X-Token"] = r.json["token"]
        self.assertEqual(c.get("/api/p/state").status, 200)
        self.assertEqual(c.post("/api/p/guard", {"page": "A"}).status, 200)
        del c.headers["X-Seb-Ck"]                       # a request without it
        self.assertEqual(c.get("/api/p/state").status, 403)

    def test_seb_for_windows_header_lets_the_pupil_in(self):
        h = {"X-SafeExamBrowser-ConfigKeyHash": seb.url_hash(f"{self.ORIGIN}/api/p/login", self.key)}
        _, r = self.login(h)
        self.assertEqual(r.status, 200, r.text)
        h = {"X-SafeExamBrowser-ConfigKeyHash": seb.url_hash(f"{self.ORIGIN}/api/p/other", self.key)}
        _, r = self.login(h)                            # the hash of another address
        self.assertEqual(r.status, 403)

    def test_a_wrong_key_or_another_site_is_refused(self):
        _, r = self.login(self.js_proof(key="0" * 64))
        self.assertEqual(r.status, 403)
        _, r = self.login(self.js_proof(url="http://test:80.evil.com/?join=1"))
        self.assertEqual(r.status, 403)
        other = "http://evil.example/"
        _, r = self.login({"X-Seb-Url": other, "X-Seb-Ck": seb.url_hash(other, self.key)})
        self.assertEqual(r.status, 403)

    def test_no_file_for_a_browser_session_or_a_wrong_code(self):
        self.assertEqual(self.t.get("/seb/000000.seb").status, 404)
        self.assertEqual(self.t.get("/seb/whatever").status, 404)
        self.t.post(f"/api/t/sessions/{self.s['id']}/close")
        self.assertEqual(self.t.get(f"/seb/{self.jc}.seb").status, 404)

    def test_the_quit_page(self):
        r = self.t.get("/seb/koniec")
        self.assertEqual(r.status, 200)
        self.assertIn("Hodina skončila", r.text)

    def test_only_staff_see_the_quit_password(self):
        c, r = self.login(self.js_proof())
        self.assertNotIn(self.room(self.s["id"]).seb_quit_password(), r.text)
        ov = self.t.get(f"/api/t/sessions/{self.s['id']}").json
        self.assertEqual(ov["guard"]["sebQuitPassword"], self.room(self.s["id"]).seb_quit_password())

    def test_seb_json_follows_sebs_rules(self):
        st = {"b": 1, "A": True, "a": {"z": "x\\y", "originatorVersion": "v"}, "empty": {},
              "list": [1, "s", False], "data": b"\x00\x01"}
        self.assertEqual(seb.seb_json(st),
                         '{"a":{"z":"x\\y"},"A":true,"b":1,"data":"AAE=","list":[1,"s",false]}')
        # SEB's own quirk, kept: a skipped LAST key leaves the comma before it
        self.assertEqual(seb.seb_json({"a": 1, "zz": {}}), '{"a":1,}')
        self.assertEqual(seb.config_key({}), __import__("hashlib").sha256(b"{}").hexdigest())

    def test_real_seb_files_when_available(self):
        # Moodle's fixtures (mod/quiz/accessrule/seb/tests/fixtures), not shipped here:
        # SEB_FIXTURES=<folder> python -m unittest ... checks the two real keys
        d = os.environ.get("SEB_FIXTURES")
        if not d:
            self.skipTest("SEB_FIXTURES not set")
        import plistlib
        for f, want in (("unencrypted_mac_001.seb", "4fa9af8ec8759eb7c680752ef4ee5eaf1a860628608fccae2715d519849f9292"),
                        ("unencrypted_win_223.seb", "2534e4e9f3188f9f9133bf7cf7b4c5d898292bbd7e8d0230f39d1176636a1431")):
            self.assertEqual(seb.config_key(plistlib.loads((Path(d) / f).read_bytes())), want, f)


# =========================================================================
class TestCoreDrift(unittest.TestCase):
    """The research core in app/core is a copy of the repository's modules.
    Two have documented additions (events.py: per-file locks and a context;
    consent.py: the session text); the others must stay byte-identical, so a
    fix in one copy cannot be forgotten in the other (D44)."""

    SOURCES = {
        "pedagogy.py": "exercise-client", "peqi_live.py": "exercise-client",
        "privacy.py": "exercise-client", "activities.py": "exercise-client",
        "metrics.py": "exercise-client", "providers.py": "exercise-client",
        "qr.py": "exercise-client", "scrub.py": "ai-prompt-monitor/mitm",
        "linkage.py": "assessment", "testy.py": "assessment", "bank.py": "assessment",
        "scoring.py": "assessment", "results.py": "assessment", "datacheck.py": "assessment",
        "calibration.py": "assessment", "effort.py": "assessment", "integrity.py": "assessment",
        "report.py": "assessment", "profiles.py": "assessment",
        "peqi-lexicon.json": "ai-prompt-monitor/src/main/resources",
        "live_check.py": "exercise-client",
    }

    def test_identical(self):
        if not (REPO / "exercise-client").is_dir():
            self.skipTest("the repository's originals are not next to Prod")
        diff = [n for n, d in self.SOURCES.items()
                if (REPO / d / n).read_bytes() != (ROOT / "app" / "core" / n).read_bytes()]
        self.assertEqual(diff, [], "core copies differ from the repository; sync them")

    def test_existing_consent_texts_unchanged(self):
        # the patch added a scope; the lesson and test texts keep their versions
        if not (REPO / "assessment" / "consent.py").is_file():
            self.skipTest("originals not present")
        import importlib.util
        spec = importlib.util.spec_from_file_location("orig_consent", REPO / "assessment" / "consent.py")
        orig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(orig)
        for scope in ("lesson", "test"):
            self.assertEqual(orig.view(scope, "pending")["version"], cs.view(scope, "pending")["version"])


if __name__ == "__main__":
    unittest.main()

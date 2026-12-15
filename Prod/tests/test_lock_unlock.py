"""The teacher's unlock always works, and both screens say in plain words why a
pupil was locked (lockdown.py `epoch`, `describe`).

The bug this guards against (lesson logs of 8 Dec 2026): a pupil left full
screen with Esc and was locked; the teacher unlocked; within a second the page's
heartbeat still said "armed, not in full screen" (it had not heard of the unlock
yet) and the server locked the pupil again -- every time, so the pupil could not
be let back. Now every unlock starts a new cycle, and what the page reported in
an older cycle never locks again.
"""
from __future__ import annotations

import time
import unittest

import support  # noqa: F401  (puts Prod and app/core on the path)

from app import lockdown as ld                        # noqa: E402
from test_app import Base, lines                      # noqa: E402

IN_FS = {"vis": "visible", "fs": True, "armed": True}          # working, in full screen
OUT_OF_FS = {"vis": "visible", "fs": False, "armed": True}     # armed, not in full screen
AT_GATE = {"vis": "visible", "fs": False, "armed": False}      # waiting for the click


class Page:
    """One pupil's page as lockdown.js behaves: its id, its queue's numbers and
    the cycle it last heard from the server."""

    def __init__(self, t, client, page="A"):
        self.t, self.c, self.page, self.seq, self.epoch = t, client, page, 0, 0

    def beat(self, events=(), state=None, epoch=None):
        b = {"page": self.page, "nav": "navigate", "epoch": self.epoch if epoch is None else epoch,
             "events": [dict(e, seq=self.next_seq(), ep=e.get("ep", self.epoch)) for e in events]}
        if state is not None:
            b["state"] = state
        r = self.c.post("/api/p/guard", b)
        self.t.assertEqual(r.status, 200, r.text)
        self.epoch = r.json["epoch"]
        return r.json

    def next_seq(self):
        self.seq += 1
        return self.seq


class LockBase(Base):
    def setUp(self):
        super().setUp()
        self.c = self.codes()
        self.s = self.session(topic="I1")                  # A
        self.sid = self.s["id"]
        self.part(self.sid, "lesson")                       # every task launched
        self.now = [time.time()]
        self.room(self.sid).guard.clock = lambda: self.now[0]

    def tick(self, seconds):
        self.now[0] += seconds

    def page(self, i=0, consent=True):
        cl = (self.pupil_yes if consent else self.w.pupil)(self.s["joinCode"], self.c[i])
        pg = Page(self, cl, page=f"page-{i}")
        self.assertFalse(pg.beat(state=AT_GATE)["locked"])          # the gate after the login
        self.assertFalse(pg.beat(state=IN_FS)["locked"])            # the click: full screen
        return pg

    def guard(self):
        return self.t.get(f"/api/t/sessions/{self.sid}").json["guard"]

    def unlock(self, **b):
        r = self.t.post(f"/api/t/sessions/{self.sid}/unlock", b)
        self.assertEqual(r.status, 200, r.text)
        return r.json

    def row(self):
        rows = self.guard()["locked"]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]


# =========================================================================
class TestUnlockAlwaysWorks(LockBase):
    def test_esc_then_unlock_does_not_lock_again(self):
        """The case from the logs, step by step."""
        pg = self.page()
        out = pg.beat(events=[{"kind": "fullscreen", "detail": "esc"}], state=OUT_OF_FS)
        self.assertTrue(out["locked"])
        self.assertEqual(out["reason"], "Stlačil/a si Esc a opustil/a si celú obrazovku.")
        self.assertEqual(self.row()["reason"], "stlačil/a Esc a opustil/a celú obrazovku")
        for _ in range(3):                                   # the page beats while locked
            self.tick(2)
            self.assertTrue(pg.beat(state=OUT_OF_FS)["locked"])
        self.assertEqual(self.unlock(ids=[self.row()["id"]])["unlocked"], 1)
        # the page has not heard of the unlock: its state is still "armed, out of
        # full screen". That locked the pupil again before. Now: unlocked.
        self.tick(1)
        out = pg.beat(state=OUT_OF_FS)
        self.assertFalse(out["locked"], out)
        self.assertEqual(pg.epoch, 2)
        # the page shows the gate; the teacher sees the pupil has to click
        self.tick(2)
        self.assertFalse(pg.beat(state=AT_GATE)["locked"])
        g = self.guard()
        self.assertEqual((g["lockedCount"], g["atGate"]), (0, [out["tag"]]))
        # nothing locks while the pupil sits at the gate
        for _ in range(10):
            self.tick(5)
            self.assertFalse(pg.beat(state=AT_GATE)["locked"])
        # the click: full screen again, the work goes on
        self.assertFalse(pg.beat(state=IN_FS)["locked"])
        self.assertEqual(self.guard()["atGate"], [])
        for _ in range(12):
            self.tick(5)
            self.assertFalse(pg.beat(state=IN_FS)["locked"])
        self.assertEqual(pg.c.post("/api/p/lesson/next").status, 200)
        self.assertEqual(self.guard()["lockedCount"], 0)

    def test_reports_from_before_the_unlock_never_lock(self):
        pg = self.page()
        pg.beat(events=[{"kind": "blur", "detail": "alt_tab"}])
        self.unlock(all=True)
        # what the page noticed while it was locked, sent late (it was offline)
        out = pg.beat(events=[{"kind": "hidden"}, {"kind": "fullscreen", "detail": "esc"},
                              {"kind": "blur"}, {"kind": "restored"}], state=OUT_OF_FS)
        self.assertFalse(out["locked"], out)
        self.assertEqual(out["ack"], pg.seq)                 # taken, so the page forgets them
        self.assertEqual(self.guard()["lockedCount"], 0)

    def test_a_new_violation_after_the_unlock_locks_again(self):
        pg = self.page()
        pg.beat(events=[{"kind": "blur", "detail": "click_outside"}])
        self.unlock(all=True)
        pg.beat(state=IN_FS)                                 # still in full screen: on it goes
        self.assertEqual(pg.epoch, 2)
        out = pg.beat(events=[{"kind": "fullscreen", "detail": "esc"}], state=OUT_OF_FS)
        self.assertTrue(out["locked"])
        row = self.row()
        self.assertEqual((row["reason"], row["locks"]), ("stlačil/a Esc a opustil/a celú obrazovku", 2))

    def test_still_away_after_the_unlock_locks_again(self):
        """The teacher unlocked a pupil who is still in another window: the first
        heartbeat of the new cycle says so, and that is a lock."""
        pg = self.page()
        pg.beat(events=[{"kind": "hidden", "detail": "ctrl_tab"}])
        self.unlock(all=True)
        self.assertFalse(pg.beat(state={"vis": "hidden", "fs": True, "armed": True})["locked"])  # old cycle
        self.assertTrue(pg.beat(state={"vis": "hidden", "fs": True, "armed": True})["locked"])   # new cycle

    def test_many_cycles_and_unlock_all(self):
        pages = [self.page(i) for i in range(3)]
        causes = [("fullscreen", "esc"), ("blur", "alt_tab"), ("hidden", "ctrl_tab"),
                  ("blur", "click_outside"), ("fullscreen", "f11")]
        for n, (kind, detail) in enumerate(causes, 1):
            for pg in pages:
                self.assertTrue(pg.beat(events=[{"kind": kind, "detail": detail}], state=OUT_OF_FS)["locked"])
            self.assertEqual(self.guard()["lockedCount"], 3)
            self.assertEqual(self.unlock(all=True)["unlocked"], 3)
            for pg in pages:
                self.assertFalse(pg.beat(state=OUT_OF_FS)["locked"])      # stale: before the unlock
                self.assertFalse(pg.beat(state=AT_GATE)["locked"])
                self.assertFalse(pg.beat(state=IN_FS)["locked"])
                self.assertEqual(pg.epoch, n + 1)
            self.assertEqual(self.guard()["lockedCount"], 0)

    def test_unlocking_someone_not_locked_changes_nothing(self):
        pg = self.page()
        self.assertEqual(self.unlock(all=True)["unlocked"], 0)
        self.assertEqual(pg.beat(state=IN_FS)["epoch"], 1)

    def test_the_work_refused_while_locked_goes_through_after_the_unlock(self):
        """What pupil.js does with a 423: wait for the unlock, send it again."""
        pg = self.page()
        t = pg.c.post("/api/p/lesson/next").json
        pg.beat(events=[{"kind": "blur"}])
        body = {"taskId": t["taskId"], "answer": "8 5", "rating": "unsure"}
        r = pg.c.post("/api/p/lesson/attempt", body)
        self.assertEqual(r.status, 423)
        self.assertTrue(r.json["guard"]["locked"])
        self.assertEqual(r.json["guard"]["epoch"], 1)
        self.unlock(all=True)
        self.assertEqual(pg.c.post("/api/p/lesson/attempt", body).status, 200)

    def test_a_page_that_does_not_send_the_cycle_works_as_before(self):
        cl = self.w.pupil(self.s["joinCode"], self.c[0])
        b = {"page": "old", "nav": "navigate"}
        self.assertFalse(cl.post("/api/p/guard", dict(b, state=IN_FS)).json["locked"])
        self.assertTrue(cl.post("/api/p/guard", dict(b, state=OUT_OF_FS)).json["locked"])
        self.unlock(all=True)
        self.assertFalse(cl.post("/api/p/guard", dict(b, state=AT_GATE)).json["locked"])

    def test_after_a_restart_the_page_s_cycle_counts_as_current(self):
        pg = self.page()
        pg.beat(events=[{"kind": "blur"}])
        self.unlock(all=True)
        pg.beat(state=IN_FS)
        self.assertEqual(pg.epoch, 2)
        guard = self.room(self.sid).guard
        guard.guards.clear()                                 # what a restart leaves: nothing
        out = pg.beat(events=[{"kind": "blur", "detail": "click_outside"}], state=IN_FS)
        self.assertTrue(out["locked"])                       # cycle 2 > the new 1: current
        self.unlock(all=True)
        self.assertFalse(pg.beat(state=OUT_OF_FS, epoch=1)["locked"])   # stale again
        self.assertEqual(pg.epoch, 2)

    def test_the_teacher_sees_only_who_still_has_to_click(self):
        """The note "ešte musia kliknúť" lists a pupil between the unlock and the
        click into full screen, and nobody else."""
        pg, other = self.page(0), self.page(1)
        self.assertEqual(self.guard()["atGate"], [])
        out = pg.beat(events=[{"kind": "fullscreen", "detail": "esc"}], state=OUT_OF_FS)
        self.unlock(all=True)
        self.assertEqual(self.guard()["atGate"], [])         # not heard from the page yet
        pg.beat(state=OUT_OF_FS)                             # stale: before the unlock
        self.assertEqual(self.guard()["atGate"], [])
        pg.beat(state=AT_GATE)
        self.assertEqual(self.guard()["atGate"], [out["tag"]])
        pg.beat(state=IN_FS)                                 # the click
        self.assertEqual(self.guard()["atGate"], [])
        # later the teacher starts the test: every page shows its gate again --
        # that is not "after the unlock"
        pg.beat(state=AT_GATE)
        other.beat(state=AT_GATE)
        self.assertEqual(self.guard()["atGate"], [])

    def test_unlocked_still_in_full_screen_is_not_at_the_gate(self):
        pg = self.page()
        pg.beat(events=[{"kind": "blur", "detail": "alt_tab"}])
        self.unlock(all=True)
        pg.beat(state=IN_FS)
        pg.beat(state=IN_FS)
        self.assertEqual(self.guard()["atGate"], [])

    def test_a_browser_without_full_screen_is_never_at_the_gate(self):
        pg = self.page()
        pg.beat(events=[{"kind": "fs_failed"}])
        no_fs = {"vis": "visible", "fs": False, "armed": False}  # what the page says after fs_failed
        self.assertFalse(pg.beat(state=no_fs)["locked"])
        pg.beat(events=[{"kind": "blur"}], state=no_fs)
        self.unlock(all=True)
        pg.beat(state=no_fs)
        pg.beat(state=no_fs)
        g = self.guard()
        self.assertEqual((g["atGate"], g["lockedCount"], len(g["noFullscreen"])), ([], 0, 1))

    def test_the_log_keeps_what_the_pupil_did(self):
        pg = self.page()
        pg.beat(events=[{"kind": "fullscreen", "detail": "esc"}])
        self.unlock(all=True)
        pg.beat(state=OUT_OF_FS)
        log = self.school_dir() / f"events_{self.sid}.jsonl"
        recs = [x for x in lines(log) if x["kind"] == "lockdown"]
        self.assertEqual([(x["action"], x["reason"]) for x in recs],
                         [("locked", "fullscreen"), ("unlocked", "fullscreen")])
        self.assertEqual(recs[0]["detail"], "esc")


# =========================================================================
class TestReasonsInPlainWords(LockBase):
    CASES = [
        ("fullscreen", "esc", "stlačil/a Esc a opustil/a celú obrazovku",
         "Stlačil/a si Esc a opustil/a si celú obrazovku."),
        ("fullscreen", "f11", "stlačil/a F11 a opustil/a celú obrazovku",
         "Stlačil/a si F11 a opustil/a si celú obrazovku."),
        ("fullscreen", "", "opustil/a celú obrazovku", "Opustil/a si celú obrazovku."),
        ("blur", "alt_tab", "prepol/a na iné okno klávesmi Alt+Tab",
         "Prepol/a si na iné okno klávesmi Alt+Tab."),
        ("blur", "cmd_tab", "prepol/a na inú aplikáciu klávesmi Cmd+Tab",
         "Prepol/a si na inú aplikáciu klávesmi Cmd+Tab."),
        ("blur", "win_key", "stlačil/a kláves Windows", "Stlačil/a si kláves Windows."),
        ("blur", "click_outside", "klikol/a mimo okna hodiny", "Klikol/a si mimo okna hodiny."),
        ("blur", "check", "klikol/a mimo okna hodiny alebo prepol/a na inú aplikáciu",
         "Klikol/a si mimo okna hodiny alebo si prepol/a na inú aplikáciu."),
        ("hidden", "ctrl_tab", "prepol/a na inú kartu (Ctrl+Tab)", "Prepol/a si na inú kartu."),
        ("hidden", "new_tab", "otvoril/a novú kartu alebo okno", "Otvoril/a si novú kartu alebo okno."),
        ("hidden", "", "prepol/a na inú kartu, okno alebo aplikáciu",
         "Opustil/a si okno hodiny (iná karta, okno alebo aplikácia)."),
        ("extension", "monica-root", "do stránky vstúpilo rozšírenie prehliadača (monica-root)",
         "Do stránky vstúpilo rozšírenie prehliadača."),
        ("restored", "", "vrátil/a sa na stránku tlačidlom Späť",
         "Vrátil/a si sa na stránku hodiny z inej stránky."),
    ]

    def test_each_cause_on_both_screens(self):
        pg = self.page()
        for kind, detail, teacher, pupil in self.CASES:
            with self.subTest(kind=kind, detail=detail):
                out = pg.beat(events=[{"kind": kind, "detail": detail}])
                self.assertTrue(out["locked"])
                self.assertEqual(out["reason"], pupil)
                self.assertEqual(self.row()["reason"], teacher)
                self.assertEqual(ld.describe(kind, detail), (teacher, pupil))
                self.unlock(all=True)
                self.assertFalse(pg.beat(state=IN_FS)["locked"])    # stale, then current
                self.assertFalse(pg.beat(state=IN_FS)["locked"])

    def test_the_server_s_own_findings_read_plainly(self):
        pg = self.page()
        pg.beat(state={"vis": "hidden", "fs": True, "armed": True})
        self.assertEqual(self.row()["reason"], "prepol/a na inú kartu, okno alebo aplikáciu")
        self.unlock(all=True)
        pg.beat(state=IN_FS)
        pg.beat(state=OUT_OF_FS)
        self.assertEqual(self.row()["reason"], "opustil/a celú obrazovku")
        self.unlock(all=True)
        pg.beat(state=IN_FS)
        self.tick(30)
        self.room(self.sid).guard.sweep()
        self.assertIn("neozvala viac ako 25 sekúnd", self.row()["reason"])

    def test_no_internal_words_reach_the_teacher(self):
        pg = self.page()
        pg.beat(state=OUT_OF_FS)
        row = self.row()
        for word in ("stav stránky", "kontrola", "state", "check"):
            self.assertNotIn(word, row["reason"])


if __name__ == "__main__":
    unittest.main()

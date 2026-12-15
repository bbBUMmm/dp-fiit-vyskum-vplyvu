"""lockdown.py -- the screen lock of a class session (anti-cheating).

From the moment a pupil logs in until the teacher ends the class session, the
pupil's device must show the lesson and nothing else. A web page cannot stop a
person from closing it or switching windows; what it can do is notice, and what
the SERVER can do is refuse the pupil's work until the teacher lets them back.
So every way out of the lesson locks the pupil, the lock lives on the server
(a pupil who removes the overlay in the browser still gets "423 Locked" for every
answer), and only the teacher unlocks.

What locks a pupil (the page reports it; the server decides):
  hidden      the page was hidden: another tab, window or app, a phone's lock screen
  blur        the window lost focus: a click into another window or the browser bar
  fullscreen  the pupil left full screen (the page asks for it after every load)
  extension   a browser extension put its own frame or element into the page
  left        the page was closed or left and did not come back as a reload
  restored    the page came back from the browser's history (Back after leaving)
  relogin     a second login with the same code in this session (another device,
              a new window, a closed tab, a logout and login)
  lost        no sign of the page for LOST_AFTER seconds (closed browser, sleep,
              the network switched off in the developer tools)

The page queues what it noticed and sends it again with every heartbeat until the
server acknowledges it, so blocking the network for a moment only delays the lock.
A reload is not leaving: the new page says so within LEAVE_GRACE seconds.

Unlocking always works. Every unlock starts a new cycle of the pupil's guard
(`epoch`); the page sends the cycle it knows with every heartbeat and with every
report. What the page noticed or reported about itself in an older cycle
happened before the teacher let the pupil back, so it never locks again. (It
did: a pupil who left full screen with Esc kept "not in full screen" in the page's
state until the page heard of the unlock, and that state locked them again within
a second, every time.) After the unlock the page asks for full screen again with
one click; until then it says so (`armed: false`) and the teacher sees it.

The page also says what the pupil did just before (`detail`): Esc, F11, Alt+Tab,
Cmd+Tab, the Windows key, Ctrl+Tab, a new tab, a click outside the window. Both
screens show the reason in plain words (`describe`).

Without protection (the teacher's third choice, "none"): the guard book is off.
It never locks anybody, the page asks for nothing (no full screen, no blocked
keys) and its heartbeat only tells it when the session ends.

The state is in memory only, like the pupils' tokens (auth.py): no pseudonym of a
pupil who has not consented is written anywhere. A restart of the server starts
every pupil fresh; pupils cannot cause one. Into the lesson's log (consenting
pupils only) go the locks, unlocks and reloads, with the part that was running.
"""
from __future__ import annotations

import threading
import time

LOST_AFTER = 25.0          # seconds without a heartbeat (the page beats every 5 s)
LEAVE_GRACE = 20.0         # seconds a reload has to report back after the page hid
TWICE_AFTER = 3.0          # a replaced page that still beats this long after: two windows

# What the teacher reads (he or she did it) and what the pupil reads (you did
# it), per reason and, where the page saw it, what the pupil did just before
# (the page's `detail`, lockdown.js `cause`). (reason, None) is the fallback.
TEXTS = {
    ("fullscreen", "esc"): ("stlačil/a Esc a opustil/a celú obrazovku",
                            "Stlačil/a si Esc a opustil/a si celú obrazovku."),
    ("fullscreen", "f11"): ("stlačil/a F11 a opustil/a celú obrazovku",
                            "Stlačil/a si F11 a opustil/a si celú obrazovku."),
    ("fullscreen", None): ("opustil/a celú obrazovku",
                           "Opustil/a si celú obrazovku."),
    ("blur", "alt_tab"): ("prepol/a na iné okno klávesmi Alt+Tab",
                          "Prepol/a si na iné okno klávesmi Alt+Tab."),
    ("blur", "cmd_tab"): ("prepol/a na inú aplikáciu klávesmi Cmd+Tab",
                          "Prepol/a si na inú aplikáciu klávesmi Cmd+Tab."),
    ("blur", "win_key"): ("stlačil/a kláves Windows",
                          "Stlačil/a si kláves Windows."),
    ("blur", "click_outside"): ("klikol/a mimo okna hodiny",
                                "Klikol/a si mimo okna hodiny."),
    ("blur", None): ("klikol/a mimo okna hodiny alebo prepol/a na inú aplikáciu",
                     "Klikol/a si mimo okna hodiny alebo si prepol/a na inú aplikáciu."),
    ("hidden", "ctrl_tab"): ("prepol/a na inú kartu (Ctrl+Tab)",
                             "Prepol/a si na inú kartu."),
    ("hidden", "new_tab"): ("otvoril/a novú kartu alebo okno",
                            "Otvoril/a si novú kartu alebo okno."),
    ("hidden", "alt_tab"): ("prepol/a na iné okno klávesmi Alt+Tab",
                            "Prepol/a si na iné okno klávesmi Alt+Tab."),
    ("hidden", "cmd_tab"): ("prepol/a na inú aplikáciu klávesmi Cmd+Tab",
                            "Prepol/a si na inú aplikáciu klávesmi Cmd+Tab."),
    ("hidden", "win_key"): ("stlačil/a kláves Windows",
                            "Stlačil/a si kláves Windows."),
    ("hidden", None): ("prepol/a na inú kartu, okno alebo aplikáciu",
                       "Opustil/a si okno hodiny (iná karta, okno alebo aplikácia)."),
    ("extension", None): ("do stránky vstúpilo rozšírenie prehliadača",
                          "Do stránky vstúpilo rozšírenie prehliadača."),
    ("left", None): ("zatvoril/a alebo opustil/a stránku hodiny",
                     "Stránka hodiny sa zatvorila alebo si z nej odišiel/odišla."),
    ("restored", None): ("vrátil/a sa na stránku tlačidlom Späť",
                         "Vrátil/a si sa na stránku hodiny z inej stránky."),
    ("relogin", None): ("prihlásil/a sa znova (iné zariadenie, nové okno alebo zatvorená stránka)",
                        "Prihlásil/a si sa znova."),
    ("lost", None): ("stránka hodiny sa neozvala viac ako 25 sekúnd (zatvorený prehliadač, "
                     "uspaný počítač alebo výpadok siete)",
                     "Stránka hodiny sa dlhšie neozvala."),
    ("twice", None): ("má hodinu otvorenú v dvoch oknách alebo zariadeniach",
                      "Hodinu máš otvorenú ešte v inom okne alebo zariadení. Zatvor ho."),
}
LOCKING = {"hidden", "blur", "fullscreen", "extension", "restored"}


def describe(reason: str | None, detail: str = "") -> tuple[str, str]:
    """(the teacher's text, the pupil's text) of a lock."""
    reason = reason or ""
    t = TEXTS.get((reason, detail or None)) or TEXTS.get((reason, None))
    if t is None:
        return reason, ""
    if reason == "extension" and detail:              # which one: the element's name
        return f"{t[0]} ({detail})", t[1]
    return t


# the teacher's text of each reason without what the pupil did (older callers)
REASONS = {r: t[0] for (r, d), t in TEXTS.items() if d is None}
PUPIL_TEXT = {r: t[1] for (r, d), t in TEXTS.items() if d is None}


def _int(v) -> int:
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def tag_of(p: str) -> str:
    """The short id both screens show (the teacher's grid uses the same)."""
    return p[:4]


class Guard:
    __slots__ = ("p", "first_at", "last_beat", "page", "seqs", "locked_at", "reason",
                 "detail", "locks", "leaving", "fs_failed", "logins", "seen_ext",
                 "unlocked_at", "unlocked_by", "out_at", "old_pages", "epoch", "gate")

    def __init__(self, p: str, now: float):
        self.p = p
        self.first_at = now
        self.last_beat = now              # a login counts as a sign of life
        self.page: str | None = None
        self.seqs: dict[str, int] = {}
        self.locked_at: float | None = None
        self.reason: str | None = None
        self.detail = ""
        self.locks = 0
        self.leaving: tuple[str, float] | None = None
        self.fs_failed = False
        self.logins = 1
        self.seen_ext: set[str] = set()
        self.unlocked_at: float | None = None
        self.unlocked_by: str | None = None
        self.out_at: float | None = None    # logged out: gone, not "lost"
        self.old_pages: dict[str, float] = {}    # pages this one replaced, and when
        self.epoch = 1                      # the lock cycle: every unlock starts a new one
        # after an unlock, until the page is back at work: None (not heard yet),
        # True (the page waits for the click into full screen), False (back)
        self.gate: bool | None = False


class GuardBook:
    """The guards of one class session. `on_event(p, action, reason, detail)` is
    called (outside the lock) for every lock, unlock and accepted reload."""

    def __init__(self, on_event=None, clock=time.time, off: bool = False):
        self.lock = threading.RLock()
        self.guards: dict[str, Guard] = {}
        self.on_event = on_event
        self.clock = clock
        self.closed = False
        self.off = off                     # a session without protection: nobody is locked

    # --- internals -------------------------------------------------------------------
    def _lock(self, g: Guard, reason: str, detail: str, now: float, out: list) -> None:
        if g.locked_at is not None or self.off:
            return
        g.locked_at, g.reason, g.detail = now, reason, detail[:120]
        g.locks += 1
        g.leaving = None
        out.append((g.p, "locked", reason, g.detail))

    def _check_time(self, g: Guard, now: float, out: list) -> None:
        if g.locked_at is not None or self.closed or g.out_at is not None:
            return
        gap = now - g.last_beat
        if gap > LOST_AFTER:
            self._lock(g, "lost", f"{gap:.0f} s", now, out)
        elif g.leaving and now - g.leaving[1] > LEAVE_GRACE:
            self._lock(g, "left", "", now, out)

    def _emit(self, out: list) -> None:
        if self.on_event:
            for p, action, reason, detail in out:
                try:
                    self.on_event(p, action, reason, detail)
                except Exception:          # the log must never break the lock
                    pass

    # --- the pupil ---------------------------------------------------------------------
    def login(self, p: str) -> bool:
        """A login; True if it locked the pupil (not their first in this session)."""
        now, out = self.clock(), []
        with self.lock:
            g = self.guards.get(p)
            if g is None:
                self.guards[p] = Guard(p, now)
                return False
            g.logins += 1
            g.last_beat = now
            g.page = None
            g.out_at = None
            self._lock(g, "relogin", f"{g.logins}. prihlásenie", now, out)
        self._emit(out)
        return bool(out)

    def known(self, p: str) -> bool:
        return p in self.guards

    def logout(self, p: str) -> None:
        """The pupil logged out: not watched any more; a new login locks."""
        with self.lock:
            g = self.guards.get(p)
            if g is not None:
                g.out_at = self.clock()
                g.leaving = None

    def beat(self, p: str, b: dict) -> dict:
        """A heartbeat or a report from the pupil's page; the answer is the state
        the page shows and the last event it may forget."""
        now, out = self.clock(), []
        page = str(b.get("page") or "")[:40]
        nav = str(b.get("nav") or "")
        # the cycle the page knows (0: a new page that has not heard it yet)
        ep = _int(b.get("epoch"))
        with self.lock:
            g = self.guards.get(p)
            if g is None:                  # a token from before a restart: start fresh
                g = self.guards[p] = Guard(p, now)
            # a page from before a restart may know a higher cycle: it is current
            current = ep == 0 or ep >= g.epoch
            self._check_time(g, now, out)
            events = b.get("events") if isinstance(b.get("events"), list) else []
            only_leaving = bool(events) and all(isinstance(e, dict) and e.get("kind") == "pagehide"
                                                for e in events)
            replaced = page in g.old_pages and page != g.page
            if replaced and not only_leaving and now - g.old_pages[page] > TWICE_AFTER:
                # a page that another one replaced is still alive: a duplicated tab,
                # a second window or device with the same login
                self._lock(g, "twice", "", now, out)
            if page and page != g.page and not only_leaving and not replaced:
                if g.page:
                    g.old_pages[g.page] = now
                    if len(g.old_pages) > 12:
                        g.old_pages.pop(next(iter(g.old_pages)))
                g.old_pages.pop(page, None)
                if g.leaving and g.leaving[0] != page:
                    if nav == "reload" and now - g.leaving[1] <= LEAVE_GRACE:
                        out.append((p, "reload", "", ""))
                        g.leaving = None
                    else:
                        self._lock(g, "left", "", now, out)
                g.page = page
            ack = g.seqs.get(page, 0)
            for e in events[:50]:
                if not isinstance(e, dict):
                    continue
                try:
                    seq = int(e.get("seq") or 0)
                except (TypeError, ValueError):
                    continue
                if seq <= g.seqs.get(page, 0):
                    continue
                g.seqs[page] = seq
                ack = seq
                kind = str(e.get("kind") or "")
                detail = str(e.get("detail") or "")[:80]
                e_ep = _int(e.get("ep")) or ep
                if kind in LOCKING:
                    if e_ep and e_ep < g.epoch:
                        # noticed before the teacher's unlock: the unlock covers it
                        continue
                    if kind == "extension":
                        if detail in g.seen_ext:
                            continue
                        g.seen_ext.add(detail)
                    self._lock(g, kind, detail, now, out)
                elif kind == "fs_failed":
                    g.fs_failed = True
                elif kind == "pagehide":
                    if page and page == g.page and g.locked_at is None:
                        g.leaving = (page, now)
            if len(g.seqs) > 20:           # old pages of this pupil
                for k in list(g.seqs)[:-10]:
                    g.seqs.pop(k, None)
            st = b.get("state") if isinstance(b.get("state"), dict) else None
            # the page's state in an older cycle is from before the unlock: it is
            # what the teacher let the pupil back from, never a new lock
            if st and not only_leaving and current:
                if st.get("vis") == "hidden":
                    self._lock(g, "hidden", "state", now, out)
                elif st.get("armed") and st.get("fs") is False and not g.fs_failed:
                    self._lock(g, "fullscreen", "state", now, out)
                if g.gate is not False:    # unlocked: is the page back in full screen?
                    g.gate = bool(not st.get("armed") and st.get("fs") is False and not g.fs_failed)
            if not only_leaving:
                g.last_beat = now
                g.out_at = None
            view = self._view(g)
        self._emit(out)
        view["ack"] = ack
        return view

    def _view(self, g: Guard) -> dict:
        locked = g.locked_at is not None
        return dict(locked=locked, tag=tag_of(g.p),
                    reason=describe(g.reason, g.detail)[1] if locked else None,
                    since=g.locked_at, epoch=g.epoch)

    def view(self, p: str) -> dict:
        now, out = self.clock(), []
        with self.lock:
            g = self.guards.get(p)
            if g is None:
                return dict(locked=False, tag=tag_of(p), reason=None, since=None, epoch=1)
            self._check_time(g, now, out)
            v = self._view(g)
        self._emit(out)
        return v

    def is_locked(self, p: str) -> bool:
        now, out = self.clock(), []
        with self.lock:
            g = self.guards.get(p)
            if g is None:
                return False
            self._check_time(g, now, out)
            locked = g.locked_at is not None
        self._emit(out)
        return locked

    def forget(self, p: str) -> None:
        with self.lock:
            self.guards.pop(p, None)

    # --- the teacher ---------------------------------------------------------------------
    def sweep(self) -> None:
        now, out = self.clock(), []
        with self.lock:
            for g in self.guards.values():
                self._check_time(g, now, out)
        self._emit(out)

    def unlock(self, ids: list[str] | None, actor: str) -> int:
        """Unlock the pupils whose id (overview) is in `ids`, or all if None."""
        now, out = self.clock(), []
        with self.lock:
            for g in self.guards.values():
                if g.locked_at is None:
                    continue
                if ids is not None and g.p[:10] not in ids:
                    continue
                reason = g.reason or ""
                g.locked_at, g.reason, g.detail = None, None, ""
                g.unlocked_at, g.unlocked_by = now, actor
                g.leaving = None
                g.last_beat = now          # the page gets a fresh window to beat
                g.page = None              # its next page is expected, not "left"
                g.epoch += 1               # what the page reported so far is covered
                g.gate = None              # back at work after its next report
                out.append((g.p, "unlocked", reason, actor))
        self._emit(out)
        return len(out)

    def overview(self) -> dict:
        self.sweep()
        now = self.clock()
        with self.lock:
            gs = list(self.guards.values())
        locked = sorted((g for g in gs if g.locked_at is not None), key=lambda g: g.locked_at)
        if self.off:                       # nothing to warn about: nobody gets locked
            return dict(locked=[], quiet=[], loggedOut=[], noFullscreen=[], atGate=[],
                        watched=0, lockedCount=0, unlocks=0, off=True)
        return dict(off=False,
            locked=[dict(id=g.p[:10], tag=tag_of(g.p), reason=describe(g.reason, g.detail)[0],
                         kind=g.reason, detail=g.detail, at=g.locked_at, locks=g.locks)
                    for g in locked],
            # unlocked, but the page still waits for the click into full screen
            atGate=[tag_of(g.p) for g in gs if g.locked_at is None and g.gate is True
                    and g.out_at is None],
            quiet=[dict(tag=tag_of(g.p), seconds=round(now - g.last_beat))
                   for g in gs if g.locked_at is None and g.out_at is None
                   and now - g.last_beat > 12],
            loggedOut=[tag_of(g.p) for g in gs if g.out_at is not None and g.locked_at is None],
            noFullscreen=[tag_of(g.p) for g in gs if g.fs_failed],
            watched=len(gs), lockedCount=len(locked),
            unlocks=sum(1 for g in gs if g.unlocked_at))

    def release(self) -> None:
        with self.lock:
            self.closed = True
            for g in self.guards.values():
                g.locked_at, g.reason, g.leaving = None, None, None

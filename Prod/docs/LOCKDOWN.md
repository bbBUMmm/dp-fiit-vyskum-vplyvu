# The screen lock (anti-cheating)

From login until the teacher ends the session, the pupil's screen belongs to the
lesson. Any way out locks the pupil. The server then refuses all their work until
the teacher unlocks them on the session page.

Code: `app/lockdown.py` (rules), `app/seb.py` (Safe Exam Browser),
`static/lockdown.js` (the page), the routes in `app/routes.py`.

## Three choices — the teacher picks one when starting the session

| | **Zámok v prehliadači** (default) | **Safe Exam Browser** | **Bez ochrany** |
|---|---|---|---|
| value | `browser` | `seb` | `none` |
| where | any browser, any device | school computers with SEB installed | any browser, any device |
| what stops the pupil | full screen + watching; leaving locks | SEB itself: no other apps, sites, tabs, shortcuts, extensions; the browser cannot be closed without the password | nothing: no full screen, no blocked keys or menu, nobody is locked |
| ordinary browser | allowed | refused (the login page offers the "Otvoriť v Safe Exam Browseri" button) | allowed |
| teacher sees | locked pupils, reasons, Unlock | the same + the SEB quit password | only "Bez ochrany" |

For now the form shows **Safe Exam Browser** switched off ("teraz sa nepoužíva"):
visible, not clickable. The server still accepts `seb` (the tests use it through
the API).

The choice is stored with the session and written to the audit log (`session_created`)
and to the lesson log's `server_start` record (`lockdown`), so the analysis can tell
lessons without protection apart.

**Bez ochrany** switches the guard off on the server (`GuardBook(off=True)`: nothing
locks, no 423) and in the page (no gate, no watching). The page still sends its
heartbeat so it learns when the teacher ends the session. Rules that protect the
data, not the screen, stay: one test sitting stays on one computer (`testroom.py`).

## What locks the pupil

| reason (teacher sees) | how it is detected |
|---|---|
| switched to another tab, window or app | `visibilitychange` → hidden; checked again on every heartbeat |
| clicked outside the lesson window | window `blur`; `document.hasFocus()` on every heartbeat |
| left full screen | `fullscreenchange` (after the pupil entered it through the gate) |
| a browser extension entered the page | a frame or custom element the app never creates |
| closed or left the lesson page | `pagehide` without a new page within 20 s (a reload is allowed) |
| came back with the Back button | `pageshow` from the back/forward cache |
| logged in again | a second login with the same code (another device, another browser) |
| lesson open in two windows | an old page of the same login keeps beating (duplicated tab) |
| the page went silent for 25 s | no heartbeat (frozen page, devtools pause, killed browser, network cut) |

Reports are queued and resent until the server confirms them, so cutting the network
only delays the lock. When the page comes back, its queued reports lock the pupil.

### The reason in plain words

Both screens say what the pupil did, not only what the page noticed. The page
remembers the last key (2 s) and the mouse leaving the window (5 s) and sends a
cause with the report; `lockdown.describe(kind, cause)` gives the teacher's and
the pupil's sentence (`TEXTS`):

| the page noticed | cause | teacher sees | pupil sees |
|---|---|---|---|
| left full screen | `esc` | stlačil/a Esc a opustil/a celú obrazovku | Stlačil/a si Esc a opustil/a si celú obrazovku. |
| left full screen | `f11` | stlačil/a F11 a opustil/a celú obrazovku | Stlačil/a si F11 … |
| lost the focus | `alt_tab` | prepol/a na iné okno klávesmi Alt+Tab | Prepol/a si na iné okno klávesmi Alt+Tab. |
| lost the focus | `cmd_tab` (Mac) / `win_key` | … klávesmi Cmd+Tab / stlačil/a kláves Windows | the same, to the pupil |
| lost the focus | `click_outside` (the mouse left the window just before) | klikol/a mimo okna hodiny | Klikol/a si mimo okna hodiny. |
| hidden | `ctrl_tab`, `new_tab` | prepol/a na inú kartu (Ctrl+Tab) / otvoril/a novú kartu alebo okno | … |
| anything without a cause | — | the kind in words, e.g. "klikol/a mimo okna hodiny alebo prepol/a na inú aplikáciu" | the same |

A key the operating system takes (the Tab of Alt+Tab) never reaches the page;
its modifier does. Browsers that do not pass Esc to the page (Firefox, Safari)
give "opustil/a celú obrazovku" without the key. The cause goes to the lesson
log as `detail`.

**Locked** means:
- the pupil's page shows "Hodina je zamknutá" with a 4-character number;
- every request that records work or shows new work answers **423**;
- polling, consent and logout still work.

**Unlocked** means:
- still in full screen (Alt+Tab, a click outside): the lock screen goes away, the pupil goes on;
- out of full screen (Esc): the page shows the gate with "Učiteľ ťa odomkol. Pokračuj na celej obrazovke." and one click brings full screen back; until then the teacher sees "Žiak … je odomknutý a ešte musí kliknúť …"; if the browser does not switch, the gate asks once more, then the pupil goes on without it (`fs_failed`, the teacher sees it);
- a request the server refused while the pupil was locked (an answer, the next task, an activity) waits in the page and goes again after the unlock: no reload, no lost draft; a question to the assistant is not sent again (it is written as refused);
- a page still away (another tab, another app) when the teacher unlocks locks again at its next heartbeat, with the reason.

### The unlock always holds: lock cycles

Every unlock starts a new cycle (`Guard.epoch`). The page sends the cycle it
knows with every heartbeat and every report. What the page noticed or reported
in an older cycle (its state "armed, out of full screen", a late `blur`) is what
the teacher let the pupil back from: it never locks again. A page that has not
heard a cycle yet (a new page, `epoch` 0) and a page that knows a higher one
(after a server restart) count as current.

This fixes the lessons of 8 Dec 2026: after Esc the teacher unlocked, the page
had not heard of it yet, its next heartbeat still said "out of full screen", and
the server locked the pupil again within 0–2 s, after every unlock.

A heartbeat the network holds for more than 8 s is dropped and sent again, so a
stalled connection cannot keep a pupil on the lock screen after the unlock.

**Not a lock:**
- a reload;
- moving between the app's own pages (the teacher switches parts);
- the teacher ending the session: full screen ends, SEB quits;
- a server restart: the lock state is in memory, like the pupils' tokens, so everyone starts unlocked.

## The teacher

On the session page, the card **Zámok obrazoviek** shows:
- the locked pupils (number, the reason in words, time, how many times), each with **Odomknúť**;
- **Odomknúť všetkých**;
- unlocked pupils who still have to click "Pokračovať na celej obrazovke";
- pupils who are silent and about to lock;
- browsers that refused full screen.

The card refreshes every 2 s, but a pupil's row is rebuilt only when it changes,
so a refresh never swallows a click on **Odomknúť**.

The number matches the one on the pupil's screen. Ask the pupil what happened before you unlock them. Every unlock is in the audit log (`pupils_unlocked`).

Locks and unlocks of pupils who agreed to the research go into the lesson log (`kind: "lockdown"`, with the reason and the running part). Pupils who did not agree leave no record.

## Safe Exam Browser on the school computers

1. **Install SEB once on each computer** (school IT, needs admin rights). It is free:
   https://safeexambrowser.org/download_en.html. Use SEB 3.x for Windows or macOS.
2. **Start the session** with *Safe Exam Browser* selected.
3. **The pupil** opens the site, types the code and clicks **Otvoriť v Safe Exam Browseri**. Behind it is a `sebs://<site>/seb/<code>.seb` link. SEB downloads the session's settings and opens the lesson with the code filled in.
4. **At the end of the session**, SEB closes by itself (its quit address `/seb/koniec`). To close SEB earlier (emergency), type the quit password shown on the teacher's panel.

### What the SEB settings contain

The server generates one file per session, and nobody edits it by hand:
- full screen;
- only the site's address is allowed (URL filter);
- no new windows, no developer tools, no downloads, no printing;
- the quit address and a quit password;
- cookies cleared at start and end.

### How the server knows it is SEB

The server checks SEB's **Config Key** of this session's settings on every request:
- SEB for Windows sends it as the `X-SafeExamBrowser-ConfigKeyHash` header;
- SEB for macOS and iPad gives it to the page (`SafeExamBrowser.security.configKey`), and the page sends it back.

A request without the key, with a wrong key, or with a key for another address is refused (403).

## Honest limits

No software stops everything. What is left:

- **A second device** (a phone under the desk) in either mode. Only the teacher's eyes stop it.
- **Browser mode:**
  - A second monitor can show a window that was open before. The pupil can read it, but typing into it moves the focus, and that locks.
  - A browser prepared in advance with a userscript that fakes the page's events would not be caught. This takes deliberate preparation, and SEB mode closes it.
  - Phones without a full-screen API (iPhone) are watched (tab, app, focus) but not held in full screen.
- **SEB mode:** the Config Key can be computed from the public `.seb` file. A pupil who builds a modified browser that sends it could get in. This takes serious preparation. SEB's own Browser Exam Key, which checks the SEB binary, is not used because it differs per SEB version and platform.

## Tests

- `tests/test_app.py`:
  - `TestLockdown`: every reason, the queue, the reload rule, two windows, silence, relogin, logout, who may unlock, the end of the session, a restart, the log, the 423 refusals, purge;
  - `TestNoProtection`: the choice is stored, nothing the page reports locks, a second login and silence do not lock, the work and the assistant answer, `server_start` holds the mode, the end still reaches the page;
  - `TestSeb`: the file, the key per SEB's rules and against two real SEB files when `SEB_FIXTURES` is set, the header and page proofs, refusals, the quit page.
- `tests/test_lock_unlock.py`: the case from the logs step by step (Esc, unlock, the stale state, the gate, the click, the work); reports from before the unlock never lock; a new violation and a page still away lock again; five rounds with three pupils and "unlock all"; a refused answer goes through after the unlock; pages without the cycle; a restart; the log keeps the cause; the note about the gate (only between the unlock and the click; never for a browser without full screen); every cause in words on both screens; no internal words for the teacher.
- `tests/e2e/lock.cjs`: Chromium in real full screen: Esc (locks, unlock, no new lock for 8 s, the gate says so, the teacher sees who must click, one click, the work goes on, the same page); Alt+Tab; a click outside the window; another tab, unlocked while still away; an activity started and a draft kept during the lock; an answer sent just as the lock came (423, sent again, saved); a reload while locked; the network cut while locked; a heartbeat stuck in the network; three rounds in a row; two pupils and "Odomknúť všetkých"; Esc in the middle of a test; the teacher's row stays the same element across refreshes; no internal words on the teacher's card.
- `tests/e2e/ui.cjs`: a real browser leaves the window, is locked, gets 423, and the teacher unlocks.
- `tests/e2e/ui_more.cjs`:
  - a reload does not lock;
  - a session in SEB: an ordinary browser is refused, SEB (its page API emulated with the real file's key) gets in, and the end quits SEB;
  - a session without protection: no gate, leaving the window, the right-click menu and blocked keys lock nothing, and the end still reaches the page.
- `tests/load/load.py`: 100 pupils with heartbeats, none locked.

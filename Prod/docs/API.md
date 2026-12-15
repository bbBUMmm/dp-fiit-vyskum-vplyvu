# API

JSON in and out (`Content-Type: application/json`, body ≤ 64 kB). Errors are
`{"error": "<Slovak message for the user>", ...}` with the status below. Every
response carries the security headers listed in ARCHITECTURE.md §6.

| status | meaning |
|---|---|
| 400 | the request is wrong (the message says what to fix); `field` names the input when there is one |
| 401 | no login or it expired — staff log in again; pupil pages log in again with their codes |
| 403 | not allowed for this role, class, subject or network |
| 404 | does not exist (or a closed session for actions that need an open one) |
| 405 | wrong method · 413 body too large · 415 not JSON |
| 409 | a state the page must react to: `closed: true` (the lesson ended), `part` (the teacher switched parts), `done: true` (test already finished) |
| 423 | the pupil is locked by the screen lock (`locked: true, guard: {tag, reason, epoch}`); only polling, consent, logout and `/api/p/guard` answer until the teacher unlocks. The pupil's pages keep the request and send it again after the unlock (docs/LOCKDOWN.md) |
| 403 `seb` | the session runs in Safe Exam Browser and the request has no valid proof: `{seb: true, sebUrl, sebDownload}` |
| 429 | rate limit |

## Pupils — header `X-Token`

| method | path | body → answer |
|---|---|---|
| POST | `/api/p/login` | `{joinCode, code, device}` → `{token, resumed, consent, state}`. 400 with `field: "joinCode"` or `"code"`; 403 outside the school's network |
| GET | `/api/p/state` | → `{sessionId, part, kind: wait\|lesson\|test, closed, subject, topic, topicId, className, assistant, consent}`; `{closed: true}` when the lesson ended |
| POST | `/api/p/consent` | `{}` reads, `{choice: "yes"\|"no"}` changes → `{state, version, text}` (+ `purged` after a withdrawal); 403 without a signed paper consent. The pages only ask the first question: there is no withdraw button during the lesson (the pupil tells the teacher after it; `/api/a/withdraw`) |
| POST | `/api/p/logout` | → `{ok}` |
| POST | `/api/p/guard` | `{page, nav, epoch, events: [{seq, kind, detail, ep}], state: {vis, fs, armed}}` → `{locked, tag, reason, since, epoch, ack, released, mode, part}` — the screen lock's heartbeat (5 s, 2 s while locked) and reports. `detail` of a report: what the pupil did (`esc`, `f11`, `alt_tab`, `cmd_tab`, `win_key`, `click_outside`, `ctrl_tab`, `new_tab`, or empty); `reason`: the pupil's sentence. `epoch`: the lock cycle; a report or a state from an older cycle (`ep`/`epoch` below the pupil's) never locks; 0: not heard yet. `released` after the end of the session |

In a Safe Exam Browser session every pupil request also carries `X-Seb-Url` and
`X-Seb-Ck` (the page's SEB key), or SEB for Windows sends `X-SafeExamBrowser-ConfigKeyHash`.

### The lesson (409 with `part` when the lesson is not the current part)

| method | path | body → answer |
|---|---|---|
| GET | `/api/p/lesson/config` | → `{condition, topic, subject, assistantEnabled, adaptive, nTasks, part}` |
| GET | `/api/p/lesson/pulse` | → `{activity, part, closed, released, solution}` — the page's 2-second beat; `released`: how many mandatory tasks the teacher launched (a waiting page fetches `next` when it changes); `solution`: `{taskId, version}` of the worked solution the teacher shows the class, or `null` |
| POST | `/api/p/lesson/next` | → the next task among those the teacher launched `{taskId, prompt, skillLabel, index, total, kind, released}`; `{waiting: true, released, total, completed}` when none is launched yet or the pupil has done every launched one (nothing is written); `{done: true}` only when all are launched and done |
| POST | `/api/p/lesson/attempt` | `{taskId, answer, rating: sure_correct\|unsure\|sure_wrong, pastedFromAssistant}` → `{ok, rating}`: the task's one final answer with the pupil's own rating (written as `correct` true/false/false and `confidence` 100/50/0 too); the task is done whatever the rating; 400 without a rating; 409 when the task already has its answer or was skipped |
| POST | `/api/p/lesson/skip` | `{taskId}`; a task already answered or skipped stays as it is (`{ok, already: true}`, nothing written) |
| POST | `/api/p/lesson/ask` | `{taskId, prompt, draft, clientId}` → `{text}` or `{text, degraded: true}`, or `{text, safety: "crisis"\|"block"}` when the safety filter answered without the model (docs/ASSISTANT.md); 403 in K and outside the lesson part; 423 locked; 429 too fast; every refused prompt is still written (`prompt_unanswered`). `{activityId, version, prompt, clientId}` instead of `taskId`: a question about the live activity on the screens (G, A), a conversation of its own per showing; 409 `activity_closed` when that showing is no longer on; 409 `animation` for any prompt while an animation is on the screens (the assistant is off); 409 `answered` once the pupil answered that task (until the next task) or that activity (until it ends). `{taskId \| activityId+version, prompt, clientId, askedAt, undelivered: true}`: a prompt the page could not send, only written (once per `clientId`) → `{logged}`, in any part, also when locked |
| GET | `/api/p/lesson/solution` | → `{solution: {taskId, version, label, index, total, prompt, skillLabel, text}}` while the teacher shows a worked solution, else `{solution: null}`; the first fetch of each showing is the pupil's `solution_view`. The pupil cannot ask for a solution: only the teacher shows one (K, G and A alike) |
| POST | `/api/p/lesson/event` | `{kind: first_keystroke\|copy\|paste, taskId, activityId?, ...}` (`activityId`: the activity's window was open) |
| POST | `/api/p/lesson/telemetry` | `{clicks, keys, focusLoss, hiddenMs, activeMs, idleMs, taskId, view}` |
| GET | `/api/p/lesson/activity` | → the live activity as the pupil may see it (no key before reveal) |
| POST | `/api/p/lesson/activity/respond` | `{activityId, version, response}` → `{ok, mine}`; one answer per pupil and showing: a second one is refused (400), except the "why" under a prediction, once, with the same prediction (`mine.explanation`) |
| POST | `/api/p/lesson/activity/engage` | `{activityId, version, steps, plays, msVisible, predictions, predictionsCorrect}` |

### A test or questionnaire (bodies carry `part`, the form the page shows)

| method | path | body → answer |
|---|---|---|
| GET | `/api/p/test/info` | → `{title, items, minutes, part, section?, form?}` |
| POST | `/api/p/test/start` | `{part}` → `{total, answered, resumed, consent}`; 409 `done` when already finished, 409 on a second active device |
| POST | `/api/p/test/item` | `{part}` → `{done:false, index, total, item}` or `{done:true, answered}` |
| POST | `/api/p/test/answer` | `{part, item_id, raw, jol?, paste_events, blur_seconds, revisions}` → `{ok}`; `raw: "?"` = "I don't know" |
| POST | `/api/p/test/ping` | `{part}` → `{ok, part, changed, closed?}` — the 2-second heartbeat (keeps the one-sitting lock); `changed`: the teacher started another part, the page follows (another test or questionnaire starts in place, without a reload) |

## Staff — header `X-Auth`

| method | path | who | body → answer |
|---|---|---|---|
| POST | `/api/t/login` | — | `{code, password}` → `{token, user}` |
| POST | `/api/t/logout` | any | |
| GET | `/api/t/me` | any | → `{user, can: {write, admin, viewer, metrics, qr}, topics, publicUrl, version}` |
| GET | `/api/t/classes` | any | → classes the person may see, with open and recent sessions, codes count, delayed tests due (only for the school's topics), `topics` (the class's school's topics the person teaches), `testRun` (a new lesson would go to a test run) |
| GET | `/api/t/classes/{cid}/codes` | teacher of the class, viewer, admin | → `{codes: [{code, createdAt}], label, schoolName}` |
| POST | `/api/t/classes/{cid}/codes` | teacher of the class, admin | `{count: 1..60}` → `{codes}` |
| POST | `/api/t/sessions` | teacher (class + subject), admin | `{classId, topic, condition: K\|G\|A, lockdown: browser\|seb\|none}` → the session overview; `condition` is required for a topic with a lesson; `lockdown` defaults to `browser`; 403 when the topic is not one of the class's school (`[[schools]] topics`); 409 when the class has an open session or no codes |
| GET | `/api/t/sessions/{sid}` | as above, viewer | → `{session, parts, pupils, lesson, tests, check}` (`session.run`: the run and its folder); for a closed session `{closed: true, parts, check}` |
| POST | `/api/t/sessions/{sid}/part` | teacher, admin | `{part: null\|"lesson"\|"<FORM>"\|"BANK:<id>", confirm?}` → the overview, or `{needConfirm: true, warning}` (nothing changed) for an early delayed test |
| POST | `/api/t/sessions/{sid}/close` | teacher, admin | → the data check `{ok, report}` |
| POST | `/api/t/sessions/{sid}/unlock` | teacher, admin | `{ids: [<id from guard.locked>]}` or `{all: true}` → `{unlocked, guard}`; audited (`pupils_unlocked`) |
| GET | `/api/t/sessions/{sid}/check` | teacher, viewer, admin | → `{ok, report: {errors, warnings, notes, files}}` |
| GET | `/api/t/sessions/{sid}/library` | | → activity packs of the topic + the school's library |
| POST | `/api/t/sessions/{sid}/task/release` | teacher, admin | `{taskId}` (U1–U8): launch a mandatory task → `{ok, mandatory}`, `{ok, already: true}` the second time (nothing written); 409 unless the lesson part runs; 400 for a task that is not mandatory; audited (`task_released`) |
| POST | `/api/t/sessions/{sid}/solution/show` | teacher, admin | `{taskId}` (a launched U1–U8): the worked solution on every pupil's screen, above the task, until hidden; one at a time (showing another replaces it) → `{ok, solution}`, `{ok, already: true}` for the one shown; 409 unless the lesson part runs or before the task is launched; audited (`solution_shown`) |
| POST | `/api/t/sessions/{sid}/solution/hide` | teacher, admin | hides it; it also goes when the lesson part stops |
| POST | `/api/t/sessions/{sid}/activity/start` | teacher, admin | `{id}` |
| POST | `/api/t/sessions/{sid}/activity/reveal` | teacher, admin | the class's results on the pupils' screens (counts, the correct answer and its explanation, the confidence), never a pupil's text; 400 for an animation (nothing to publish) |
| POST | `/api/t/sessions/{sid}/activity/close` | teacher, admin | |
| POST | `/api/t/sessions/{sid}/activity/create` | teacher, admin | `{definition, start, save}`; `save` keeps it in the school's library |
| GET | `/api/t/sessions/{sid}/metrics` | admin, viewer; teacher if configured | → `{rows, summary}`; the portal does not show it (the metrics are in RUNS and in the export) |
| GET | `/api/t/sessions/{sid}/metrics.csv` | as above | CSV |
| GET | `/api/t/topics/{tid}/lesson` | | → tasks with answers and solutions, activities |
| GET | `/api/t/topics/{tid}/lecture` | | text/plain |
| GET | `/api/t/qr.svg?text=` | | only with `show_qr = true` |

The session overview's `lesson` has `mandatory: [{id, index, label, prompt, skill, released,
order, releasedAt, working, done, skipped}]` (the dashboard's "Mandatory úlohy": launched
or not, and counts), `counts.waiting` and the progress bucket `čaká`.

The session overview has `guard: {mode, locked: [{id, tag, reason, kind, detail, at, locks}],
atGate, quiet, loggedOut, noFullscreen, watched, lockedCount, unlocks}` (`reason`: the
teacher's sentence; `atGate`: tags of pupils unlocked out of full screen who have not
clicked back into it yet) and, in a Safe Exam
Browser session, `sebQuitPassword`.

## Safe Exam Browser — no login

| method | path | answer |
|---|---|---|
| GET | `/seb/{joinCode}.seb` | the session's SEB settings (`application/seb`); 404 unless an open session in SEB mode |
| GET | `/seb/koniec` | the end page; SEB quits when it loads it |

## Admin — header `X-Auth`; the viewer may read

| method | path | body → answer |
|---|---|---|
| GET | `/api/a/overview` | → app, assistant and budget (`assistant.usage`: the counter's rows per month, model and condition, `total`, `thisMonth`, `priceUsd`), schools, classes, users (no hashes), topics |
| GET | `/api/a/sessions` | → all sessions with their data-check result |
| GET | `/api/a/audit?limit=200` | → the audit log |
| GET | `/api/a/runs` | → `{root, runs: [{id, kind: prod\|test, school, classId, folder, startedAt, endedAt, on, sessions}], schools: [{id, name, classes}]}` |
| POST | `/api/a/test-run` | admin only; `{school, classId?, on: true\|false}` → `{run}`; 409 when the school's test run is already on (or off) |
| GET | `/api/a/check` | → `{runs: [{folder, kind, school, ok, errors, warnings, notes}]}` the data check of every run |
| GET | `/api/a/export.zip?run=prod\|all\|<id>` | admin only; ZIP: the run folders as in RUNS plus `_ANALYSIS/` (see OPERATIONS.md); default `prod` |
| POST | `/api/a/withdraw` | admin only; `{code}` → `{files, removedRecords, pupilFiles}` |
| GET | `/api/a/classes/{cid}/consent` | → `{enabled, codes}` |
| POST | `/api/a/classes/{cid}/consent` | admin only; `{enabled, codes: [..] or text}`; 400 lists codes not of the class |
| GET | `/api/a/print/{form}` | the pupils' paper version, without the key |

## Health

`GET /healthz` → `{ok, version, content, db, openSessions, uptimeS}` (no login).

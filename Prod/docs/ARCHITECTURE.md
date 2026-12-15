# Architecture

The production application of the study *Výskum vplyvu generických a adaptívnych
nástrojov umelej inteligencie v školskom prostredí*. It merges every function of the
school kit (`exercise-client/`, `assessment/`, `kit/`, `run-all.sh`) into one web
application. The design follows the answers in
`appMigrationQusetionsAnswerContinutedByAI.txt` and the vision in
`appMigrationMyVision`.

## 1. Context

| who / what | uses the application to |
|---|---|
| **pupil** (no account; a code on a card) | join a class session, give or refuse consent, sit tests and questionnaires, work on the lesson's tasks once the teacher launches them, ask the assistant (G, A) about a task or a live activity, take part in live activities |
| **teacher** (account: teacher code + password) | issue and print codes for own classes, create class sessions, run the parts, launch the mandatory tasks U1–U8 one by one, run live activities, see progress, run the data check (the metrics are computed by the app into RUNS and the export, not shown in the portal) |
| **supervisor** (role `viewer`) | see everything, change nothing |
| **researcher** (role `admin`) | everything above for all schools, plus consent lists, deleting a pupil's data, export, audit, paper tests, the old instruments |
| **language model provider** (external) | answers the assistant's requests (any OpenAI-compatible API; `stub` answers offline) |
| **school network** | reaches the application over HTTPS; optional per-school address allow-list |

## 2. Containers

```
 browser ──HTTPS──▶ proxy (Caddy 2.8)  ──HTTP──▶ app (Python 3.12, waitress)
                    certificates, HSTS,           one process, 48 threads
                    gzip, body limit              │
                                                  ├─ /data/app.db              SQLite (WAL)
                                                  ├─ /data/schools/<XX>/*.jsonl the research record (journal)
                                                  └─ /runs = ./RUNS             one JSON file per pupil and part
 backup (same image) ── every 24 h ──▶ ./backups/zaloha-*.tar.gz (kept 14 days)
```

- **app** is not published on a host port; only the proxy reaches it. It runs as an
  unprivileged user, with a read-only root file system, no capabilities and
  `no-new-privileges`; the only writable places are the `/data` volume and `/runs`
  (the host's `./RUNS`).
- **proxy** terminates TLS with an automatic certificate and forwards
  `X-Forwarded-For`; the app trusts it (waitress `trusted_proxy`) to know the pupil's
  network for the allow-list and the rate limits.
- **backup** takes a consistent copy of the database (SQLite online backup) and the
  logs, and deletes archives older than the retention period (answer 39).

## 3. Components (`app/`)

| module | responsibility |
|---|---|
| `config.py` | the TOML configuration (schools, classes, users, assistant) and secrets from the environment; everything validated at start |
| `content.py` | lessons, activity packs, tests and questionnaires (`testy.py`), the earlier instruments (`bank.py`), topics; validated at start; the content version |
| `store.py` | SQLite: schema with migrations (`PRAGMA user_version`), one connection per thread, WAL |
| `auth.py` | PBKDF2 passwords, tokens, rate limits |
| `web.py` | the WSGI layer: requests, responses, routing, static files, security headers, JSON errors, structured logs |
| `routes.py` | every endpoint and its permission checks; the audit log |
| `sessions.py` | the class session (identity, consent, parts, data check) and the registry of open sessions, rebuilt from the logs at start |
| `lockdown.py` | the screen lock of one class session: what locks a pupil, the 423 refusals, the teacher's unlock (in memory; docs/LOCKDOWN.md) |
| `seb.py` | Safe Exam Browser: the session's `.seb` settings, its Config Key, the proof on every request |
| `assistant.py` | the assistant of G and A: the prompt layers and filters of `content/asistent`, the layered provider, Claude through the `anthropic` SDK (docs/ASSISTANT.md) |
| `assistant_check.py` | `python -m app assistant-check [--live]`: the filters against the red-team set, and the set through the real model (`make redteam`) |
| `lesson.py` | the lesson of one class session in K, G or A (the kit's lesson server, as an object) |
| `testroom.py` | one test or questionnaire inside a class session (the kit's test runner, as an object) |
| `budget.py` | the assistant's monthly and per-pupil limits |
| `runs.py` | RUNS/: the production run of each school and the test runs, the folder of every part, one JSON file per pupil and part (records + measures), rewritten from the journal |
| `exporter.py` | the export ZIP per run, the data check of a run, deleting a pupil's data |
| `service.py` | assembles the above; the salt guard |
| `main.py` | the command line, run inside the container: `serve`, `check-config`, `hash-password`, `rebuild-runs`, `backup`, `backup-loop`, `restore`, `live-check` |
| `core/` | the research core from the repository (below) |

### The research core (`app/core/`)

Copied from the repository: `pedagogy.py`, `peqi_live.py` with `peqi-lexicon.json`,
`privacy.py` with `scrub.py`, `activities.py`, `metrics.py`, `providers.py`, `qr.py`,
`live_check.py` (exercise-client, ai-prompt-monitor) and `linkage.py`, `consent.py`,
`testy.py`, `bank.py`, `scoring.py`, `results.py`, `datacheck.py`, `calibration.py`,
`effort.py`, `integrity.py`, `report.py`, `profiles.py` (assessment).

Two modules carry documented additions, nothing removed:

- `events.py`: a **group-commit writer per file** (`JournalWriter`) instead of one
  process-wide lock, and a `context` of fields appended to every record (school, class,
  topic, app and content version). The standard keys keep their names and order.
- `consent.py`: a third text, scope `session`: one decision per class session, the
  lesson's and the test's lists put together. The `lesson` and `test` texts are
  unchanged (their version hashes are the kit's; a test checks it).

`tests/test_app.py::TestCoreDrift` fails when any other copied module differs from the
repository's, so a fix made in one place cannot be forgotten in the other (D44).

## 4. Data

### The research record (JSON Lines, unchanged formats)

```
/data/schools/<SCHOOL>/events_<session>.jsonl              the lesson (exercise-client format)
/data/schools/<SCHOOL>/odpovede_<session>_<form>.jsonl     a test or questionnaire (runner format)
```

Every record has the kit's fields plus `school`, `classId`, `topicId`, `appVersion`,
`contentVersion` (answers 44, 52). The journal stays the record; RUNS is written from it. The pseudonym is `sha256(salt | canonical code)[:16]`
with the school's salt — the same function as in the kit, so `metrics.py`,
`results.py`, `datacheck.py` and the analysis pipeline read the files as before. Every
line is flushed and fsynced before the request that produced it is answered.

### The application's state (SQLite)

| table | holds |
|---|---|
| `codes` | issued pupil codes per class (no names) |
| `paper_lists`, `paper_consent` | per class: is there a list of signed paper consents, and which codes are on it |
| `sessions`, `parts` | class sessions (class, topic, condition, period, join code, versions) and the parts they ran, with times |
| `consents` | pupils who said yes in a session (a "no" is never stored) |
| `sittings` | who finished which test (one code, one sitting across sessions) |
| `tokens` | staff logins (SHA-256 of the token) |
| `audit` | every staff action, with the address it came from |
| `activities` | the school's own activities (answer 5, 41) |
| `assistant_usage` | the assistant's counter per month, model and condition: model calls (the monthly limit counts these), questions stopped by the filter, failed calls, questions over a limit, Claude's tokens (schema v5; the old monthly totals kept as model `?`) |
| `checks` | the last data check of each session |
| `meta` | the salts' fingerprints (the salt guard) |
| `runs` | the production run of each school (one) and the test runs (one on per school at a time; school or one class), with their folders |
| `part_folders` | the RUNS folder of every part of every class session (named by its first start) |

`sessions.run_id` ties a class session to its run, decided when the teacher starts
it; `sittings`, the period and the delayed-test dates count within a run.

### RUNS (the data per pupil)

```
RUNS/prod_run_<School>_<DD-MM-YYYY>_<HH-MM-SS>/    one per school, from its first lesson
RUNS/test_run_<School>_<DD-MM-YYYY>_<HH-MM-SS>/    one per test run switched on
  CLASS_<label>/INFORMATICS|MATHEMATICS|PHYSICS/
    LESSON_<None|G|A>_…  INTRODUCTION_ASSIGNMENT_…  END_LESSON_ASSIGNMENT_…
    FINAL_ASSIGNMENT_…   QUESTIONNAIRE_…
      <code>.json        the pupil's code and pseudonym, a header (run, school, class,
                         subject, topic, part and its times,
                         condition, period, class session, versions), the measures
                         (lesson: metrics.py; tests: score, calibration, effort,
                         integrity, totals, and for the end and final tests the
                         comparison with the entry test), the items and questionnaire
                         answers, and every raw record of the pupil in that part
      _PART.json         the part, its pupils, class-level records or item statistics,
                         the data check
      _PROMPTS.txt       a lesson: every prompt of every pupil (with consent), also
      _PROMPTS.json      those the assistant never got, with the task, the live PEQI
                         label and what became of it; for reading and manual coding
                         (the .json also with what the pupil saw back)
    CHATS/<code>.txt     one pupil's conversations with the assistant in every lesson
    CHATS/<code>.json    of the class in this run: when and in which lesson (subject,
                         topic, condition), every prompt with the answer the pupil saw,
                         the model's own text where the output filter or A's guard
                         changed it, the safety interventions up front, and around
                         them the tasks, attempts and the solutions the teacher showed
    CHATS/_INDEX.txt     the class at a glance: prompts, replies and interventions
```

Written by a background thread a few seconds after a change, at once when a class
session closes, at start for open sessions, and by `rebuild-runs`. Files are replaced
whole (temporary file + rename).

Nothing in the application ties a code to a name. The class name list for scrubbing
(`roster_file`, optional) is read into memory and never written or shown.

## 5. Flows

**A class session.** The teacher creates it for a class and a topic and starts it
with one button: without AI (K), with the chatbot (G) or with the assistant (A).
The choice is stored with the session and written into every record of the lesson;
the period comes from the class's earlier lessons. The app gives a six-digit join code. The teacher switches the parts
(answer 27): waiting, the entry test, the lesson, the end test, the delayed test, a
questionnaire. While any part other than the lesson runs, the assistant answers no
one (403, logged as a guard violation). Closing the session runs the data check.

**A pupil.** Logs in with the join code and the own code (answer 22); the code is
verified with its check character and must belong to the session's class. Consent is
asked once per session (answer 23). Pupil pages poll the session's state and go to
the page of the current part by themselves. After a restart the page logs in again
with the codes kept in the tab.

**Consent.** Until "yes" nothing about the pupil is written (the logs' gate). On "yes"
the lesson log gets the consent record and the held-back login; every test the pupil
has open gets its consent, start and the answers given so far — the runner's exact
sequence. On withdrawal every record of the pupil in this session is deleted at once
and only the markers stay. With a paper list, a code not on it is never recorded.
The pages ask only the first question: there is no withdraw button during the lesson
(it would invite clicking); a pupil who changes their mind tells the teacher after
it, and the researcher deletes the code's records (`/api/a/withdraw`).

**A test.** Started by the pupil's page when the teacher starts the part. One code,
one sitting: a finished test cannot be sat again, also in a later session; a second
device is refused while the first is active and may take over after two minutes
(a crashed laptop). Answers are checked as the runner checked them; no feedback.

**The lesson.** Exactly the kit's: K refuses the assistant at the server; G sends
history and the text; A sends the system prompt, knowledge state and history, guards
the reply. The worked solution reaches the pupils only when the teacher shows it to
the whole class (`solution_shown`, `solution_view` per pupil, `solution_hidden`); the
pupil has no button for it, in any condition. The scrubbed text
is what is stored and what is sent to the model; only the PEQI label reads the raw
text, in memory. Every prompt is written: `prompt` when the assistant gets it (the
records that follow carry its `promptId`), `prompt_unanswered` with a `reason` when
it does not (K, outside the lesson, empty, too long, unknown task, too soon, locked,
or `offline`: the page keeps a prompt it could not send and delivers it later, once,
by its `clientId`). The metrics read only `prompt`. Every answer is written with the
text the pupil saw (`replyText`): on `assistant_reply` the model's reply after the
output filter and A's guard, with `modelText` when one of them changed it,
`stopReason`, and in A the `hintLevel` and `mastery` it was written for; on
`safety` (input) the crisis or refusal text; on `provider_error` the limit or failure
text. The reply is stored as shown, not
scrubbed: the model only ever got scrubbed text.

**Recovery.** At start the registry loads the open sessions from the database and
replays their logs: tasks completed, knowledge state, the solution on the screens, consent,
test sittings with their answers. Staff tokens survive (database); pupil tokens do
not (memory) — their pages log in again.

**Withdrawal by request** (answer 38). The admin enters the code; every record of the
pupil in every session of the school is deleted, open sessions through their objects,
closed ones in the files; markers stay; the code is not written to the audit log.

## 6. Security

| | |
|---|---|
| authentication | staff: code + password (PBKDF2-SHA256, 600 000 iterations, per-password salt); pupils: join code + personal code with a check character |
| sessions | random 256-bit tokens in request headers (X-Auth, X-Token), never cookies: no cross-site request forgery; staff tokens stored hashed, 12 h |
| authorisation | roles admin / viewer / teacher; teachers limited to their classes and subjects; viewer read-only; checked on every endpoint (tests cover each refusal) |
| brute force | per-address and per-code limits on both logins; the same answer time for unknown and known teacher codes |
| transport | HTTPS only (Caddy, HSTS); the app is not reachable except through the proxy |
| browser | strict CSP (no inline script, no other origin), X-Frame-Options DENY, nosniff, no referrer, COOP |
| input | JSON only, 64 kB body limit, every field bounded and checked |
| secrets | salts and the API key from the environment or files (Docker secrets), never in the config file or the image; the export contains no salt |
| privacy | no names anywhere; scrubbing of names, e-mails, phones, birth numbers before storing and before the model; the teacher never sees prompts or consent choices; the journal keeps pseudonyms; the pupil files in RUNS are named by the pupil's code (the author's decision) |
| cheating | the screen lock (docs/LOCKDOWN.md): leaving the lesson's window, tab or full screen, an extension, a second login or window, or silence locks the pupil until the teacher unlocks; optionally only Safe Exam Browser with this session's Config Key is let in; or, by the teacher's choice, no protection at all |
| integrity of the study | the salt guard refuses a changed salt; the condition the teacher started is in every record of the lesson; content and app versions in every record |
| audit | every staff action with time, person, role, target, address |
| container | non-root, read-only root FS, no capabilities, no-new-privileges, healthcheck |

## 7. Quality attributes

- **Performance** (measured, `tests/load/load.py`, production stack): 100 pupils at
  once, 3 408 requests, 0 errors, p50 14 ms, p95 31 ms, p99 112 ms; the entry test of
  the whole group in 0.5 s. Group commit is what makes this possible: before it, the
  same burst took 10 s.
- **Durability**: every research record is fsynced before the answer; the database is
  in WAL mode with `synchronous=NORMAL`.
- **Availability and recovery**: a restart takes seconds and loses nothing (tested in
  the suite and on the running stack); Docker restarts the container; the proxy
  checks `/healthz`. Every ten minutes a janitor closes class sessions nobody has
  used for `auto_close_hours` (default 10; the data check runs, the audit log says
  "system") and prunes expired logins: a lesson the teacher forgot to close would
  otherwise block its class.
- **Capacity limit**: one process is the design. It is sized for the study (2–3 schools,
  ~100 pupils online). Running more schools means more instances, one per group of
  schools; the data of one school always lives in one instance.
- **Maintainability**: standard library plus one server package; the research core
  is pinned to the repository by the drift test.
- **Testability**: 305 automated scenarios run in about 30 s, also inside the image;
  56 browser steps (`tests/e2e/`), and a load test.
- **Caching**: static files carry an ETag; an unchanged file answers 304 without its
  body (thirty pupils loading the pages on a school line).
- **Time**: the logs and the export are in UTC with an explicit zone; the container
  runs on `Europe/Bratislava` for the dates the application writes in messages.

## 8. Use cases and where they are tested

| use case | endpoint(s) | test |
|---|---|---|
| UC-P1 join a class session | `POST /api/p/login` | `TestPupilLogin` |
| UC-P2 consent: agree, refuse (withdraw later through the teacher: UC-R4) | `/api/p/consent` | `TestConsent` |
| UC-P3 sit a test or questionnaire, continue after a crash | `/api/p/test/*` | `TestTests`, `TestRecovery` |
| UC-P4 work on tasks: one final answer with the pupil's rating (three choices), skip; wait for the teacher's launch | `/api/p/lesson/next,attempt,skip` | `TestLesson`, `test_mandatory.TestWaiting`, `test_final_answer.TestFinalAnswer`, `TestAdaptiveAfterTheAnswer` |
| UC-P5 ask the assistant (locked once the task or the activity is answered); see the solution the teacher shows | `/api/p/lesson/ask,solution` | `TestLesson`, `test_final_answer.TestAssistantLock` |
| UC-P7 ask the assistant about a live activity (G, A) | `/api/p/lesson/ask` with `activityId` | `test_mandatory.TestActivityAssistant` |
| UC-P6 live activities | `/api/p/lesson/pulse,activity,...` | `TestLesson.test_activities_live_and_school_library` |
| UC-T1 log in, see my classes | `/api/t/login`, `/api/t/me`, `/api/t/classes` | `TestStaff` |
| UC-T2 issue and print codes | `/api/t/classes/{cid}/codes` | `TestCodes`, e2e |
| UC-T3 create a class session | `POST /api/t/sessions` | `TestSessions` |
| UC-T4 run the parts; delayed-test warning | `/api/t/sessions/{sid}/part` | `TestSessions.test_t4_warning` |
| UC-T5 activities, quick activity, school library | `/api/t/sessions/{sid}/activity/*,library` | `TestLesson` |
| UC-T9 launch the mandatory tasks (U1–U8) | `/api/t/sessions/{sid}/task/release` | `test_mandatory.TestLaunch`, `TestDashboard`, `TestDataCheck` |
| UC-T6 progress (metrics: API only, not in the portal) | `/api/t/sessions/{sid}`, `/metrics` | `TestLesson.test_metrics_switch` |
| UC-T7 lesson preview and lecture script | `/api/t/topics/{tid}/lesson,lecture` | e2e |
| UC-T8 close, data check | `/api/t/sessions/{sid}/close,check` | `TestAdmin.test_close_runs_the_data_check` |
| UC-T10 unlock a locked pupil (the reason in words; the unlock always holds) | `/api/p/guard`, `/api/t/sessions/{sid}/unlock` | `TestLockdown`, `test_lock_unlock`, e2e `lock.cjs` |
| UC-S1 consent list | `/api/a/classes/{cid}/consent` | `TestConsent.test_paper_list_*` |
| UC-R1 overview of the configuration | `/api/a/overview` | `TestAdmin` |
| UC-R2 all sessions, audit | `/api/a/sessions`, `/api/a/audit` | `TestAdmin` |
| UC-R3 export for the analysis | `/api/a/export.zip` | `TestAdmin.test_export`, `TestRuns.test_export_and_check_per_run` |
| UC-R7 a test run for a school or a class | `/api/a/test-run`, `/api/a/runs` | `TestRuns`, e2e |
| UC-R8 the data per pupil in RUNS | (files) | `TestRuns` |
| UC-R4 delete a pupil's data | `/api/a/withdraw` | `TestAdmin.test_withdraw_by_code_open_and_closed` |
| UC-R5 paper tests | `/api/a/print/{form}` | `TestAdmin` |
| UC-R6 the earlier instruments | part `BANK:<id>` (admin) | `TestSessions.test_part_validation` |
| UC-A1 deploy, back up, restore | `docker compose`, `python -m app backup/restore` | `TestBackup` |
| UC-A2 the model: provider, version, budget, live check | config, `python -m app live-check` | `TestLesson.test_budget_*`, `TestSaltGuard` |

## 9. Decisions

| # | decision | why |
|---|---|---|
| P1 | merge the existing code, do not rewrite it (answer 3) | the experiment and hundreds of checks live in it; a rewrite would re-open defects the kit's tests found |
| P2 | Python standard library + waitress; plain HTML/JS screens (answer 50) | the code is Python and tested; waitress is a production WSGI server with no other dependencies |
| P3 | JSON Lines stay the research record; SQLite holds the state | the analysis reads the logs unchanged (answer 44); SQLite needs no extra server and backs up online |
| P4 | one consent decision per class session, new `session` text | pupils log in once per session (answer 23); the kit's texts and versions are untouched; **the new text needs the ethics board's approval** |
| P5 | pupil tokens in memory only | storing them would write a pseudonym of a pupil who has not agreed |
| P6 | group commit per log file | a class starting a test at once queued behind single fsyncs (10 s); the guarantee "synced before the answer" is kept |
| P7 | the teacher picks the way of teaching (K, G, A) with a button when starting the lesson; no configuration | the author's decision (2026-12-04): the lesson is logged as what the teacher started |
| P8 | the assistant answers only in the lesson part | answer 27: off for the whole session while a test runs |
| P9 | one code, one sitting across sessions (database) | answer 29; recorded only for pupils who agreed |
| P10 | metrics visible to teachers, switchable (API only: the portal shows none) | answer 33 / the vision; the switch serves Appendix E during collection; the author's decision (2026-12-15): the app computes every metric itself (RUNS, export), the teacher's view does not need them |
| P11 | one kind of school; a trial is a test run switched on in the application, its data in `RUNS/test_run_…` | the author's decision (2026-12-04): production is production; a trial is separated by where its data go, not by configuration |
| P12 | the salt guard | the kit's fingerprint check (D42) in central form |
| P13 | polling, not WebSockets | the kit's design (3 s pulse); works through any school proxy; measured cheap |
| P14 | session code + personal code (answer 22) | the vision; a pupil can only join an open session of their own class |
| P15 | the kit's `server_start` record at every start of a lesson's room | the fidelity record knows the provider, model and lesson of every start |
| P16 | forgotten sessions are closed by the janitor | one open session per class is enforced; a forgotten one must not block the class |
| P17 | RUNS is a view written from the journal, not the record | the journal's guarantees (group commit, replay, purge) stay; RUNS can be rebuilt at any time; a lesson keeps the run it started in, so its data are never split |
| P18 | a school's salt is always `SALT_<id>` | one way, no salt in the configuration file |
| P19 | the screen lock is decided on the server (423), its state in memory; the teacher chooses per session: the browser lock or none (Safe Exam Browser stays in the server, the form does not offer it: not used at the school) | a page can be manipulated, a refusal on the server cannot; memory like the tokens (P5); SEB is the only way to block other applications, the browser lock works on any device |
| P20 | G and A get the same safety layer; A adds the adaptive layer, skills, the subject guide and the per-turn state; local input/output filters around every provider; prompts are content | the conditions still differ only in pedagogy; minors need child-safety instructions in both; filters catch the explicit cases without a model call; content = versioned in every record (D57) |

## 10. Not in this application

- **mitmproxy capture** (`ai-prompt-monitor/`): a separate tool (answer 7).
- **the analysis pipeline**: offline, reads the export.
- **coding of open answers**: exported as `coding.csv` for two blind coders (answer 35).
- **school reports**: `report.py` is in the core; reports are produced after collection.

## 11. Open before the collection (not code)

- The `session` consent text and the processing on a central server: the ethics
  board and STU's data protection officer (answers 8, 9).
- The thesis text (chapter 7, Appendices E, F, H) still describes the kit.
- Choose and pin the model version and the provider (answers 12, 13); run
  `python -m app live-check` once with the real model.
- Content per school: SPŠ Fajnorka has I1 and F1, physics as one double lesson
  (decisions.md D54, D55); SPŠ Zochova has no lessons yet (`topics = []`, its teachers see "no topics prepared").
  A topic a school does not have is refused when a session is opened (403).

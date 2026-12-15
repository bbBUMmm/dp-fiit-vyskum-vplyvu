# Výskum AI vo výučbe — the production application

One web application replaces the 30 separate processes of the school kit (9 lesson
servers, 21 test runners, the code issuer, the data check) and the `run-all.sh`
script that started them. Schools, classes and class sessions are data, not ports.
It is deployed with Docker: one application container, an HTTPS proxy, a backup
service.

```
https://vyskumfiiit.sk/
  ├─ "Zadajte kód"            pupils: session code (on the board) + own code (card)
  │     └─ wait ─ entry test ─ lesson (K/G/A) ─ end test ─ delayed test ─ questionnaire
  │        (the teacher switches the parts; every pupil's page follows by itself)
  └─ "Alebo sa prihláste"    teachers, the supervisor (read-only), the researcher
        └─ classes · codes & printed cards · class sessions · live lesson dashboard
           · metrics · data check · consent lists · deletion · export · audit
```

What did not change: the experiment. The pedagogy of condition A (system prompt,
knowledge tracing, output guard), PEQI, the removal of names,
the consent texts, the tests (`content/testy/*.txt`, the only copy), the scoring and
the log formats the analysis reads are the repository's code, copied into
`app/core/` and checked byte for byte against the originals by a test. The answers
that shaped the design are in `../appMigrationQusetionsAnswerContinutedByAI.txt`.

## Run it

One way, the same on this computer and on the server: Docker (here OrbStack or
Docker Desktop). From this folder (`Prod/`):

```bash
make up        # build and start; open http://localhost
make down      # stop; the data stay
make logs      # follow the log
```

What it runs on is two files, both kept out of git:

- `config/config.toml`: schools, classes, people, and which topics each school's
  lessons have (`topics = ["I1", "F1"]` under `[[schools]]`; without the key a
  school gets all topics, `[]` none yet). After a change: `make check`, then `make up`.
  A password is plain text (`password = "…"`) or a hash from `make password`.
- `.env`: the schools' salts, the model, and `SITE_ADDRESS` (`:80` = plain HTTP at
  http://localhost; on the server, its DNS name, and Caddy gets the HTTPS certificate).

The data per pupil appear in `RUNS/`, backups in `backups/`. The database and the
journal are in the Docker volume `vyskum-ai_app-data`; `make down` keeps it.

## Where the data are: RUNS/

```
RUNS/prod_run_<School>_<DD-MM-YYYY>_<HH-MM-SS>/     the school's collection, from its first lesson
RUNS/test_run_<School>_<DD-MM-YYYY>_<HH-MM-SS>/     a test run (Výskum → Prehľad: the switch)
  CLASS_<label>/INFORMATICS|MATHEMATICS|PHYSICS/
    LESSON_<None|G|A>_<date>_<time>/                the lesson (no AI, generative, adaptive)
    INTRODUCTION_ASSIGNMENT_<date>_<time>/          entry test (T1)
    END_LESSON_ASSIGNMENT_<date>_<time>/            test at the end of the lesson
    FINAL_ASSIGNMENT_<date>_<time>/                 delayed final test
    QUESTIONNAIRE_<date>_<time>/                    questionnaire D0, only if a teacher starts it
      GY-K7M4P-Q.json    one pupil, named by their code: every record and every measure
      _PART.json         the part: class, times, versions, class-level records
```

A lesson goes to the run that is on when the teacher starts it. The files are
rewritten a few seconds after anything changes and at once when the lesson closes;
`make runs` writes all of them again from the journal.

## On the server

The same `make up`, with the server's `config/config.toml` and `.env` (`SITE_ADDRESS` =
the DNS name). First-day checklist, updates, backups, restore and incidents:
[docs/OPERATIONS.md](docs/OPERATIONS.md).

## Tests

| what | command | what it proves |
|---|---|---|
| unit and end-to-end API | `make test` (inside the application's image) | 305 scenarios: config validation, logins, roles, codes, sessions, consent (yes, no, withdrawal through the researcher, paper list), tests (order, checks, one code one sitting across sessions, second device, takeover), lessons in K, G and A (what the model receives, guard: the teacher's unlock always holds, the reason in words, the solution the teacher shows, one final answer per task with the pupil's rating, the assistant locked after an answer, adaptive sequence with the smaller step after the answer, scrubbing), budget limits, activities, restart recovery, RUNS (folder names, production and test runs, the switch and its scope, the pupil files of lessons and tests, the end test compared with the entry test, withdrawal, rebuild, export and check per run), deletion, backup and restore, the check-config and rebuild-runs commands, salt guard, forgotten sessions closed, two clicks opening one session, static caching, security headers, concurrency, group commit, drift of the research core |
| real browser | `make e2e` | 56 steps in Chromium, no console errors, against the Docker stack with a throw-away configuration on :18080: a whole block with two pupils (one refuses consent); the screen lock in real full screen (Esc, Alt+Tab, a click outside, another tab: each locks with its reason, the teacher's unlock holds, the work refused during the lock goes through after it, a reload, the network cut, three rounds, unlock all, a test); the teacher's live card keeps the answers and the explanation open; a task answered with one click of a rating, the assistant locked until the next task and after an activity's answer; the teacher shows and hides a worked solution; K without the assistant; pause and return; no consent button on the pupil's pages; reload in the middle of a test; printed cards; the parts from the questionnaire D0, the delayed test switched off; Safe Exam Browser (made through the API); the supervisor read-only; consent lists; deletion; a test run and its files in RUNS |
| load | `make load` | 100 pupils at once through proxy and server, on the same throw-away stack |

Measured on the production stack (Docker, Caddy, waitress) with 100 pupils at once:
3 408 requests, 0 errors, p50 14 ms, p95 31 ms, p99 112 ms; the whole class through
the entry test in 0.5 s. The data check after closing: no errors.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components, data, flows, security,
  quality attributes, the use cases and where each is tested, decisions.
- [docs/API.md](docs/API.md) — every endpoint, who may call it, request and answer.
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — deploy, configure, operate, back up,
  restore, export, delete, incidents.

## Layout

```
app/            the application (standard library + waitress)
  core/         the research core, copied from the repository (see ARCHITECTURE.md)
content/        lessons, activity packs, tests (testy/), banks, lecture scripts, topics.toml
                (now: SPŠ Fajnorka -- I1 Python; F1 circular motion and the Sun's gravitational
                field, one 90-minute double lesson)
static/         pages: start, wait, lesson, test, staff portal; shared design
config/         config.example.toml (config.toml is not in git)
tests/          unit + API tests, e2e/ (browser), load/, stack.sh (the throw-away stack)
Dockerfile, docker-compose.yml, Caddyfile, .env.example, Makefile
```

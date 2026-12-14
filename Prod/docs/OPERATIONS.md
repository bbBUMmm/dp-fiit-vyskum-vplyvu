# Operations

## 1. First deployment

A small Linux server (2 vCPU, 2 GB RAM, 20 GB disk) with Docker and a DNS name
pointing at it (`vyskumfiiit.sk` or a FIIT subdomain). Ports 80 and 443 open.

```bash
git clone <repository> && cd <repository>/Prod
cp .env.example .env
#   SITE_ADDRESS   the DNS name
#   SALT_<SCHOOL>  one per school: python3 -c "import secrets; print(secrets.token_urlsafe(24))"
#   STUDY_*        provider (anthropic), exact model (claude-haiku-5-5), key
cp config/config.example.toml config/config.toml
#   schools, classes, people; per school `topics` = the lessons made from its materials
make password                         # for each person; paste the hash into config.toml
mkdir -p RUNS backups && sudo chown 10001:10001 RUNS backups   # the container's user writes there
make check
make up                               # waits until app, proxy and backup are up
curl https://<SITE_ADDRESS>/healthz
```

Before the first class (once): `make redteam` sends the assistant's red-team set
(docs/ASSISTANT.md) to the real model, the way a lesson does, and grades every reply;
read them. With an OpenAI-compatible model, `docker compose exec app python -m app
live-check` also reports how often A's guard had to step in. Step by step on an
Contabo VPS with a GoDaddy domain: `Deployment.md` in the repository root.

Keep `.env` and `config/config.toml` out of git (`.gitignore` does). Keep a copy of
`.env` in a safe place: **a lost salt cannot be recovered, and a changed salt gives
every pupil a new pseudonym** — the application refuses to start with a salt that
differs from the one it saw first (the salt guard).

## 2. A school day

1. The teacher logs in at the address, opens the class, picks the topic and starts
   the lesson with one button (without AI, with the chatbot, or with the assistant),
   and writes the six-digit code on the board.
2. Pupils open the address on school computers, type the code of the lesson and
   their own code from the card.
3. The teacher starts the parts: entry test → lesson → end test. Pupils' pages
   follow. The panel shows who joined, progress, and the live activities.
   In the lesson the pupils first see "Prebieha vyučovacia hodina" and listen;
   the teacher launches each task U1–U8 with "Spustiť" in the box "Mandatory
   úlohy" when the class should work on it, and it appears on the pupils' pages
   by itself. Leaving the lesson or closing it with a task not launched asks
   first; the data check warns about it.
4. "Ukončiť hodinu" closes the lesson and runs the data check; it must say
   "V poriadku". Cards go back to the teacher.
5. About 21 days later the class's page shows that the delayed test is due; the
   teacher opens a new lesson session for the topic and starts the delayed test.

## 3. Watching it run

- `docker compose logs -f app` — one JSON line per request (route, status, ms; no
  personal data) and per event of the application.
- `/healthz` — the proxy and Docker check it; any monitor can (UptimeRobot,
  a cron with curl) and alert you.
- Admin → Výskum → Prehľad: open sessions; the card **Počítadlo asistenta**: model
  calls all time and this month (against the monthly limit), pupils' questions,
  questions stopped by the filter, failed or over-limit ones, and per month, model
  and condition (G/A) the tokens and an estimated price in USD (the bill itself is
  in the Claude Console).

## 4. Backups and restore

The `backup` service writes `backups/zaloha-YYYYmmdd-HHMMSS.tar.gz` every 24 hours
(the database through SQLite's online backup, and every log) and deletes archives
older than 14 days (answer 39; withdrawn data are gone from backups when those
expire). Copy the folder off the server regularly (to STU storage).

An extra backup now: `make backup`.

Restore (a drill before the collection, and after a disaster):

```bash
docker compose stop app
docker compose run --rm backup python -m app restore /backups/zaloha-<stamp>.tar.gz --force
docker compose start app
```

`--force` moves the current data aside into `data/pred-obnovou-<stamp>/`; nothing is
deleted.

## 5. Updates and the freeze

From the first lesson of the collection to the last delayed test only bug fixes are deployed (answer 52).
Every record carries the app version and the content version, so any change is
visible in the data. Deploy outside school hours:

```bash
git pull
make test && make up
```

A restart takes seconds and loses nothing: open lessons and tests are rebuilt from
the logs, teachers stay logged in, pupils' pages log in again by themselves.

## 6. Data for the analysis

The data per pupil are in `RUNS/` next to `docker-compose.yml`. Each school has one production run, made when its first lesson starts
(`prod_run_<School>_<DD-MM-YYYY>_<HH-MM-SS>`); inside, `CLASS_<label>/<SUBJECT>/` and
one folder per part (`LESSON_<None|G|A>_…`, `INTRODUCTION_ASSIGNMENT_…`,
`END_LESSON_ASSIGNMENT_…`, `FINAL_ASSIGNMENT_…`, `QUESTIONNAIRE_…`) with one
`<code>.json` per pupil (`GY-K7M4P-Q.json`: every record and every measure) and `_PART.json`.

**A trial** (a class trying the application before the collection): Admin → Výskum →
Prehľad → "Testovací beh pre školu": pick the school, optionally one class, switch
it on. Lessons the teacher starts from then on go to `RUNS/test_run_<School>_<date>_<time>`;
a lesson already running stays where it started; tests sat in a test run do not
stop the pupil from sitting them for real. Switch it off when the trial ends.

Admin → Výskum → Behy a export: the list of runs and a ZIP without names — every
production run (the study), every run, or one run: the run's folder as in RUNS, and
`_ANALYSIS/` with the lesson and test logs (unchanged formats), issued codes, consent
lists, the sessions with their parts, times and folders, lesson measures
(`metriky-hodin.csv`), scored tests (`vysledky/`: `scored.csv`, `pupils.csv`,
`coding.csv` for the two blind coders), and the data check.

The files in RUNS are rewritten from the journal in `/data` (the record); after a
restore, or if RUNS was moved: `make runs` (`python -m app rebuild-runs`).

## 7. Consent lists and withdrawals

- When the signed paper consents are back, the admin enters the codes that have
  BOTH signatures (Výskum → Súhlasy). From then on a code not on the list is never
  recorded; its pupil works normally and is told so.
- A withdrawal on screen deletes that session's records at once.
- A withdrawal through the school's contact person (until 30. 6. 2027): Výskum →
  Vymazanie údajov → the code. Every record in every session is deleted; the marker
  stays; the code is not written to the audit log.

## 8. Incidents

| situation | what to do |
|---|---|
| the school's internet fails, or the server is unreachable from the school | tests: paper version (Výskum → Testy na tlač); G and A lessons are excluded by the protocol |
| a pupil's computer crashes | the pupil logs in on another computer with the same codes; the test continues after two minutes |
| a pupil lost the card | the school's paper list has the code; the app cannot know it |
| "soľ školy sa zmenila" at start | restore the original `SALT_<SCHOOL>` in `.env`; never start with a new one |
| the model provider fails | pupils see "Asistent je práve nedostupný"; it is logged; the data check warns when more than 10 % of questions failed |
| the monthly limit is reached | the same message; raise `monthly_limit` in config.toml and restart |
| the app does not start | `docker compose logs app`: the message names the file and the line |

## 9. Security housekeeping

- Passwords at least 10 characters; give each person their own account; remove
  people who leave from `config.toml` and restart (their logins stop working then).
- Rotate the model API key at the provider; update `.env`; restart.
- Never rotate a school's salt during the study.

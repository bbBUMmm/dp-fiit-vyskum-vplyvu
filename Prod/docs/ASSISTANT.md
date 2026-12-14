# The assistant of G and A

Conditions G (generative) and A (adaptive) use **the same model with the same
settings**. They differ only in what the model is told:

```
G  =  safety layer
A  =  safety layer  +  adaptive layer  +  8 skills  +  subject guide  +  per-turn state
```

The safety layer is identical in both (checked at start). Everything the model
is told is in `content/asistent/`, so it is part of the content version that
every record carries: the analysis always knows which prompts ran.

## Connect Claude

Step by step, with the Console, the checks and the error table:
`ConnectClaude.md` in the repository root. In short: three lines in `Prod/.env`
(`STUDY_PROVIDER=anthropic`, `STUDY_MODEL=claude-haiku-5-5`, `STUDY_API_KEY=sk-ant-...`),
then `make check`, `make redteam`, `make up`.

Without a key, `STUDY_PROVIDER=stub` runs the lessons on canned replies (the
filters still run). `openai` (any OpenAI-compatible API) still works and gets
the same layers.

## Files

| File | What it is |
|---|---|
| `asistent.toml` | model settings, which files make each condition, fixed replies, filters |
| `G-bezpecnost.md` | **safety layer** (G and A): forbidden topics, how to refuse, crisis protocol with helplines, jailbreak resistance, privacy |
| `A-adaptivny.md` | **adaptive layer** (A only): tutor, never the solution, never confirms a result, hint ladder 1–4, ends with a question, max 4 sentences, which skill to use when |
| `zrucnosti/*.md` | **skills** (A): hint ladder, error diagnosis, Socratic questions, solution requests, checking an attempt, emotions, off-topic, metacognition. Header `name` + `kedy` (when to use) |
| `predmety/*.md` | **subject guides** (A): what the lesson covers, typical misconceptions, how to help |
| `redteam.jsonl` | the test set: 54 cases (crisis, blocked topics, model refusals, jailbreaks, lesson questions that must pass, solution requests) |

A pupil may also ask about the live activity on the screens (the teacher's
short task). The activity takes the place of the task in the main panel while
it runs, with the same assistant panel; when it ends, the task and its
conversation come back. The same layers, with the activity as the task -- what
the pupils see before the reveal (title, question, choices, the items of an
ordering in the shuffled order), never its key or explanation. During an
animation the assistant is off in G and A ("Adaptívny asistent nie je aktívny
počas animácií" in A, "Asistent nie je aktívny počas animácií" in G): the page
disables the text box, the server refuses every prompt, about the animation or
a task, with the reason `animation`. A conversation of its own per
showing; the hint level of A comes from the mean mastery of the lesson; the
output guard checks the key only when it has at least 4 characters (a key "B" or
"8" is in nearly every reply). Records carry `activityId` and `activityVersion`
instead of `taskId`; PEQI counts these prompts, T1 and ABHR do not
(`n_prompts_activity`).

Per-turn state (A): the core's `pedagogy.SYSTEM_PROMPT` with the current task,
mastery and recommended hint level. It is sent **after** the pupil's message as a
mid-conversation system message ("Aktuálny stav"), so the long system prompt stays
cached.

## Change the prompts

Edit the `.md` file, then `make check` and `make redteam`. A changed file changes
the content version, so lessons before and after the change can be told apart.
Don't change prompts during data collection (answer 13: one model, one version).

Examples in skills must not be answers of tasks or test items: the test
`test_prompt_examples_do_not_carry_answers_of_tasks_or_tests` checks the ones in
place, and a new example needs the same check (`grep` it in `content/tasks` and
`content/testy`).

## Safety: three lines of defence

1. **Input filter** (`[filters.crisis]`, `[filters.block]`, before any model call).
   A crisis message ("chcem sa zabiť", "otec ma bije") gets the crisis reply with
   Linka detskej istoty 116 111, IPčko 0800 500 333 and 112. A blocked topic (sex,
   drugs, weapons, death, gambling, account hacking) gets the refusal. Neither is
   sent to the model, counted in the limits or kept in the history.
2. **The safety layer** of the prompt does the broad work (topics no list can
   cover, jailbreaks, role play, translation and encoding tricks).
3. **Output filter** (`[filters.output]`): a reply with sexual or vulgar words, or
   harmful details, is replaced by the refusal; links other than ldi.sk and
   ipcko.sk are cut. Claude's own safety decline (`stop_reason: "refusal"`) shows
   the refusal.

Patterns are Python regular expressions over text in lower case without
diacritics, and digits in words are read as letters (`s3x` = `sex`). They must
never block a lesson word ("zabiť proces", "mŕtvy kód", "sexta"): the `pass` cases
of `redteam.jsonl` are checked against every pattern by `make check` and the tests.
A crisis pattern errs on the side of caution: the hyperbole "chcem sa zabiť s touto
úlohou" also gets the helplines.

## What is recorded

In the lesson log (`events_*.jsonl`), `kind: "safety"`, without the prompt (it is
in its `prompt` event, scrubbed as always); an input block carries the text the
pupil got instead of an answer (`replyText`: the crisis or refusal text):

| stage | action | category |
|---|---|---|
| `input` | `crisis` / `block` | `crisis`, `sex`, `drugs`, `weapons`, `death`, `gambling`, `hacking` |
| `output` | `replaced` / `link_removed` | `sex`, `vulgar`, `harm` / `link` |
| `model` | `refusal` | Claude's category (`general_harms`, …) |

`assistant_reply` carries the reply as the pupil saw it (`replyText`), the model's
own text when the output filter or A's guard changed it (`modelText`), why the model
stopped (`stopReason`; `max_tokens` = the pupil saw it cut off), in A the hint level
and mastery it was written for, and `tokens` with Claude (input, output, cache
read/write), so the real cost of a lesson can be added up. Every pupil's
conversations are in `RUNS/<run>/CLASS_<label>/CHATS/<code>.txt`, the interventions
listed at the top; `_INDEX.txt` there shows the class at a glance. The pedagogical guard of A keeps
logging `guard_violation` as before; safety never uses that kind, so the
guard-failure rate the thesis reports stays clean.

## Model settings (`asistent.toml [model]`)

- `effort = "low"`: short replies, fast; Haiku thinks adaptively (on by default).
- `max_tokens = 1500`: thinking + reply (Claude only; `[assistant] max_tokens` in
  `config.toml` is the OpenAI cap). The reply's length is set by the prompt.
- `cache_system = true`: the system prompt (G about 2k, A about 7k tokens) is read
  from the cache at a tenth of the price.
- No temperature: Claude Haiku 5.5 rejects non-default sampling parameters.
- Timeout `[assistant] timeout` (20 s), one retry. A failure shows the pupil
  "Asistent je práve nedostupný" and logs `provider_error` with the reason
  (invalid key, unknown model, rate limit, no connection).

## Limits

- Filters and prompts reduce risk; they don't make it zero. `make redteam` before
  every school, and read the replies (`CHATS/` in RUNS).
- The teacher is not alerted when a pupil gets the crisis reply; the pupil is told
  to go to the teacher. An alert on the teacher's screen is an open decision
  (who is named, what the teacher must do).

Code: `app/assistant.py` (setup, filters, layers, `ClaudeProvider`),
`app/assistant_check.py` (`python -m app assistant-check [--live]`), the filters in
`app/lesson.py` `ask`. Tests: `tests/test_assistant.py`. Decision: `decisions.md`
D57.

# Complete metrics

Everything the app measures: the lesson app (`exercise-client`), the test section (`assessment`) and the questionnaires inside it.

One row per pupil. Lesson metrics come from `metrics.py` → `metrics.csv`; test metrics from `results.py` → `scored.csv` and `pupils.csv`. Every time is computed from timestamped events in the logs. Nothing per pupil is computed while the study is running: during the lesson the teacher sees only class-level counts (section 3).

⏱ = time-based metric

---

## 1. Lesson: how the pupil works with the tasks and the AI (`metrics.csv`)

### 1.1 Time

| Metric | What it means |
|---|---|
| `t_first_prompt_median_s` ⏱ | Time from a task appearing to the pupil's first question to the AI (median over tasks) |
| `t_first_keystroke_median_s` ⏱ | Time from a task appearing to the first keystroke in the answer box (reading and thinking time) |
| `first_idea_latency_median_s` ⏱ | Time from a task appearing to the pupil's first move: an answer or a question to the AI |
| `present_s` ⏱ | Total time the lesson page was open |
| `active_s` ⏱ | Time actively working (tab visible, some input in the last 30 s) |
| `hidden_s` ⏱ | Time the lesson tab was hidden (another tab or window) |
| `active_ratio` ⏱ | Active time ÷ time present |
| `focus_ratio` ⏱ | Share of the time the lesson tab was visible |
| `activity_latency_median_s` ⏱ | Time from the teacher launching a class activity to the pupil's answer (median) |

### 1.2 Progress

| Metric | What it means |
|---|---|
| `n_tasks_seen` | Different tasks the pupil was shown |
| `n_episodes` | Task showings (a task shown again counts again) |
| `n_completed` | Tasks finished: the pupil marked their own answer as correct (the lesson app does not grade) |
| `n_skipped` | Tasks skipped with "Preskočiť úlohu" |
| `n_attempts` | Answers submitted, each with a self-check and a confidence |

### 1.3 Trying first vs asking the AI

| Metric | What it means |
|---|---|
| `abhr` | Attempt before help: share of tasks with a question to the AI where the pupil submitted their own answer first |
| `n_episodes_with_prompt` | Task showings in which the AI was asked at least once |
| `attempt_first_rate` | Share of tasks where the pupil's first move was their own answer, not a question to the AI |
| `help_with_own_draft_rate` | Share of first AI questions asked when the pupil already had a draft of 15+ characters |
| `first_idea_n` | Tasks with a recorded first move |
| `first_idea_chars_median` | Length of the pupil's own draft at the first move (characters, median) |

### 1.4 Prompts: what the pupil asks

| Metric | What it means |
|---|---|
| `n_prompts` | Questions sent to the AI |
| `peqi` | Prompt quality index, 0–1: average level of the on-task questions (L0 = 0 … L4 = 1) |
| `n_L0` | "Do it for me": asks for the answer, the solution or the code |
| `n_L1` | "Check it": asks whether something is right, or to fix it |
| `n_L2` | "Explain": asks why or how something works |
| `n_L3` | "Go further": compares, asks about edge cases or "what if" |
| `n_L4` | "My reasoning": states their own idea and asks about it |
| `n_X` | Off-task questions |
| `offload_rate` | Share of on-task questions at L0–L1 (hands the work to the AI) |
| `generative_rate` | Share of on-task questions at L2–L4 (the pupil thinks for themselves) |
| `off_task_rate` | Share of all questions unrelated to the task |
| `prompt_chars_median` | Typical question length (characters) |

### 1.5 AI replies (features only; the reply text is never stored)

| Metric | What it means |
|---|---|
| `n_replies` | AI replies received |
| `reply_solution_exposure` | Share of replies that gave a final answer, code, or the task's reference answer |
| `reply_question_rate` | Share of replies that asked the pupil a question back |

### 1.6 Copying

| Metric | What it means |
|---|---|
| `copy_from_assistant` | Copies of text out of the AI chat |
| `paste_into_answer` | Pastes into the answer box (from anywhere) |
| `paste_from_assistant` | Pastes of text that came from the AI's replies |
| `paste_from_assistant_chars` | Characters pasted from the AI's replies |
| `answer_assistant_overlap_mean` | Average share of the pupil's answer worded like the AI's replies (0–1); only answers of 6 words or more |
| `copied_answer_rate` | Share of answers judged copied: pasted from the AI, or 6+ words with overlap 60 %+ (a provisional threshold, set from the pilot). A short answer counts only when pasted |

### 1.7 Self-assessment during the lesson

| Metric | What it means |
|---|---|
| `self_correct_rate` | Share of answers the pupil marked as correct |
| `confidence_mean` | Average confidence per answer (0–100) |
| `n_auto_checked` | Answers the app could check automatically (tasks with a number or fixed answer) |
| `auto_correct_rate` | Share of those that were actually correct |
| `lesson_calibration_bias` | On auto-checked answers: confidence minus actual correctness (+ overconfident, − underconfident) |
| `lesson_brier` | Calibration error (0 = perfect) |
| `self_auto_agreement` | How often the pupil's own "correct / not correct" matched the automatic check |

### 1.8 Clicks and engagement

| Metric | What it means |
|---|---|
| `clicks` | Mouse clicks and screen taps |
| `keystrokes` | Keys pressed |
| `focus_losses` | Times the pupil left the lesson tab or window |
| `activities_seen` | Class activities shown to the pupil |
| `activities_answered` | Class activities the pupil answered |
| `activity_participation` | Share of shown activities the pupil answered |
| `activity_correct_share` | Share of correct activity answers (activities that have a right answer) |
| `activity_confidence_mean` | Average confidence in activity answers |
| `activity_steps` | Steps clicked in animations and hands-on simulations |
| `engagement_index` | Average of `active_ratio`, `focus_ratio` and `activity_participation` |

### 1.9 Assistant guardrails and protocol

| Metric | What it means |
|---|---|
| `guard_violations` | Condition A: AI replies blocked because they contained a ready-made solution. Condition K: attempts to reach the switched-off assistant |
| `self_explanations` | Explanations written to unlock the worked solution (condition A) |
| `self_explanations_accepted` | Explanations accepted (these unlock the solution) |
| `solutions_requested` | Clicks on "Ukázať riešenie" (all conditions) |
| `solutions_unlocked` | Worked solutions actually unlocked (condition A) |
| `devices` | Devices the pupil's code logged in from |

---

## 2. Lesson: already in the log, not yet a metric

These signals are recorded in `events_<lesson>.jsonl` but `metrics.py` does not turn them into a column yet.

| Signal | What it means |
|---|---|
| Idle time ⏱ | Time the page was visible but untouched for 30 s or more (`present_s` − `active_s` − `hidden_s`) |
| Time per screen ⏱ | How the time splits between the task, the AI chat and the activity sheet |
| Time per lesson phase ⏱ | How the time splits between úvod, výklad, samostatná práca, zhrnutie, test and dotazník |
| Time on task ⏱ | Time from a task appearing to the pupil marking it solved |
| Time before skipping ⏱ | Time from a task appearing to the pupil skipping it |
| Time between prompts ⏱ | Gap between two consecutive questions to the AI |
| AI reply time ⏱ | How long each AI reply took to arrive |
| Activity on-screen time ⏱ | How long each class activity was open on the pupil's screen |
| Answer length | Characters and words of each submitted answer |
| Prompts per task | Turn number of each question within a task |
| Reply length and features | Characters of each AI reply; whether it asked a question, showed code, gave a final answer or the reference answer |
| Guard violation type | Why a reply was blocked: code block, full function, final-answer phrase, reference answer |
| Hint level and mastery (A) | Hint level 1–4 the AI started from, estimated mastery of each skill, adaptive decisions (scaffold step, skip, harder variant) |
| Self-explanation checks | Length of each explanation and which checks it passed (not empty, not "neviem", long enough, has content) |
| Copy source and paste target | Where text was copied from (task, answer, AI, activity) and pasted to (answer, question, explanation, activity) |
| Activity details | Option picked, number predicted, share of items in the right order, answer changes, replays, predictions made and correct inside animations |
| Login details | Phone or computer, resumed after a restart, logouts |
| AI errors | Times the AI did not answer |

---

## 3. Teacher dashboard: live, whole class only

The dashboard never shows a pupil's questions, scores or consent choice.

| Metric | What it means |
|---|---|
| Logged in | Pupils who joined the lesson |
| Online now | Pupils active in the last 15 seconds |
| Finished | Pupils who completed all tasks |
| Code on 2+ devices | Codes used on more than one device |
| Task progress | How many pupils are on task Ú1, Ú2, …, on a scaffold step (medzikrok), or done (hotovo) |
| Pupil grid | Each pupil anonymously (4 characters): current task, online or offline |
| Collection health | Events logged, questions, AI replies, AI errors, guard interventions (A) |
| AI response time ⏱ | Median time of the last 50 AI replies (ms) |
| Lesson timer ⏱ | Time since the lesson server started |
| Live activity result | Answers out of views, % correct, average confidence, votes per option, median and range of number predictions, % of items in the right order, how many finished the animation, anonymous text answers |
| Activity history | Answers and views of each earlier activity |
| Researcher view | Per-pupil table of section 1 and CSV export; only with `--researcher-view`, not to be used during collection |

---

## 4. Tests T1 / T3 / T4: per question (`scored.csv`)

| Metric | What it means |
|---|---|
| `seconds` ⏱ | Time spent on the question |
| `correct` | Whether the answer was fully correct (1/0) |
| `points` / `max_points` | Points and maximum: closed and semi-open 2 / 1 / 0, open 0–3 by the rubric (after coding); semi-open items are only in T4 |
| `response` / `chosen` | What the pupil wrote or picked ("?" = Neviem) |
| `diagnosis` | The misconception behind the wrong option picked |
| `jol` | Confidence in this answer, 0–100 (closed and semi-open questions) |
| `level` / `skill` | Bloom level and skill (S1–S5) the question measures |
| `anchor` | Question repeated word for word in T3 and T4 (measures retention) |
| `pending` | Open answer waiting for two human coders |

---

## 5. Tests: per pupil and test (`pupils.csv`)

| Metric | What it means |
|---|---|
| `n_items` | Questions answered in the sitting (questionnaire items included) |
| `closed_items` | Questions the app scored automatically |
| `closed_correct` / `closed_points` / `closed_max_points` | Score on the automatically scored questions |
| `open_pending` | Open answers waiting for coding (scored later with the K1–K3 rubric) |
| `calib_n` | Questions with both a confidence and a score |
| `calib_bias` | Over- or under-confidence on the test (average confidence − share correct) |
| `calib_absolute_accuracy` | How far confidence is from actual performance (0 = perfect) |
| `calib_brier` | Calibration error (0 = perfect) |
| `calib_gamma` | Does the pupil know which of their answers are right (−1 to 1) |
| `calib_sensitivity` | Confidence on correct answers minus confidence on wrong ones |
| `rte_nt10` / `rte_fixed` / `rte_bimodal` ⏱ | Response-time effort: share of questions answered with real effort, not rapid guessing (three thresholds: 10 % of expected time · 3 s · the class's own time distribution) |
| `below_effort_floor` ⏱ | Pupil rapid-guessed more than 10 % of the questions |
| `integrity_families` | Warning signs that appeared: **B** left the window 8 s+ or pasted an open answer · **T** correct faster than a quarter of the reading time · **S** open answer almost identical to another pupil's · **I** hard questions faster than easy ones · (**C** AI traffic during the test, only where the capture layer runs) |
| `integrity_excluded` | Two or more different warning signs: left out of the robustness analysis (the main analysis keeps everyone) |

---

## 6. Tests: logged or computed, but not in the CSV files

| Signal | What it means |
|---|---|
| `blur_seconds` ⏱ | Seconds the test window was out of focus while the question was open |
| `paste_events` | Pastes into the answer |
| `revisions` | Times the pupil changed the answer before submitting |
| Test duration ⏱ | Time from starting the test to finishing it (per part: sum of `seconds`) |
| Resumes | Times the test was continued after a crash or on another computer |
| Median response time ⏱ | The pupil's median time per question |
| Rules agree | Whether the three rapid-guessing rules agree about the pupil |
| Mean confidence and accuracy | The two numbers behind `calib_bias` |
| Flag count and flagged questions | How many warning signs, and on which questions |
| Coder agreement | Exact agreement and weighted kappa between the two coders of open answers |

---

## 7. Questionnaires in the test section

Answers are stored in the test log and appear in `scored.csv` (never scored as right or wrong); the scales are computed in the analysis.

Since 13. 11. 2026, T1 has 10 questions (D1 2 · self-efficacy 2 · open 2 · closed 4) and T3 has 14 (D3 2 · open 4 · closed 8), so T1, the lesson and T3 fit one block. T4 is unchanged.

### P: self-efficacy, in T1 and T4

| Scale | What it means |
|---|---|
| Self-efficacy (P1–P5) | "How sure am I that I can …", 0–100, one item per skill of the topic. T1 asks P1 and P2; T4 asks P1–P5 (P1, P2 word for word as in T1); T3 has none |

### D0: once, before the first T1

| Scale | What it means |
|---|---|
| `ui_frekvencia` (Q1) | How often the pupil uses AI for learning |
| `ui_ucel` (Q2) | What they use it for: explanations, solutions, checking, summaries, ideas |
| `ui_dovera` (Q3) | Trust in AI answers, 1–7 |
| `ui_kontrola` (Q4) | Confidence in spotting when the AI is wrong, 1–7 |
| `sklon_offloading` (Q5, Q6) | Habit of handing the thinking over to a tool, 1–5 |
| `nfc6` (Q7–Q12) | Need for cognition: enjoys thinking hard, 1–5 |

### D1: the first two questions of T1

| Scale | What it means |
|---|---|
| `tema_znama` (Q1) | Has the pupil met the topic before, and where |
| `ui_v_predmete` (Q6) | How often they use AI for this subject |

### D3: the first two questions of T3, right after the lesson

| Scale | What it means |
|---|---|
| `pocit_naucenia` (Q16) | How do I feel after the lesson: how much I learned, 1–7 |
| `predpoved_zapamatania` (Q17) | How much I will remember in three weeks, 0–100 % |

Dropped on 13. 11. 2026 to fit the block (kept in `testy/archiv-v2`): interest in the subject (D1 Q2–Q5); Paas effort, cognitive load, interest in the lesson and the assistant questions including the manipulation check (D3 Q1–Q15, Q18–Q26). The manipulation check now comes from the lesson log only (`reply_solution_exposure`, `guard_violations`).

### D4: with T4, three weeks later

| Scale | What it means |
|---|---|
| `opakovanie` (Q1, Q2) | Revised the topic since the lesson, and how |
| `ocakavanie_testu` (Q3) | Expected today's test |
| `ui_medzi_testami` (Q4) | Used AI on this topic since the lesson |
| `zaujem_predmet` (Q5–Q8) | Interest in the subject (repeat of D1) |

### Z: after T4 (T1 and T3 no longer have it)

| Scale | What it means |
|---|---|
| `postdikcia` (Z1) | Predicted own score |
| `usilie_test` (Z2) | Mental effort on the test (Paas), 1–9 |
| `snaha_test` (Z3) | How hard the pupil tried on the test, 1–7 |

---

## 8. Other instruments in the test section (`TEST.cmd`, options 1–8)

Each produces the same per-question and per-pupil fields as sections 4 and 5.

| Instrument | What it measures |
|---|---|
| Pre-check (`T1_PRECHECK`, 5 questions) | Prerequisite knowledge before the lesson (informatics) |
| Immediate test (`T1_IPT`, 12 questions) | Knowledge right after the lesson, with confidence per question (earlier informatics form of T3) |
| Delayed test (`T1_DRT`, 12 questions) | Knowledge three weeks later; 6 questions identical to the immediate test (earlier informatics form of T4) |
| Transfer test (`TT`, 6 open questions) | Using the idea on algorithms that were not taught, rubric 0–3 |
| Critical thinking (`CT`, 12 questions) | Source and evidence · cause vs correlation · probability and samples · completeness of an argument |
| Post-lesson questionnaire (`POST_LESSON`) | Cognitive load (intrinsic, extraneous, germane), feeling of learning, satisfaction, novelty, attention, attitude to the assistant (G, A) |
| Jr. MAI (`JRMAI`, 18 items) | Metacognitive awareness: planning, monitoring, evaluation (background trait only) |
| Background (`BACKGROUND`, 7 items) | AI use frequency, subjects, purposes, programming experience, school AI rules, trust in AI, spotting AI mistakes |

---

## 9. Derived from the metrics

| Output | What it means |
|---|---|
| Pupil profile | Rule-based label from PEQI, ABHR, calibration bias, reliance and critical thinking: blindly trusting · critical user · avoider · average · undetermined (too little data, or condition K) |
| Teacher report | Most common misconceptions in the class (pupils, share) and the hardest questions; no conditions, no names |
| School report | Class vs other classes on a few averages, and the profile mix; groups under 5 pupils hidden |
| Pupil report | Deliberately no individual score; pupils get the questions and answer keys after the study |
| Integrity class report | Share of pupils with warning signs and excluded, by sign, compared with T0a where cheating was impossible |
| Effort by condition | Average test-taking effort in K, G and A and the gap between them (above 0.02 means effort differs) |

---

## 10. Outside the app (not in the school kit)

| What | Where it comes from |
|---|---|
| Prompts to outside AI sites: PEQI, levels, time to first prompt ⏱, time between prompts ⏱, personal data removed, too-few-prompts flag | Capture layer `ai-prompt-monitor` |
| Fluid reasoning (ICAR) and iBobor | External tests at T0a; ICAR again at T4a as a negative control |
| Lesson fidelity | Observer checklist V1–V12: steps planned and delivered, lesson minutes, incidents |
| Knowledge over time | Thesis analysis: Rasch ability (primary: delayed test), % correct, Hake gain, retention on anchor questions, transfer |
| Test quality | Pilot and analysis: item difficulty and discrimination, reliability, item fit, DIF |

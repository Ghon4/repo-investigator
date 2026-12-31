# repo-investigator

Takes a defect, proves it on the real repository, and lands the pull request that fixes it under my name.

**What it does today, and what backs that up.** Hand it a defect with a reproduction, and it proves the thing end to end on two trees: the reproduction exits 255 on the pinned commit and 0 on the tree with the fix, and the result is packaged as a branch, a commit, a pull request body and a case page. Four real defects prove on every push in CI, and the numbers are in [bench/report.md](bench/report.md) rather than in a claim. The work itself landed as thirty-eight pull requests on this repository; the last thirteen, #26 to #38, are the ones built one unit at a time, each green on `test` and `dart-suite` before it merged.

One of them went outside my own repositories: [very_good_cli #1858](https://github.com/VeryGoodOpenSource/very_good_cli/pull/1858), "report pubspec.lock entries that cannot be parsed instead of skipping them", merged by a maintainer on 14 December. The same repository carries [issue #1904](https://github.com/VeryGoodOpenSource/very_good_cli/issues/1904), open, with [this reproduction](https://github.com/Ghon4/very_good_cli/actions/runs/52733864518) behind it: 66.67% reported against 50.00% expected, and the excluded file still in `coverage/lcov.info`.

**What it cannot do yet.** Find a defect nobody pointed at. The bench has three cases that hand it only a commit and the files the fix touched, and it finds 0 of 3. The file holding each defect was read, with the modules that call it, and it still did not name the defect. So the tool is a proving machine, not a detector, and the difference is the whole distance between what it does and what I wanted it to do. That is stated in [bench/report.md](bench/report.md) too, not only here.

The case study, with the numbers and the limit on one page, is [Repo investigator](https://ghon4.github.io/ai-projects/work/repo-investigator/). The order everything else follows is in [docs/plan.md](docs/plan.md).

## Running it

```
uv sync
export GEMINI_API_KEY=...        # free tier, the main model
export GITHUB_TOKEN=...          # read token; without one the API allows 60 calls an hour
uv run investigate Ghon4/document-chat-rag
```

A run writes one folder under `runs/<owner>--<repo>--<time>/`:

| File | What it holds |
| --- | --- |
| `run.json` | the pinned commit, each stage's status and checks, the budget |
| `stages/s0/repo.json` | licence, CLA, CI, runtimes, test command, language mix, the style reference |
| `stages/s1/static.json` | the file tree, module graph, symbols, entry points, test-to-code map |
| `stages/s1/map.json` | the same, plus the reading pass and a fingerprint of the decisions |
| `stages/s1/map.md` | the page to read in two minutes |
| `stages/s7/package.json` | the branch, the subject, the diff, the proof and the case path |
| `case/<run-id>/index.md` | the case page written into the repository, and the run it came from |
| `case/<run-id>/run.json` | that run's stages, checks, branch, subject, budget and model calls |
| `model_calls.jsonl` | every model call: prompt, answer, tokens, latency, request hash |

`uv run investigate <repo> --replay <run-id>` runs the same stages again with the answers served from that log. The decisions fingerprint has to come out identical, and it does.

A commit that has been mapped before keeps its answers: a second run for the same commit reuses them, so an approved map does not change under you. `--fresh` asks the model again on purpose.

## What it refuses to do

- Run on a repo that is not in [allowlist.txt](allowlist.txt). Adding one is a commit, not a flag.
- Run repo code on the machine. Local runs do intake and mapping, which never execute the repository; the suite runs in the CI job container.
- Continue past a repo that is archived, over the 120 MB cap, under a licence that is not permissive, or that wants a CLA or DCO signature.
- Spend past 40 model calls or 250k input tokens in a run.
- Open a pull request anywhere except my own repositories, and only from a run that proved its defect first.

## Where it is

Stages, all of them built and running:

| Stage | What it does | Proved by |
| --- | --- | --- |
| s0 intake | licence, CLA, CI, runtimes, the test command, the baseline | the four runs below |
| s1 map | file tree, modules, symbols, entry points, the reading pass | three of my repos mapped, and a replay that lands on the same decisions |
| s2 pick | issue triage and the defect bar as code, every rejection carrying its reason | the defect bar's own tests |
| s3 prove | a reproduction, run on the pinned commit and on the tree that fixed it | exit 255 against exit 0, four times |
| s4 red | the reproduction as a test in the repo's own framework | 1 failed, 0 errors, before the fix |
| s5 fix | the smallest change that turns it green, inside 40 lines and 3 files | 3, 4, 20 and 30 changed lines |
| s6 green | the full suite after the fix, compared with the baseline | clean, no new failures |
| s7 package | branch, commit message, pull request body and case file page | four sections, in the repo's own style, with the prefix the change earns |
| s8 learn | the case folder written into the repository, the run log, the index and the metrics | [case/](case/) on this repo, three runs and counting |

The four runs CI proves on every push, each with its own fixtures:

- mal-ledger at `55f85dd`: the restated per-day table lists authorisations booked after the day it describes. Fixed with 3 lines in one file.
- mal-ledger at `1ca271b`: after capitalisation, Day 6 reports the six-day credit as if it were that day's interest. Fixed with 4 lines in one file.
- document-chat-rag at `13d1641`: importing the package imports the whole app, so every agent tool-server process pays for FastAPI, LangGraph and Sentry. Fixed with 20 lines in two files.
- mal-ledger at `8089980`: `available` on a past day subtracts only the holds that are active right now, so every past day reports available equal to its closing balance. Fixed with 30 lines in one file. This is the one the tool opened and merged as [mal-ledger #4](https://github.com/Ghon4/mal-ledger/pull/4).

The case files are in [case/](case/), one folder per run, with an index and a metrics file the learn stage keeps. They are public because the artifacts are the argument: a page per run with the reproduction, the red output, the diff and the pull request. The metrics file counts the runs whose case files are here (three, none published from here); the scoreboard below is counted from the pull requests themselves. A false-positive ledger is defined in the learner and nothing writes it yet.

The eval bench is built: four supplied cases it proves, three rediscovery cases it misses, in [bench/](bench/). What is not built: unattended mode on someone else's repository, which is what M3 and M4 are for.

Milestones: M1 proved. M2 proved, at two merged defects ([#2](https://github.com/Ghon4/mal-ledger/pull/2) and [#4](https://github.com/Ghon4/mal-ledger/pull/4)); the third, the import-cost defect on document-chat-rag, was dropped by my decision on 30 December and that repository is out as a target entirely. M3 in progress, on VeryGoodOpenSource/very_good_cli: it is the only upstream on the allowlist under the size cap the tool enforces, so the other two are excluded until that changes. M4 not started.

Scoreboard, from the first real run onward:

| Opened | Merged | Closed as invalid |
| --- | --- | --- |
| 3 | 2 | 1 |

- [mal-ledger #2](https://github.com/Ghon4/mal-ledger/pull/2): merged. The restated per-day table listed authorisations booked after the day it described.
- [mal-ledger #3](https://github.com/Ghon4/mal-ledger/pull/3): closed as invalid. Its fix was already on `main`, so the pull request had nothing to land; the tool now checks for that before it opens anything.
- [mal-ledger #4](https://github.com/Ghon4/mal-ledger/pull/4): merged, and opened by the tool itself. `available` on a past day ignored the holds that were open then.

Every pull request above is on my own repositories. None has gone to someone else's yet, which is what M3 and M4 are for.

The eleven decisions behind it, each with who made it and why, are on the project's Q&A page.

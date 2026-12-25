# repo-investigator

An agent that reads a GitHub repository, works out how it is put together, picks one defect it can prove is real, writes the test that fails because of it, fixes it, runs the suite, and packages the pull request that goes up under my name.

**Status: the loop runs end to end on real defects.** From one command it maps a repository, picks a defect, proves it on two trees, writes the test that fails because of it, fixes it, compares the suite, and packages the result as a branch, a commit, a pull request body and a case file page. CI runs the whole loop on three real defects on every push, with every number asserted, and 146 tests cover the tool itself.

Not built yet: the learn stage that writes the case file to disk, so there are no case files in this repository; and the publish path has never opened a pull request on its own, so every pull request so far was opened by hand. The order everything else follows is in [docs/plan.md](docs/plan.md).

Why it exists: it is the loop I already run by hand on other people's repos, turned into a tool I actually use. It is done when at least three of its pull requests are merged in repos I do not own.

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
| s0 intake | licence, CLA, CI, runtimes, the test command, the baseline | the three runs below |
| s1 map | file tree, modules, symbols, entry points, the reading pass | three of my repos mapped, and a replay that lands on the same decisions |
| s2 pick | issue triage and the defect bar as code, every rejection carrying its reason | the defect bar's own tests |
| s3 prove | a reproduction, run on the pinned commit and on the tree that fixed it | exit 255 against exit 0, three times |
| s4 red | the reproduction as a test in the repo's own framework | 1 failed, 0 errors, before the fix |
| s5 fix | the smallest change that turns it green, inside 40 lines and 3 files | 3, 4 and 20 changed lines |
| s6 green | the full suite after the fix, compared with the baseline | clean, no new failures |
| s7 package | branch, commit message, pull request body and case file page | four sections, in the repo's own style |

The three runs CI proves on every push, each with its own fixtures:

- mal-ledger at `55f85dd`: the restated per-day table lists authorisations booked after the day it describes. Fixed with 3 lines in one file.
- mal-ledger at `1ca271b`: after capitalisation, Day 6 reports the six-day credit as if it were that day's interest. Fixed with 4 lines in one file.
- document-chat-rag at `13d1641`: importing the package imports the whole app, so every agent tool-server process pays for FastAPI, LangGraph and Sentry. Fixed with 20 lines in two files.

What is not built: the learn stage (case file on disk, run log, metrics, false-positive ledger), the eval bench, and the publish path run live.

Milestones: M1 proved. M2 in progress, with the proving half done and the merge half not: three defects are proved end to end, none is merged. M3 and M4 not started.

Scoreboard, from the first real run onward:

| Opened | Merged | Closed as invalid |
| --- | --- | --- |
| 2 | 0 | 0 |

The two opened are [mal-ledger #2](https://github.com/Ghon4/mal-ledger/pull/2) and [mal-ledger #3](https://github.com/Ghon4/mal-ledger/pull/3). Both are open and neither has been reviewed.

The eleven decisions behind it, each with who made it and why, are on the project's Q&A page.

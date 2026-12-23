# repo-investigator

An agent that reads a GitHub repository, works out how it is put together, picks one defect it can prove is real, writes the test that fails because of it, fixes it, runs the suite, and opens the pull request under my name.

**Status: milestone 1.** Intake and the map are built and running on real repositories. Picking a defect, proving it, the red/green loop and the pull request come next, in the order [docs/plan.md](docs/plan.md) sets out. The whole loop, every part, every decision and every risk is in that plan.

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

## Where it is

- M1: P1 run harness, P2 intake, P3 static map, P4 reading pass. Proof: three of my repos mapped, and a replayed run that lands on the same decisions.
- M2: in progress. The candidate finder is in: issue triage, a one-page hypothesis per candidate, and the defect bar as code, with every rejection carrying its reason. The Dart adapter is in: `lib/` and `package:` imports, classes, mixins, enums, methods and top-level functions, `dart analyze --format json` when the package's dependencies are resolved, and `dart test --reporter=json` / `flutter test --machine` counted from the event stream. Next: candidate finder, reproducer, red/green runner, fixer, case files.
- M3: packager, eval bench, budget and kill switch.
- M4: unattended runs on the allowlist.

Scoreboard, from the first real run onward:

| Opened | Merged | Closed as invalid |
| --- | --- | --- |
| 0 | 0 | 0 |

The eleven decisions behind it, each with who made it and why, are on the project's Q&A page.

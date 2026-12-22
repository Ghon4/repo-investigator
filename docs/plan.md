# Plan: repo-investigator

A tool that reads a GitHub repository, works out how it is put together, picks one defect it can prove is real, writes the test that fails because of it, fixes it, runs the suite, and opens the pull request under my name.

Status: planning. There is no code in this repo yet, on purpose. Nothing gets built until every part below is accounted for and the open questions are answered on the project's Q&A page.

## 1. Why this exists

I already run this loop by hand on other people's repos most weeks: read the code, find something broken, prove it, patch it, open a pull request, answer the review. It is the most convincing thing on my profile, because it ends in merged code with my name on it, in someone else's codebase, that a maintainer looked at and accepted.

This project turns that loop into a tool I actually use. The measure of it is not a demo video. The measure is how many of its pull requests get merged.

**Done means:** at least three merged pull requests in repos I do not own, five fixes merged in my own repos, and a case file for every run that anyone can open and check. Anything short of that is a prototype with a nice README.

## 2. The loop

Eight stages, in the order they run. Every stage writes its result to a run folder, so a failed run is still evidence and a run can be resumed or replayed.

### S0 Intake

**In:** an `owner/repo`, or a run list.
**Does:** clones the repo at a pinned commit. Reads licence, contributing guide, code of conduct, CI config, the declared runtimes, the test command, the issue labels in use, and the last 50 commit subjects and 20 merged PR descriptions (both are used later as a style reference). Detects whether a test suite exists and how to run it.
**Out:** `repo.json` with the pinned SHA, the test command, the language mix, the licence, the CLA or DCO requirement, and the contribution rules.
**Done when:** the suite runs and reports a baseline (pass, fail, skip counts) on the pinned commit.
**If it fails:** no test suite, no permissive licence, archived repo, a CLA that needs my signature, or a repo over the size cap stops the run at S0 with the reason written down. A repo with no suite is not a target in v1: without tests there is nothing to prove a defect against.

### S1 Map

**In:** the pinned clone.
**Does:** two passes. A static pass builds the file tree, the module graph, an index of classes and functions, the entry points, and a test-to-code map, using Python's own `ast` module. The parser sits behind a small language interface so a second language can be added later, but only Python ships in this plan. A reading pass sends the highest-centrality files to the model and asks for a plain-English map: what the repo does, its five main modules, where the risk sits, and which files a change is most likely to break.
**Out:** `map.json` (machine) and `map.md` (a page I can read in two minutes).
**Done when:** every file is assigned to a module, every import either resolves inside the repo or is marked external, and the map names the exact command that runs the tests.
**If it fails:** a file that will not parse is flagged and the import scan falls back to regex for that file, with lower confidence recorded. If the suite cannot be run at S1, the run stops here.

### S2 Pick

**In:** the map, the open issues, the baseline test results.
**Does:** collects candidates in this order of preference:

1. An open issue that names a bug and includes steps, a trace, or a wrong output.
2. A test that already fails on the pinned commit.
3. A contradiction found by reading: a docstring, doc page, or type that promises one behaviour and the code does another.

Each candidate gets a one-page hypothesis: what is wrong, where it lives, what the correct behaviour is, how I would prove it, and the test that would fail.

The defect bar, all of it required:

- It changes behaviour a user or another module can see. Not style, not formatting, not a missing feature, not a type annotation, not a dependency bump.
- It is reachable from a public API, the CLI, or a documented path.
- It reproduces offline, without private data, in under 60 seconds.
- It is fixable in 40 changed lines or fewer across 3 files or fewer.

**Out:** up to three candidate pages per repo per run.
**Done when:** at least one candidate clears the bar.
**If it fails:** no candidate clears the bar, the run ends with "nothing worth a PR here", which is a valid and recorded outcome. This is the answer that keeps the tool from becoming a PR spammer.

### S3 Prove

**In:** one candidate.
**Does:** builds the smallest reproduction that shows the wrong behaviour on the pinned commit, as a standalone script. Then runs the same script against the latest release, so a defect already fixed upstream is dropped instead of being reported as news.
**Out:** `repro.py` (or the language's equivalent) plus its output on the pinned commit.
**Done when:** the reproduction fails in the expected way, and the same script on the newest release does not.
**If it fails:** the candidate is recorded as "suspected, not proven" and dropped. Nothing moves to S4 without a proof. This stage is the whole difference between a defect and a guess.

### S4 Red

**In:** the reproduction and the repo's test conventions.
**Does:** rewrites the reproduction as a test in the repo's own framework, at the repo's own naming and layout, in the style of the tests around it. Runs it.
**Out:** the test file plus its failing output.
**Done when:** the test fails on an assertion about the wrong behaviour, not on an import error, a fixture problem, or a timeout.
**If it fails:** a test that passes means the hypothesis was wrong and the candidate is dropped. A test that errors for the wrong reason gets two repair attempts, then the candidate is dropped.

### S5 Fix

**In:** the red test.
**Does:** makes the smallest change that turns the test green. No new dependencies, no reformatting, no renaming, no drive-by cleanups. A checker enforces the diff cap before the change is allowed to continue.
**Out:** `diff.patch` and a short paragraph in the case file explaining why the change is right.
**Done when:** the red test passes locally and the diff is inside the cap.
**If it fails:** two attempts, then the candidate is abandoned and the dead end is kept in the case file. A documented dead end with a real reproduction is still worth more than a fake fix.

### S6 Green

**In:** the patched tree.
**Does:** runs the red test, then the full suite, then the linter and type check if CI runs one, and compares the result against the baseline from S0. A failure that already existed on the pinned commit is not blamed on the change, and a new failure blocks it.
**Out:** `green.txt`, `suite-before.txt`, `suite-after.txt`.
**Done when:** the red test passes, no new failures appear, and the diff is still inside the cap.
**If it fails:** the tree is reset to the pinned commit, the regression is recorded, and the candidate is abandoned.

### S7 Package

**In:** a green tree and the case file.
**Does:** creates a branch named the way the repo names branches, one commit with a message in the repo's own style, authored by me, with no trailers and no mention of this tool. Writes the PR body: what was wrong, how it was proven, what changed, how to verify, and the case file. Before opening anything it searches open and closed issues and PRs for the same fix, and stops on a duplicate.
**Out:** a pull request, or a patch file when the run is not allowed to open one.
**Done when:** the PR exists, CI on it is green or the repo has no CI, and the body reads like a person wrote it.
**If it fails:** no push rights means a fork under my account. A duplicate stops the run and keeps the patch. A CLA or DCO that needs my signature stops the run and hands it to me. CI failing for reasons unrelated to the change is noted in the PR body, not hidden.

### S8 Learn

**In:** the finished run.
**Does:** writes the case file (issue link, reproduction, red output, green output, diff, PR link, model calls, tokens, wall time), appends to the run log, updates the metrics, and, when a PR is closed as invalid, records it as a false positive against the candidate filter.
**Out:** a case file page and a metrics row.
**Done when:** the case file stands on its own, meaning a reader can check the claim without asking me anything.
**If it fails:** a run that ends anywhere before S7 still writes its case file. Silent failure is the one outcome that is not allowed.

## 3. Parts

Each part is built, tested, and reviewed on its own. No part starts before the one it depends on is green.

| Part | What it is | Done when | Depends on |
| --- | --- | --- | --- |
| P1 Run harness | A run folder, a stage runner, resumable stages, every model call logged with its prompt, response, tokens and cost | A run can be replayed from its log and produce the same decisions | nothing |
| P2 Intake | Metadata, licence and CLA check, suite detection, pinned clone, baseline run | Ten repos of different shapes produce a correct `repo.json` | P1 |
| P3 Static map | Python parser first, then the Dart adapter the allowlist needs, module graph, test-to-code map, behind a language interface | A 200-file repo maps in under a minute with every file assigned | P1 |
| P4 Model map | File summaries, module explanation, risk list, structured JSON output | The map names the right five modules on three repos I know well | P3 |
| P5 Candidate finder | Issue triage, hypothesis pages, the defect bar as code | Ten candidates, at most three pass the bar, and I agree with the rejections | P4 |
| P6 Reproducer | Disposable sandbox, script generation, run and capture, upstream check | Reproductions run offline in under 60 seconds and never touch my machine | P2 |
| P7 Red/green runner | Test generation in the repo's style, framework detection (pytest, `dart test`, `flutter test --machine`), baseline comparison, machine-readable results | A generated test fails for the right reason on a known defect, and the suite comparison catches an induced regression | P6 |
| P8 Fixer | Diff cap, attempt budget, patch application, reset on failure | Every patch is inside the cap and every failed patch leaves a clean tree | P7 |
| P9 Packager | Branch, commit, style-matched message, PR body, duplicate check, fork fallback | A PR opens with correct authorship and a body I would have written | P8 |
| P10 Case files | One page per run, public in the repo under `cases/` | A stranger can check a run's claim from the page alone | P1 |
| P11 Eval bench | Twenty public bug-fix commits, fix reverted, agent asked to find it again | Rediscovery rate measured and reported, not estimated | P5, P7 |
| P12 Budget and kill switch | Per-run and per-day caps, one switch that stops everything | Hitting a cap stops the run cleanly with the reason recorded | P1 |

## 4. Decisions locked before any code

Ten were settled on 22 December, before any code. His own calls: the language (Python 3.12 with `uv`), that a pull request never says a tool wrote it, that the case files are public in the repo, and that the tool never comments on an issue. The rest were delegated to him and then to me. D11 came the same day, out of the first milestone's verification. Each one is recorded with the reasoning on the project's Q&A page.

**D1 Language and runtime.** Python 3.12, `uv`, one CLI: `uv run investigate owner/repo`. Python only, because he settled the language on 22 December; a second language is a new decision, not a stretch goal of this plan. No server, no database, state on disk in the run folder. Same stack as my other work, and it runs unchanged on a free GitHub Actions runner.

**D2 Models.** Gemini free tier through the OpenAI-compatible endpoint as the main model, with structured JSON output for every stage that needs a decision. Groq free tier as the fallback when the Gemini quota is exhausted. No paid API anywhere: there is no card on the account, so the tool has to work inside free quotas or not at all. The model and version used are recorded per stage in the case file.

**D3 The proof rule.** No candidate moves past S3 without a reproduction that fails on the pinned commit and still fails on the latest release, and no fix moves past S4 without a test that fails for the right reason. A defect I cannot reproduce is not a defect, whatever the model says.

**D4 Targets.** v1 runs on my own repos first (document-chat-rag, searchlight, flutter-field-notes), then on an allowlist of three: DenisovAV/flutter_edge_ai, VeryGoodOpenSource/very_good_cli and pleiondev/flutter3d. Those are the repos where his fixes have already landed, so a pull request there is read by someone who has seen his work before. The list is a file in the repo, changed only by a commit he reads, and the tool refuses a repo that is not on it rather than asking to be added. Nothing outside the allowlist ever runs unattended.

Because the allowlist is Dart, the language layer has to follow: Python is the tool's own language, and a Dart adapter (the analyzer's JSON output, `dart test` and `flutter test`) is the first adapter built after it. Without that adapter the allowlist cannot be mapped or tested, so it belongs in M2, not later.

**D5 Execution safety.** Repo code never runs on my machine outside a disposable container. Docker is not installed on the laptop, so v1 executes on a GitHub Actions runner: the job container has no network during the test run and no secrets. Local runs do intake and mapping only, which never executes repo code. The read token is read-only. The write token is scoped to a single repo and is only loaded at S7.

**D6 Identity.** Commits and PR text are mine: my name, my email, no trailers, no co-author lines, no bot account, no "generated by" anywhere, and no mention of a tool in the PR text at all. His decision, 22 December. If a maintainer asks directly he answers honestly in his own words; the PR does not volunteer it. Every PR body is checked against a banned-phrase list before it goes out, and against the repo's own last twenty merged PR descriptions for tone.

**D7 Approval.** It never merges anything, by any route. On my own repos it may open PRs without asking. On a repo it does not own, every PR waits for me until its first three runs in that repo were each reviewed by me before the PR went out; only after that gate may it open one unattended, and only on the allowlist. A run that would go over the diff cap stops and reports instead of opening anything. It never comments on an issue, replies to a maintainer, or signs a CLA without me, and a question left on one of its PRs waits for me rather than being answered by the tool.

**D8 Where it runs.** Locally on demand, plus one scheduled GitHub Action a day over the allowlist with a hard daily budget. No always-on server, no paid infrastructure, nothing that bills while I sleep.

**D9 Cost limits and review.** Free tiers only. Per run: 40 model calls and 250k input tokens, then the run stops and says why. Per repo: one run a week. Per day: one pull request. A quota error stops the whole run instead of retrying into a wall. His review budget is ten minutes a week, every milestone gate checks that number, and the diff cap exists to serve it: forty lines across three files, one test, and a PR body that fits on a phone screen without scrolling twice.

**D10 Reproducibility.** Every run pins a commit and records every model call. The same run log plus the same commit must reproduce the same decision. Temperature is fixed at 0 where the provider allows it.

**D11 Answers are reused per commit.** A map is a decision a person reads and approves, so the same repository at the same commit keeps the answers it already has: a run takes its model answers from the earliest finished run for that commit, and calls the model live only when that commit has no answers yet. `--fresh` asks again on purpose. His call, 22 December, after two live runs of one commit produced different sentences at temperature 0: the static pass was identical both times, only the prose moved. The log-based replay from D10 stays the check that a recorded run reproduces its decisions.

## 5. What it will not do

- No feature work. It fixes defects; it does not add anything.
- No refactors, no reformatting, no dependency upgrades, no type-annotation sweeps, no docs-only PRs.
- No "improvements" nobody reported. If it cannot point at a wrong behaviour, it does not open anything.
- No multi-repo parallel runs, no queue, no dashboard of its own, no scheduler beyond one daily action.
- No merging, ever, by any route: no auto-merge, no force-push, no branch protection bypass, no direct commit to main anywhere. A pull request is where it stops.
- No work in repos with a licence that forbids it, or where a CLA would need my signature.
- No comments, replies, or review responses on my behalf. The pull request is the only thing it publishes in someone else's repo: nothing before it, nothing after it, and nothing when it is questioned. If a maintainer asks something, it waits for me.
- No fixing its own bugs until it has merged something upstream. After that, its own repo is fair game.
- No second attempt at a repo that closed its PR as invalid, until I have read the case file and said so.

## 6. Risks that would make it look like a toy

| Risk | How it would show | Answer |
| --- | --- | --- |
| The model invents a defect | A PR that "fixes" correct code | The proof rule: reproduction on the pinned commit, still broken on the latest release, a test that fails for the right reason |
| Trivial PRs | Typo and unused-import fixes that annoy maintainers | The defect bar as code, and a diff cap of 40 lines across 3 files |
| Duplicate PRs | A maintainer closes it as already reported | Duplicate search across issues and PRs before S7 |
| It only works on my own repos | Every merged PR is mine | The project is not done until three upstream PRs are merged. Own-repo runs do not count toward that number |
| Spam reputation | Being the person who opens junk PRs | One PR per repo per week, one per day, allowlist only, issue-first where the repo asks for it |
| Free-tier quotas | Runs dying halfway, or a surprise bill | Hard caps at D9, stop on first quota error, Gemini then Groq, never a paid fallback |
| Sandbox escape or token leak | Repo code touching my machine or my token | CI job container, no network during tests, no secrets in the sandbox, scoped write token loaded only at S7 |
| Non-determinism | A run that cannot be explained afterwards | Every call logged, temperature 0, replay from the log |
| It rots | Works in January, broken in March | Tests for the tool itself, and the eval bench as a regression suite |
| The story is better than the code | An impressive README over a thin tool | The README carries a scoreboard: opened, merged, closed as invalid. Numbers that can go down |

## 7. My suggestions

Everything in this section is mine, not something that came from the request. Take them or leave them.

1. **Build the eval bench first, not last.** Twenty merged bug-fix commits from public repos, with the fix reverted. If the tool cannot rediscover a defect I know exists, no upstream PR it opens will be worth reading. This turns "it works" from one anecdote into a number.
2. **Start with three defects I already fixed by hand in my own repos.** I know the ground truth, so I can grade the tool before it costs anyone else's time.
3. **Publish the case files.** Adopted: he decided the case files are public in the repo, one folder per run. The credibility of a tool like this is in its artifacts. A page per run, with the reproduction, the red output, the diff and the PR, is what separates it from a demo.
4. **Cap the diff at 40 lines across 3 files.** Small PRs get reviewed and merged. Big ones get closed politely.
5. **One run a day, one PR a day, one per repo a week.** The tool's reputation is the only asset it has, and it is spent fast.
6. **Keep a false-positive ledger.** Every PR closed as invalid goes in with the reason, and the candidate filter gets a new rule from it. That is how the tool improves without me reading every run.
7. **Match the maintainer's tone from their own merged PRs.** The PR body should read like the ones already in that repo, not like a changelog.
8. **Dogfood it.** Once the tool has a real suite, point it at its own repo. It is the cheapest honest test, and "it found and fixed a bug in itself" is a better story than any screenshot.
9. **Put a scoreboard in the README.** Opened, merged, closed as invalid, median review time. A number that can go down is more believable than one that only goes up.
10. **Keep a human in the loop for the first three upstream PRs even if the tool gets it right.** One bad PR to a repo I want to contribute to costs more than three good ones earn.

## 8. Build order and proof gates

| Milestone | What gets built | Proof it is done |
| --- | --- | --- |
| M1 | P1, P2, P3, P4 | A map of three of my repos that I read and agree with |
| M2 | P5, P6, P7, P8, P10 | Three defects I already know about are rediscovered, proven, fixed, and merged in my own repos |
| M3 | P9, P11, P12 | Two upstream PRs, opened by me pressing the button, and the eval bench reports a rediscovery rate |
| M4 | Unattended mode on the allowlist | One upstream PR opened with nobody touching it, after three reviewed runs in that repo, and merged by its maintainer |

No milestone starts before the previous milestone's proof exists. If M2 cannot rediscover three defects I fixed by hand, the plan stops there and I say so instead of moving on.

## 9. Questions settled, and what is left

None are open. Ten were settled on 22 December before any code, D11 the same day after the first milestone was verified, and each one is recorded on the project's Q&A page with who decided it and why.

The eleven, as settled:

1. The repo is `repo-investigator`.
2. It is public from the first commit.
3. Gemini free tier is the main model, Groq the fallback, no paid API anywhere.
4. Python 3.12 with `uv`, and only Python.
5. It never merges; it opens a PR unattended only on the allowlist, and only after three of its runs in that repo were reviewed first.
6. The allowlist is DenisovAV/flutter_edge_ai, VeryGoodOpenSource/very_good_cli and pleiondev/flutter3d, in a file changed only by a commit he reads.
7. A PR never says a tool wrote it.
8. Ten minutes a week of review, which every milestone gate checks.
9. Case files are public in the repo, one folder per run.
10. It never comments on an issue; the PR is the only thing it publishes in someone else's repo.
11. A commit that has been mapped keeps its answers; a new commit is asked live, and `--fresh` asks again on purpose.

What is left is the build, in the order section 8 sets out.

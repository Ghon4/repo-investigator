# repo-investigator

An agent that reads a GitHub repository, works out how it is put together, picks one defect it can prove is real, writes the test that fails because of it, fixes it, runs the suite, and opens the pull request under my name.

**Status: planning.** There is no code here yet. The whole loop, every part, every decision and every risk is in [docs/plan.md](docs/plan.md).

Why it exists: it is the loop I already run by hand on other people's repos, turned into a tool I actually use. It is done when at least three of its pull requests are merged in repos I do not own.

Scoreboard, from the first real run onward:

| Opened | Merged | Closed as invalid |
| --- | --- | --- |
| 0 | 0 | 0 |

The ten decisions behind it, each with who made it and why, are on the project's Q&A page.

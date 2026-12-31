"""The one command: investigate owner/repo."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .answers import describe, find_previous_run, recorded_answers
from .budget import Budget
from .errors import InvestigatorError
from .github import GitHubClient
from .model import build_model
from .model.base import AnswerCache, ReplayLog
from .runlog import Run
from .stages import Context, register_all, registry, run_stage

DEFAULT_RUNS = "runs"
DEFAULT_UNTIL = "s8"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in ("run", "show", "bench", "--version", "-h", "--help"):
        argv = ["run", *argv]
    parser = _parser()
    args = parser.parse_args(argv)
    register_all()
    try:
        if args.command == "show":
            return _show(args)
        if args.command == "bench":
            return _bench(args)
        return _investigate(args)
    except InvestigatorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="investigate",
        description="Read a repository, map it, and prove one defect before anything is published.",
    )
    parser.add_argument("--version", action="version", version=f"repo-investigator {__version__}")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="run the stages on a repository")
    run.add_argument("target", help="owner/repo")
    run.add_argument("--runs", default=DEFAULT_RUNS, help="where run folders go")
    run.add_argument("--run-id", default=None, help="name the run folder yourself")
    run.add_argument("--sha", default=None, help="pin a commit instead of the head")
    run.add_argument("--until", default=DEFAULT_UNTIL, help="last stage to run (default s1)")
    run.add_argument("--force", action="store_true", help="re-run stages that already finished")
    run.add_argument("--intake-only", action="store_true", help="S0 on any public repository")
    run.add_argument("--allowlist", default="allowlist.txt", help="the allowlist file")
    run.add_argument("--run-baseline", action="store_true", help="run the suite (CI container only)")
    run.add_argument("--budget-calls", type=int, default=40)
    run.add_argument("--budget-input-tokens", type=int, default=250_000)
    run.add_argument("--replay", default=None, metavar="RUN_ID", help="replay a recorded run")
    run.add_argument("--fresh", action="store_true", help="ask the model again even if this commit has answers")
    run.add_argument("--candidate-file", default=None, help="prove this candidate instead of looking for one")
    run.add_argument("--compare-sha", default=None, help="tree to compare against instead of the newest release")
    run.add_argument("--execute", action="store_true", help="run repository code (CI job container only)")
    run.add_argument("--script-file", default=None, help="run this reproduction instead of writing one")
    run.add_argument("--marker", default=None, help="the line the supplied script prints")
    run.add_argument("--test-file", default=None, help="run this test instead of writing one")
    run.add_argument("--test-path", default=None, help="where the supplied test belongs in the repo")
    run.add_argument("--stages", default=None, help="run only these stages, such as s4")
    run.add_argument("--patch-file", default=None, help="apply this patch instead of writing a fix")
    run.add_argument("--publish", action="store_true", help="open the pull request (needs the write token)")
    run.add_argument("--case-dir", default="case", help="where case files are written")
    run.add_argument("--json", action="store_true", help="print a summary as JSON")

    bench = sub.add_parser("bench", help="replay known defects through the proof stage")
    bench.add_argument("--cases", default="bench/cases.json", help="the cases file")
    bench.add_argument("--runs", default="runs/bench", help="where the case runs go")
    bench.add_argument("--execute", action="store_true", help="run repository code (CI job container only)")
    bench.add_argument("--json", action="store_true", help="print the report as JSON")

    show = sub.add_parser("show", help="print what a finished run holds")
    show.add_argument("run_id")
    show.add_argument("--runs", default=DEFAULT_RUNS)
    show.add_argument("--json", action="store_true")
    return parser


def _bench(args) -> int:
    from . import bench

    cases = bench.load_cases(args.cases)
    rows: list[dict] = []
    import contextlib
    import io

    for case in cases:
        runs_root = Path(args.runs)
        with contextlib.redirect_stdout(io.StringIO()):
            code = _investigate(_parser().parse_args(bench.argv_for(case, str(runs_root))))
        run_dir = runs_root / f"bench-{case['id']}"
        verdict = bench.verdict_of(run_dir)
        row = {"id": case["id"], "repo": case["repo"], "sha": case["sha"], "exit": code, **verdict}
        if case.get("expect"):
            row["expect"] = case["expect"]
            row["files"] = bench.proven_files(run_dir)
            row["hit"] = verdict.get("verdict") == "proven" and bench.rediscovered(run_dir, case["expect"])
        rows.append(row)
    report = bench.summarise(rows)
    whole = {case["id"] for case in bench.load_cases(bench.CASES)}
    bench.write_report(report, complete={row["id"] for row in rows} == whole)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"{report['rediscovered']} of {report['cases']} known defects rediscovered ({report['rate']})")
    return 0 if report["missed"] == 0 else 1


def _investigate(args) -> int:
    owner, _, name = args.target.partition("/")
    if not owner or not name:
        print("error: target must be owner/repo", file=sys.stderr)
        return 2
    repo = f"{owner}/{name}"
    runs_root = Path(args.runs)

    allow = _load_allowlist(Path(args.allowlist))
    if repo.lower() in allow["own"]:
        kind = "own"
    elif repo.lower() in allow["upstream"]:
        kind = "upstream"
    else:
        kind = None
    if kind is None and not args.intake_only:
        print(
            f"error: {repo} is not on the allowlist ({args.allowlist}). "
            "Adding it is a commit, not a flag.",
            file=sys.stderr,
        )
        return 2
    if args.intake_only:
        args.until = "s0"

    replay_log = None
    original = None
    if args.replay:
        original = Run.load(runs_root, args.replay)
        replay_log = ReplayLog(original.model_calls())
        if not len(replay_log):
            print(f"error: run {args.replay} holds no model calls to replay", file=sys.stderr)
            return 2
        args.sha = original.meta.get("pinned_sha")
        args.run_id = f"{original.id}--replay"
        args.force = True

    budget = Budget(max_calls=args.budget_calls, max_input_tokens=args.budget_input_tokens)
    if args.run_id and (runs_root / args.run_id).exists():
        run = Run.load(runs_root, args.run_id)
        budget = run.budget
        budget.max_calls = args.budget_calls
        budget.max_input_tokens = args.budget_input_tokens
    else:
        run = Run.create(runs_root, repo, budget=budget, model_label="replay" if replay_log else "live", run_id=args.run_id)

    model = build_model(sink=run.record_model_call, budget=budget, replay=replay_log)
    run.meta["model"] = {"label": model.label}
    run.meta["target_kind"] = kind or "intake-only"
    run.save()

    ctx = Context(
        run=run,
        repo=repo,
        owner=owner,
        name=name,
        sha=args.sha,
        model=model,
        options={
            "run_baseline": args.run_baseline,
            "execute": args.execute,
            "compare_sha": args.compare_sha,
            "candidate": _load_candidate(args.candidate_file),
            "script_file": args.script_file,
            "marker": args.marker,
            "test_file": args.test_file,
            "test_path": args.test_path,
            "patch_file": args.patch_file,
            "publish": args.publish,
            "client": GitHubClient() if args.publish else None,
            "case_dir": args.case_dir,
        },
    )

    if args.stages:
        stages = [stage.strip() for stage in args.stages.split(",") if stage.strip()]
    elif args.test_file:
        stages = ["s0", "s4"]
    elif args.script_file:
        stages = [stage for stage in ("s0", "s3", "s4", "s5", "s6", "s7", "s8") if _le(args.until, stage)]
    else:
        stages = [
            stage
            for stage in registry.names()
            if _le(args.until, stage) and not (stage == "s2" and args.candidate_file)
        ]
    outcome = None
    for stage in stages:
        outcome = run_stage(stage, ctx, force=args.force)
        run.sync_budget(budget)
        if outcome.status != "done":
            break
        if stage == "s0" and not args.fresh and replay_log is None:
            previous = find_previous_run(
                runs_root, repo, run.meta.get("pinned_sha") or "", exclude=run.id
            )
            if previous is not None:
                model.cache = AnswerCache(recorded_answers(previous))
            run.meta["answers"] = describe(previous)
            run.save()

    if outcome is not None and outcome.status == "done":
        run.set_outcome("done", f"reached {stages[-1]}")

    summary = _summary(run, model, budget)
    if args.replay and original is not None:
        summary["replay"] = _compare(original, run, replay_log)

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        _print_summary(summary)
    return 0 if summary["outcome"]["status"] == "done" else 1


def _load_candidate(path: str | None) -> dict | None:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _le(until: str, stage: str) -> bool:
    from .runlog import STAGE_ORDER

    return STAGE_ORDER.index(stage) <= STAGE_ORDER.index(until)


def _load_allowlist(path: Path) -> dict[str, set[str]]:
    sections: dict[str, set[str]] = {"own": set(), "upstream": set()}
    if not path.is_file():
        return sections
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip().lower()
            sections.setdefault(current, set())
            continue
        if current:
            sections[current].add(line.lower())
    return sections


def _summary(run: Run, model, budget: Budget) -> dict:
    calls = run.model_calls()
    return {
        "run": run.id,
        "path": str(run.path),
        "repo": run.meta.get("repo"),
        "pinned_sha": run.meta.get("pinned_sha"),
        "model": model.label,
        "outcome": run.meta.get("outcome"),
        "stages": {
            name: {
                "status": record.get("status"),
                "reason": record.get("reason"),
                "checks": record.get("checks"),
                "outputs": record.get("outputs"),
            }
            for name, record in run.meta.get("stages", {}).items()
            if record.get("status") != "pending"
        },
        "budget": budget.to_dict(),
        "model_calls": len(calls),
        "model_calls_by_source": {
            source: sum(1 for call in calls if call.get("source") == source)
            for source in sorted({call.get("source", "live") for call in calls})
        },
        "answers": run.meta.get("answers"),
    }


def _print_summary(summary: dict) -> None:
    print(f"run {summary['run']}  {summary['repo']} @ {str(summary['pinned_sha'])[:12]}")
    print(f"model {summary['model']}   calls {summary['model_calls']} "
          f"{summary.get('model_calls_by_source') or ''}   "
          f"tokens {summary['budget']['used_input_tokens']}")
    if summary.get("answers"):
        print(f"answers {summary['answers']}")
    for name, record in summary["stages"].items():
        print(f"  {name}  {record['status']:<8} {record.get('reason') or ''}")
        for key, value in (record.get("checks") or {}).items():
            print(f"        {key}: {value}")
    print(f"outcome {summary['outcome']['status']}: {summary['outcome'].get('reason') or ''}")
    print(f"folder {summary['path']}")
    if "replay" in summary:
        result = summary["replay"]
        print(f"replay {'matches' if result['same_decisions'] else 'DIFFERS'}: "
              f"{result['original'][:16]} vs {result['replayed'][:16]}")
        if not result["log_consumed"]:
            print(f"  {result['log_left']} recorded call(s) went unused")


def _compare(original: Run, replayed: Run, replay_log: ReplayLog) -> dict:
    first = original.read_json("stages/s1/map.json", {}) or {}
    second = replayed.read_json("stages/s1/map.json", {}) or {}
    left = first.get("decisions_sha256")
    right = second.get("decisions_sha256")
    return {
        "original": str(left),
        "replayed": str(right),
        "same_decisions": bool(left) and left == right,
        "log_consumed": replay_log.consumed(),
        "log_left": replay_log.remaining(),
    }


def _show(args) -> int:
    run = Run.load(Path(args.runs), args.run_id)
    calls = run.model_calls()
    data = {
        "run": run.id,
        "repo": run.meta.get("repo"),
        "pinned_sha": run.meta.get("pinned_sha"),
        "outcome": run.meta.get("outcome"),
        "stages": run.meta.get("stages"),
        "budget": run.meta.get("budget"),
        "model_calls": [
            {
                "seq": call["seq"],
                "stage": call["stage"],
                "model": call.get("model"),
                "ok": call.get("ok"),
                "prompt_tokens": (call.get("usage") or {}).get("prompt_tokens"),
                "completion_tokens": (call.get("usage") or {}).get("completion_tokens"),
                "latency_ms": call.get("latency_ms"),
                "request_hash": str(call.get("request_hash"))[:16],
            }
            for call in calls
        ],
        "map": str(run.path / "stages/s1/map.md") if (run.path / "stages/s1/map.md").exists() else None,
    }
    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

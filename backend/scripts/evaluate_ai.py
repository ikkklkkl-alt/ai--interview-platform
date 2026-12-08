#!/usr/bin/env python3
"""B3 evaluation CLI. Default/check never imports app configuration or calls AI."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from evals.runner import DATASET_PATH, EvalError, run_evaluation, load_dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="validate all fixtures offline (default)")
    modes.add_argument("--mock", action="store_true", help="deterministic plumbing diagnostic, no quality claim")
    modes.add_argument("--live", action="store_true", help="explicitly authorize configured model requests; may incur cost")
    parser.add_argument("--limit", type=int, choices=range(1, 11), metavar="1..10", help="limit questions; each still uses all three answers")
    parser.add_argument("--repeats", type=int, choices=(1, 2, 3), default=1, help="evaluations per answer (default 1)")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--output", type=Path, default=BACKEND / "evals" / "results" / "latest.json")
    parser.add_argument("--baseline", type=Path, help="existing result artifact; matched case score deltas and model/prompt identities")
    args = parser.parse_args(argv)
    mode = "live" if args.live else "mock" if args.mock else "check"
    protected = [args.dataset.resolve(), Path(__file__).resolve(), (BACKEND / "evals" / "questions.json").resolve()]
    if args.baseline is not None:
        protected.append(args.baseline.resolve())
    output_allowed = args.output.resolve() not in protected and args.output.suffix == ".json"
    try:
        if not output_allowed:
            raise EvalError("invalid_output_path")
        dataset = load_dataset(args.dataset)
        baseline = None
        if args.baseline is not None:
            if mode == "check":
                raise EvalError("baseline_requires_execution")
            # Read before live preparation, so an unreadable baseline never costs requests.
            try:
                baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise EvalError("baseline_unreadable") from None
            # Preflight baseline compatibility using a no-request diagnostic artifact.
            from evals.runner import compare_baseline, fingerprint, WEIGHTS, REPORT_VERSION
            compare_baseline({"mode": mode, "report_version": REPORT_VERSION,
                "dataset_sha256": fingerprint(dataset), "metadata": {
                    "scoring_weights": WEIGHTS, "model": "preflight", "prompt_version": "preflight",
                    "prompt_sha256": "preflight", "evaluator_sha256": "preflight", "rubric_version": "v2"},
                "cases": [{"question_id": question["id"], "level": level, "statistics": {"mean": 0}}
                          for question in dataset["questions"][:args.limit] for level in ("weak", "medium", "strong")]}, baseline)
        report = run_evaluation(dataset, mode=mode, limit=args.limit, repeats=args.repeats, baseline=baseline)
    except EvalError as exc:
        report = {"mode": mode, "passed": False, "quality_claim": False,
                  "failures": [{"code": exc.code, "message": "Validation failed; private details omitted."}]}
    except Exception:
        report = {"mode": mode, "passed": False, "quality_claim": False,
                  "failures": [{"code": "runner_failed", "message": "Runner failed; private details omitted."}]}
    serialized = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    try:
        # A rejected output path must not be used even to write an error artifact.
        if not output_allowed:
            print(serialized, end="")
            return 2
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    except OSError:
        print(json.dumps({"passed": False, "failures": [{"code": "output_write_failed"}]}))
        return 2
    print(serialized, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

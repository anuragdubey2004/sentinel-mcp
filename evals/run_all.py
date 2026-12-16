"""Run the Sentinel MCP evaluation suites from the project root."""

import argparse
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


CORE_SCRIPTS = ("eval_retrieval.py", "eval_triage_mcp.py")
LIVE_SCRIPT = "eval_agent_api.py"


@dataclass(frozen=True)
class EvalResult:
    name: str
    status: str
    duration_seconds: float | None
    detail: str = ""


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run database-level evaluations, with optional live API checks."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="also run eval_agent_api.py (requires the API and MCP servers)",
    )
    return parser.parse_args()


def _run_script(script: Path, project_root: Path) -> EvalResult:
    started_at = time.perf_counter()
    try:
        completed = subprocess.run(
            [sys.executable, str(script)],
            cwd=project_root,
            check=False,
        )
    except OSError as error:
        duration = time.perf_counter() - started_at
        return EvalResult(script.name, "FAIL", duration, str(error))

    duration = time.perf_counter() - started_at
    if completed.returncode == 0:
        return EvalResult(script.name, "PASS", duration)
    return EvalResult(
        script.name,
        "FAIL",
        duration,
        f"exited with status {completed.returncode}",
    )


def _print_summary(results: list[EvalResult]) -> None:
    print("\nEvaluation summary")
    print(f"{'Suite':<24} {'Status':<10} {'Duration':>10}  Details")
    print("-" * 72)
    for result in results:
        duration = (
            f"{result.duration_seconds:.2f}s"
            if result.duration_seconds is not None
            else "-"
        )
        print(
            f"{result.name:<24} {result.status:<10} {duration:>10}  "
            f"{result.detail}"
        )

    passed = sum(result.status == "PASS" for result in results)
    failed = sum(result.status == "FAIL" for result in results)
    skipped = sum(result.status == "SKIPPED" for result in results)
    print(
        f"\nResult: {passed} passed, {failed} failed, "
        f"{skipped} skipped ({len(results)} suites)."
    )


def main() -> int:
    args = _parse_args()
    evals_dir = Path(__file__).resolve().parent
    project_root = evals_dir.parent
    script_names = list(CORE_SCRIPTS)

    results: list[EvalResult] = []
    if args.live:
        script_names.append(LIVE_SCRIPT)
    else:
        print(
            "Skipping eval_agent_api.py; pass --live to run the live API/MCP "
            "checks."
        )

    for script_name in script_names:
        script = evals_dir / script_name
        print(f"\n{'=' * 12} {script_name} {'=' * 12}", flush=True)
        result = _run_script(script, project_root)
        results.append(result)
        print(
            f"\nCompleted {script_name}: {result.status} "
            f"({result.duration_seconds:.2f}s)",
            flush=True,
        )
        if result.detail:
            print(f"  {result.detail}", flush=True)

    if not args.live:
        results.append(EvalResult(LIVE_SCRIPT, "SKIPPED", None, "use --live"))

    _print_summary(results)
    return 1 if any(result.status == "FAIL" for result in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())

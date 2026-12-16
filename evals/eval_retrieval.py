"""Evaluate hybrid retrieval against the solutions in the seed dataset."""

import math
from collections.abc import Callable


TOP_K = 3

TEST_CASES = (
    {
        "query": "Redis connection timed out",
        "expected": "Redis connection timed out",
        "kind": "keyword",
    },
    {
        "query": "PostgreSQL connection pool exhausted",
        "expected": "PostgreSQL connection pool exhausted",
        "kind": "keyword",
    },
    {
        "query": "HTTP 429 rate limit exceeded",
        "expected": "HTTP 429 rate limit exceeded",
        "kind": "keyword",
    },
    {
        "query": (
            "API calls queue up because checked-out database sessions are "
            "not released after each request."
        ),
        "expected": "PostgreSQL connection pool exhausted",
        "kind": "semantic",
    },
    {
        "query": (
            "Inventory requests stall while waiting for shared cache "
            "connections during peak concurrency."
        ),
        "expected": "Redis connection timed out",
        "kind": "semantic",
    },
    {
        "query": (
            "Payment charges fail when the external processor takes longer "
            "than our endpoint's deadline to respond."
        ),
        "expected": "Upstream payment API request timed out",
        "kind": "semantic",
    },
    {
        "query": (
            "billing-api POST /api/payments returned 504 after the payment "
            "provider request timed out at 10 seconds."
        ),
        "expected": "Upstream payment API request timed out",
        "kind": "service incident",
    },
    {
        "query": (
            "auth-api profile calls return 401 after key rotation because "
            "the verifier cannot find the active signing key."
        ),
        "expected": "JWT token expired or invalid",
        "kind": "service incident",
    },
)


def _validate_results(results: object, top_k: int) -> list[str]:
    errors: list[str] = []
    if not isinstance(results, list):
        return ["search returned a non-list result"]
    if not results:
        return ["no results returned"]
    if len(results) > top_k:
        errors.append(f"returned {len(results)} results, more than top_k={top_k}")

    seen_ids: set[int] = set()
    previous_rerank_score: float | None = None
    for rank, result in enumerate(results, start=1):
        if not isinstance(result, dict):
            errors.append(f"rank {rank} is not a result dictionary")
            continue

        solution_id = result.get("id")
        if isinstance(solution_id, bool) or not isinstance(solution_id, int):
            errors.append(f"rank {rank} has an invalid solution id")
        elif solution_id in seen_ids:
            errors.append(f"rank {rank} duplicates solution id {solution_id}")
        else:
            seen_ids.add(solution_id)

        pattern = result.get("error_pattern")
        if not isinstance(pattern, str) or not pattern.strip():
            errors.append(f"rank {rank} has no error_pattern")

        score_values: dict[str, float] = {}
        for score_name in ("rrf_score", "rerank_score"):
            score = result.get(score_name)
            if (
                isinstance(score, bool)
                or not isinstance(score, (int, float))
                or not math.isfinite(score)
            ):
                errors.append(f"rank {rank} has an invalid {score_name}")
            else:
                score_values[score_name] = float(score)

        rrf_score = score_values.get("rrf_score")
        if rrf_score is not None and rrf_score <= 0:
            errors.append(f"rank {rank} has a non-positive rrf_score")

        rerank_score = score_values.get("rerank_score")
        if rerank_score is not None:
            if (
                previous_rerank_score is not None
                and rerank_score > previous_rerank_score
            ):
                errors.append("results are not ordered by descending rerank_score")
            previous_rerank_score = rerank_score

    return errors


def _expected_rank(results: object, expected_pattern: str) -> int | None:
    if not isinstance(results, list):
        return None
    for rank, result in enumerate(results, start=1):
        if (
            isinstance(result, dict)
            and result.get("error_pattern") == expected_pattern
        ):
            return rank
    return None


def _print_top_results(results: object) -> None:
    if not isinstance(results, list) or not results:
        print("    Top results: (none)")
        return

    print("    Top results:")
    for rank, result in enumerate(results, start=1):
        if not isinstance(result, dict):
            print(f"      {rank}. (invalid result)")
            continue
        pattern = result.get("error_pattern", "(missing error_pattern)")
        service = result.get("service_tag") or "no service tag"
        rrf_score = result.get("rrf_score", "invalid")
        rerank_score = result.get("rerank_score", "invalid")
        print(
            f"      {rank}. {pattern} [{service}] "
            f"(RRF {rrf_score}, rerank {rerank_score})"
        )


def _run_evaluation(search: Callable[..., object]) -> int:
    hit_at_1 = 0
    hit_at_3 = 0
    reciprocal_rank_sum = 0.0
    passed_cases = 0

    print(f"Sentinel MCP retrieval evaluation (top_k={TOP_K})")
    print(
        "Assumption: the seeded past_solutions rows exist. This evaluator "
        "does not seed or modify the database."
    )

    for index, case in enumerate(TEST_CASES, start=1):
        query = case["query"]
        expected = case["expected"]
        print(f"\n[{index}/{len(TEST_CASES)}] {case['kind']}: {query}")
        print(f"    Expected: {expected}")

        results = search(query, top_k=TOP_K)
        validation_errors = _validate_results(results, TOP_K)
        expected_rank = _expected_rank(results, expected)
        if expected_rank == 1:
            hit_at_1 += 1
        if expected_rank is not None and expected_rank <= 3:
            hit_at_3 += 1
            reciprocal_rank_sum += 1.0 / expected_rank

        _print_top_results(results)
        if expected_rank is None:
            validation_errors.append("expected solution was not in the top 3")

        if validation_errors:
            for error in validation_errors:
                print(f"    Check failed: {error}")
            print("    Status: FAIL")
        else:
            passed_cases += 1
            print(f"    Status: PASS (expected solution ranked {expected_rank})")

    total = len(TEST_CASES)
    print("\nSummary")
    print(f"  Cases passed: {passed_cases}/{total}")
    print(f"  Hit@1: {hit_at_1}/{total} ({hit_at_1 / total:.1%})")
    print(f"  Hit@3: {hit_at_3}/{total} ({hit_at_3 / total:.1%})")
    print(f"  MRR@3: {reciprocal_rank_sum / total:.3f}")
    return 0 if passed_cases == total else 1


def main() -> int:
    from sentinel_mcp.triage import search_past_solutions

    return _run_evaluation(search_past_solutions)


if __name__ == "__main__":
    raise SystemExit(main())

"""Evaluate the triage queries and MCP incident tools against the local DB."""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy import func, select

from sentinel_mcp import mcp_server
from sentinel_mcp.database import SessionLocal
from sentinel_mcp.models import ErrorLog
from sentinel_mcp.triage import (
    _clamp_limit,
    get_error_details,
    get_recent_errors,
    get_top_error_groups,
    mark_incident_resolved,
    search_past_solutions,
)


KNOWN_ERROR_MESSAGE = "Redis connection timed out while reserving inventory"
TEMPORARY_RESOLUTION_NOTE = "Temporary eval_triage_mcp resolution check."


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _expect_value_error(label: str, operation: Callable[[], object]) -> None:
    try:
        operation()
    except ValueError:
        return
    raise AssertionError(f"{label} did not raise ValueError")


def _parse_datetime(value: object, label: str) -> datetime:
    if not isinstance(value, str):
        raise AssertionError(f"{label} must be an ISO datetime string")
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise AssertionError(f"{label} is not a valid ISO datetime") from error


def _check_recent_errors(context: dict[str, int]) -> None:
    recent = get_recent_errors(limit=100)
    _require(bool(recent), "no error rows found; seed_logs.py may not have run")

    required_fields = {
        "id",
        "service_name",
        "endpoint",
        "status_code",
        "error_message",
        "resolved",
        "resolution_note",
        "created_at",
    }
    for row in recent:
        _require(required_fields.issubset(row), "recent error is missing fields")
        _require("stack_trace" not in row, "recent errors should omit stack_trace")
        _parse_datetime(row["created_at"], "created_at")

    sort_keys = [
        (datetime.fromisoformat(row["created_at"]), row["id"])
        for row in recent
    ]
    _require(
        sort_keys == sorted(sort_keys, reverse=True),
        "recent errors are not ordered newest first",
    )

    service_rows = get_recent_errors(limit=100, service_name=" orders-api ")
    _require(bool(service_rows), "service_name filter returned no seeded orders")
    _require(
        all(row["service_name"] == "orders-api" for row in service_rows),
        "service_name filter returned a different service",
    )

    for resolved in (True, False):
        filtered = get_recent_errors(limit=100, resolved=resolved)
        _require(bool(filtered), f"resolved={resolved} returned no seeded rows")
        _require(
            all(row["resolved"] is resolved for row in filtered),
            f"resolved={resolved} filter returned mismatched rows",
        )

    known_error = next(
        (
            row
            for row in recent
            if row["error_message"] == KNOWN_ERROR_MESSAGE
        ),
        None,
    )
    if known_error is None:
        raise AssertionError(
            "known Redis seed row was not in the most recent 100 errors"
        )
    known_error_id = known_error["id"]
    if not isinstance(known_error_id, int):
        raise AssertionError("known Redis seed row has an invalid ID")
    context["known_error_id"] = known_error_id


def _check_error_groups() -> None:
    groups = get_top_error_groups(limit=100)
    _require(bool(groups), "get_top_error_groups returned no seeded groups")

    required_fields = {
        "service_name",
        "endpoint",
        "status_code",
        "error_message",
        "resolved",
        "occurrence_count",
        "latest_created_at",
    }
    previous_count: int | None = None
    previous_latest: datetime | None = None
    group_keys: set[tuple[object, ...]] = set()

    for group in groups:
        _require(required_fields.issubset(group), "error group is missing fields")
        count = group["occurrence_count"]
        _require(
            isinstance(count, int) and not isinstance(count, bool) and count > 0,
            "occurrence_count must be a positive integer",
        )
        latest = _parse_datetime(group["latest_created_at"], "latest_created_at")
        key = (
            group["service_name"],
            group["endpoint"],
            group["status_code"],
            group["error_message"],
            group["resolved"],
        )
        _require(key not in group_keys, "duplicate error group returned")
        group_keys.add(key)

        if previous_count is not None:
            _require(count <= previous_count, "groups are not ordered by count")
            if count == previous_count and previous_latest is not None:
                _require(
                    latest <= previous_latest,
                    "groups with equal counts are not ordered newest first",
                )
        previous_count = count
        previous_latest = latest

    for resolved in (True, False):
        filtered_groups = get_top_error_groups(limit=100, resolved=resolved)
        _require(
            bool(filtered_groups),
            f"resolved={resolved} group filter returned no seeded groups",
        )
        _require(
            all(group["resolved"] is resolved for group in filtered_groups),
            f"resolved={resolved} group filter returned mismatched groups",
        )

    with SessionLocal() as session:
        for group in groups[:3]:
            count, latest = session.execute(
                select(func.count(ErrorLog.id), func.max(ErrorLog.created_at)).where(
                    ErrorLog.service_name == group["service_name"],
                    ErrorLog.endpoint == group["endpoint"],
                    ErrorLog.status_code == group["status_code"],
                    ErrorLog.error_message == group["error_message"],
                    ErrorLog.resolved == group["resolved"],
                )
            ).one()
            _require(
                count == group["occurrence_count"],
                "group occurrence_count does not match the database",
            )
            _require(
                latest is not None
                and latest.isoformat() == group["latest_created_at"],
                "group latest_created_at does not match the database",
            )


def _check_error_details(context: dict[str, int]) -> None:
    error_id = context.get("known_error_id")
    if error_id is None:
        raise AssertionError("known error ID was not found by the read check")

    summary = get_recent_errors(limit=100)
    expected = next((row for row in summary if row["id"] == error_id), None)
    if expected is None:
        raise AssertionError("known error ID is missing from filtered recent errors")
    details = get_error_details(error_id)
    if details is None:
        raise AssertionError("get_error_details did not find the known ID")

    for field in (
        "id",
        "service_name",
        "endpoint",
        "status_code",
        "error_message",
        "resolved",
        "resolution_note",
        "created_at",
    ):
        _require(details.get(field) == expected[field], f"details mismatch for {field}")
    _require(
        isinstance(details.get("stack_trace"), str)
        and bool(details["stack_trace"].strip()),
        "known error details have no valid stack_trace",
    )


def _check_limit_clamping() -> None:
    for requested, expected_limit in ((0, 1), (-5, 1), (500, 100)):
        _require(
            _clamp_limit(requested) == expected_limit,
            f"_clamp_limit({requested}) did not return {expected_limit}",
        )
        recent = get_recent_errors(limit=requested)
        groups = get_top_error_groups(limit=requested)
        _require(
            len(recent) <= expected_limit,
            f"get_recent_errors({requested}) exceeded the clamped limit",
        )
        _require(
            len(groups) <= expected_limit,
            f"get_top_error_groups({requested}) exceeded the clamped limit",
        )
        if expected_limit == 1:
            _require(bool(recent), "expected seeded recent rows for clamped limit")
            _require(bool(groups), "expected seeded groups for clamped limit")
            _require(len(recent) == 1, "low recent limit was not clamped to 1")
            _require(len(groups) == 1, "low group limit was not clamped to 1")


def _missing_error_id() -> int:
    with SessionLocal() as session:
        highest_id = session.scalar(select(func.max(ErrorLog.id))) or 0
    return max(999999, highest_id + 1)


def _check_missing_ids(context: dict[str, int]) -> None:
    error_id = _missing_error_id()
    context["missing_error_id"] = error_id

    _require(get_error_details(error_id) is None, "unknown detail ID was not None")
    _require(
        mark_incident_resolved(error_id, "non-mutating missing-ID check") is None,
        "unknown resolution ID was not None",
    )
    _require(
        mcp_server.error_details(error_id)
        == {"found": False, "error_id": error_id},
        "MCP error_details did not return found=False",
    )
    _require(
        mcp_server.resolve_incident(
            error_id=error_id,
            resolution_note="non-mutating missing-ID check",
        )
        == {"found": False, "error_id": error_id},
        "MCP resolve_incident did not return found=False",
    )


def _check_invalid_inputs(context: dict[str, int]) -> None:
    error_id = context.get("missing_error_id")
    if error_id is None:
        raise AssertionError("missing ID was not prepared")

    _expect_value_error(
        "empty search query",
        lambda: search_past_solutions(query=""),
    )
    _expect_value_error(
        "whitespace search query",
        lambda: search_past_solutions(query=" \t "),
    )
    _expect_value_error(
        "empty resolution note",
        lambda: mark_incident_resolved(error_id, ""),
    )
    _expect_value_error(
        "whitespace resolution note",
        lambda: mark_incident_resolved(error_id, " \t "),
    )
    _expect_value_error(
        "whitespace MCP resolution note",
        lambda: mcp_server.resolve_incident(
            error_id=error_id,
            resolution_note=" \t ",
        ),
    )


def _check_safe_resolution(context: dict[str, int]) -> None:
    error_id = context.get("known_error_id")
    if error_id is None:
        raise AssertionError("known error ID was not prepared")

    with SessionLocal() as session:
        row = session.get(ErrorLog, error_id)
        if row is None:
            raise AssertionError("known error row disappeared before resolution test")
        original_resolved = row.resolved
        original_note = row.resolution_note
        original_service = row.service_name
        original_endpoint = row.endpoint
        original_status_code = row.status_code
        original_message = row.error_message
        original_stack_trace = row.stack_trace

    try:
        updated = mark_incident_resolved(error_id, TEMPORARY_RESOLUTION_NOTE)
        if updated is None:
            raise AssertionError("resolution did not find the known error")
        _require(updated["resolved"] is True, "resolution did not mark the error resolved")
        _require(
            updated["resolution_note"] == TEMPORARY_RESOLUTION_NOTE,
            "resolution did not store the temporary note",
        )
        _require(
            isinstance(updated.get("stack_trace"), str),
            "resolution result omitted stack_trace",
        )

        mcp_updated = mcp_server.resolve_incident(
            error_id=error_id,
            resolution_note=TEMPORARY_RESOLUTION_NOTE,
        )
        _require(
            mcp_updated.get("resolved") is True
            and mcp_updated.get("resolution_note") == TEMPORARY_RESOLUTION_NOTE,
            "MCP resolve_incident returned an invalid success result",
        )
    finally:
        with SessionLocal() as session:
            row = session.get(ErrorLog, error_id)
            if row is None:
                raise AssertionError("known error row disappeared during restoration")
            row.resolved = original_resolved
            row.resolution_note = original_note
            session.commit()

    restored = get_error_details(error_id)
    if restored is None:
        raise AssertionError("known error row was not restored")
    _require(
        restored["resolved"] is original_resolved
        and restored["resolution_note"] == original_note,
        "resolved state or resolution_note was not restored",
    )
    _require(
        restored["service_name"] == original_service
        and restored["endpoint"] == original_endpoint
        and restored["status_code"] == original_status_code
        and restored["error_message"] == original_message
        and restored["stack_trace"] == original_stack_trace,
        "resolution changed fields other than resolved and resolution_note",
    )


def _run_check(name: str, check: Callable[[], None]) -> bool:
    try:
        check()
    except AssertionError as error:
        print(f"FAIL  {name}: {error}")
        return False
    print(f"PASS  {name}")
    return True


def main() -> int:
    context: dict[str, int] = {}
    checks: tuple[tuple[str, Callable[[], None]], ...] = (
        ("Recent errors, filters, and ordering", lambda: _check_recent_errors(context)),
        ("Error groups, counts, filters, and ordering", _check_error_groups),
        ("Known error details and stack trace", lambda: _check_error_details(context)),
        ("Limit clamping from 1 through 100", _check_limit_clamping),
        ("Missing IDs and MCP found=False responses", lambda: _check_missing_ids(context)),
        ("Blank and whitespace-only input validation", lambda: _check_invalid_inputs(context)),
        ("Safe incident resolution with state restoration", lambda: _check_safe_resolution(context)),
    )

    print("Sentinel MCP triage and MCP evaluation")
    print(
        "Assumption: seed_logs.py has populated the demo rows, including the "
        "known Redis error."
    )
    results = [_run_check(name, check) for name, check in checks]
    passed = sum(results)
    print(f"\nSummary: {passed}/{len(checks)} checks passed.")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())

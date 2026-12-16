"""Evaluate the live triage API, MCP tool use, SSE, and thread memory."""

import http.client
import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from dotenv import load_dotenv


load_dotenv()

DEFAULT_API_URL = "http://127.0.0.1:8000/triage/stream"
DEFAULT_MCP_SERVER_URL = "http://127.0.0.1:8001/mcp"
API_URL = os.getenv("SENTINEL_API_URL", DEFAULT_API_URL).strip() or DEFAULT_API_URL
MCP_SERVER_URL = (
    os.getenv("MCP_SERVER_URL", DEFAULT_MCP_SERVER_URL).strip()
    or DEFAULT_MCP_SERVER_URL
)
REQUEST_TIMEOUT_SECONDS = 240


class CheckFailure(Exception):
    """A test assertion or expected service failure to report to the user."""


@dataclass(frozen=True)
class SSEEvent:
    event: str
    data: dict[str, object]


@dataclass(frozen=True)
class StreamResponse:
    status_code: int
    content_type: str
    events: list[SSEEvent]
    body: str = ""


@dataclass(frozen=True)
class GroundingTranscript:
    thread_id: str
    response: StreamResponse


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailure(message)


def _api_health_url() -> str:
    parts = urlsplit(API_URL)
    return urlunsplit((parts.scheme, parts.netloc, "/health", "", ""))


def _connection_message(error: BaseException) -> str:
    return (
        f"Could not connect to the triage API at {API_URL}: {error}. "
        "Start the API with `uv run uvicorn sentinel_mcp.api:app "
        "--host 127.0.0.1 --port 8000` and the MCP server with "
        "`uv run python -m sentinel_mcp.mcp_server` "
        f"(expected MCP URL: {MCP_SERVER_URL})."
    )


def _request(payload: dict[str, object]) -> urllib.request.Request:
    return urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )


def _post_for_status(prompt: str) -> tuple[int, str]:
    request = _request({"prompt": prompt})
    try:
        with urllib.request.urlopen(
            request, timeout=REQUEST_TIMEOUT_SECONDS
        ) as response:
            body = response.read().decode("utf-8", errors="replace")
            return response.status, body
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise CheckFailure(_connection_message(error)) from error


def _flush_sse_event(
    events: list[SSEEvent],
    event_name: str | None,
    data_lines: list[str],
) -> None:
    if event_name is None and not data_lines:
        return
    if not data_lines:
        raise CheckFailure("SSE event did not contain a data line")

    try:
        payload = json.loads("\n".join(data_lines))
    except json.JSONDecodeError as error:
        raise CheckFailure(f"SSE data was not valid JSON: {error}") from error
    if not isinstance(payload, dict):
        raise CheckFailure("SSE data payload must be a JSON object")
    events.append(SSEEvent(event_name or "message", payload))


def _parse_sse_lines(lines: Iterable[bytes]) -> list[SSEEvent]:
    events: list[SSEEvent] = []
    event_name: str | None = None
    data_lines: list[str] = []

    for raw_line in lines:
        line = raw_line.decode("utf-8").rstrip("\r\n")
        if not line:
            _flush_sse_event(events, event_name, data_lines)
            event_name = None
            data_lines = []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event_name = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:") :].lstrip())

    _flush_sse_event(events, event_name, data_lines)
    return events


def _post_stream(prompt: str, thread_id: str) -> StreamResponse:
    request = _request({"prompt": prompt, "thread_id": thread_id})
    try:
        response = urllib.request.urlopen(
            request, timeout=REQUEST_TIMEOUT_SECONDS
        )
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        return StreamResponse(
            error.code,
            error.headers.get("Content-Type", ""),
            [],
            body,
        )
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise CheckFailure(_connection_message(error)) from error

    with response:
        content_type = response.headers.get("Content-Type", "")
        try:
            events = _parse_sse_lines(response)
        except (OSError, http.client.HTTPException) as error:
            raise CheckFailure(
                f"The SSE stream ended unexpectedly: {error}. "
                + _connection_message(error)
            ) from error
        return StreamResponse(response.status, content_type, events)


def _check_health() -> None:
    request = urllib.request.Request(_api_health_url(), method="GET")
    try:
        with urllib.request.urlopen(
            request, timeout=REQUEST_TIMEOUT_SECONDS
        ) as response:
            _require(response.status == 200, "API /health did not return HTTP 200")
    except urllib.error.HTTPError as error:
        raise CheckFailure(
            f"API health endpoint returned HTTP {error.code}."
        ) from error
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise CheckFailure(_connection_message(error)) from error


def _check_validation() -> None:
    for prompt in ("", "   "):
        status_code, body = _post_for_status(prompt)
        _require(
            status_code == 422,
            f"prompt={prompt!r} returned HTTP {status_code}, expected 422; "
            f"response: {body[:300]}",
        )


def _error_event_message(events: list[SSEEvent]) -> str | None:
    for event in events:
        if event.event == "error":
            message = event.data.get("message", "unspecified stream error")
            error_type = event.data.get("error_type")
            if error_type:
                message = f"{message} ({error_type})"
            if "GOOGLE_API_KEY" in str(message):
                return (
                    f"{message} Configure GOOGLE_API_KEY or GEMINI_API_KEY "
                    "in the API environment."
                )
            if not any(
                candidate.event == "status"
                and candidate.data.get("status") == "connected"
                for candidate in events
            ):
                return (
                    f"{message} The API did not connect to MCP; check that "
                    f"the server is running at {MCP_SERVER_URL} and that "
                    "MCP_SERVER_URL in the API environment matches."
                )
            return str(message)
    return None


def _check_stream_complete(
    response: StreamResponse, thread_id: str
) -> dict[str, object]:
    _require(
        response.status_code == 200,
        f"triage request returned HTTP {response.status_code}: "
        f"{response.body[:300]}",
    )
    _require(
        "text/event-stream" in response.content_type.lower(),
        f"expected text/event-stream, received {response.content_type!r}",
    )
    error_message = _error_event_message(response.events)
    _require(error_message is None, f"SSE stream reported an error: {error_message}")
    _require(bool(response.events), "SSE stream returned no events")
    _require(
        response.events[-1].event == "done",
        "terminal SSE event was not done",
    )
    done = response.events[-1].data
    _require(done.get("status") == "complete", f"done event was {done!r}")
    _require(
        done.get("thread_id") == thread_id,
        "done event returned a different thread_id",
    )
    return done


def _grounding_prompt() -> str:
    return (
        "Use the recent_errors MCP tool for service_name orders-api with "
        "resolved set to false. Then use find_past_solutions to look up "
        "'PostgreSQL connection pool exhausted'. Tell me "
        "whether this incident is unresolved and summarize the fix from the "
        "tool results. Do not call resolve_incident or mark anything resolved."
    )


def _check_sse_lifecycle(
    state: dict[str, GroundingTranscript],
) -> None:
    thread_id = f"eval-lifecycle-{uuid4().hex}"
    response = _post_stream(_grounding_prompt(), thread_id)
    state["grounding"] = GroundingTranscript(thread_id, response)
    _check_stream_complete(response, thread_id)

    event_names = [event.event for event in response.events]
    _require(
        event_names[0] == "status"
        and response.events[0].data.get("status") == "connected",
        "first event was not status connected",
    )
    for required_event in ("tool_call", "tool_result", "token"):
        _require(
            required_event in event_names,
            f"stream did not contain a {required_event} event",
        )

    allowed_events = {
        "status",
        "tool_call",
        "tool_result",
        "token",
        "done",
        "error",
    }
    _require(
        set(event_names).issubset(allowed_events),
        "stream contained an unexpected SSE event type",
    )

    tools = response.events[0].data.get("tools")
    _require(isinstance(tools, list), "connected status omitted the tool list")
    _require(
        {"recent_errors", "find_past_solutions"}.issubset(set(tools)),
        "MCP server did not advertise the expected triage tools",
    )


def _tool_event_names(events: list[SSEEvent], event_type: str) -> set[str]:
    names = {
        event.data.get("name")
        for event in events
        if event.event == event_type and isinstance(event.data.get("name"), str)
    }
    return names


def _streamed_text(events: list[SSEEvent]) -> str:
    return "".join(
        text
        for event in events
        if event.event == "token"
        and isinstance((text := event.data.get("text")), str)
    )


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower().replace("`", "")


def _normalized_payload_text(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str).lower()
    for _ in range(3):
        text = text.replace('\\"', '"').replace("\\\\", "\\")
    return text


def _check_grounding(state: dict[str, GroundingTranscript]) -> None:
    transcript = state.get("grounding")
    if transcript is None:
        raise CheckFailure("grounding stream was unavailable after the lifecycle check")
    response = transcript.response
    _check_stream_complete(response, transcript.thread_id)

    tool_calls = _tool_event_names(response.events, "tool_call")
    tool_results = _tool_event_names(response.events, "tool_result")
    _require(
        {"recent_errors", "find_past_solutions"}.issubset(tool_calls),
        f"agent did not call both expected MCP tools: {sorted(tool_calls)}",
    )
    _require(
        {"recent_errors", "find_past_solutions"}.issubset(tool_results),
        "expected MCP tool results were not streamed",
    )
    _require(
        "resolve_incident" not in tool_calls,
        "agent called resolve_incident despite being told not to resolve",
    )

    recent_call = next(
        event
        for event in response.events
        if event.event == "tool_call" and event.data.get("name") == "recent_errors"
    )
    recent_arguments = recent_call.data.get("arguments")
    _require(
        isinstance(recent_arguments, dict)
        and recent_arguments.get("service_name") == "orders-api"
        and recent_arguments.get("resolved") is False,
        "recent_errors was not called with the requested service and unresolved filter",
    )

    recent_output = next(
        (
            event.data.get("output")
            for event in response.events
            if event.event == "tool_result"
            and event.data.get("name") == "recent_errors"
        ),
        None,
    )
    recent_text = _normalized_payload_text(recent_output)
    _require(
        "postgresql connection pool exhausted" in recent_text
        and re.search(r"""["']resolved["']\s*:\s*false\b""", recent_text),
        "recent_errors result did not ground an unresolved PostgreSQL incident",
    )
    solution_output = next(
        (
            event.data.get("output")
            for event in response.events
            if event.event == "tool_result"
            and event.data.get("name") == "find_past_solutions"
        ),
        None,
    )
    solution_text = _normalized_payload_text(solution_output)
    _require(
        "postgresql connection pool exhausted" in solution_text
        and any(word in solution_text for word in ("pool", "connection", "timeout")),
        "find_past_solutions result did not contain a relevant fix",
    )

    answer = _streamed_text(response.events)
    normalized_answer = _normalize_text(answer)
    _require(
        "unresolved" in normalized_answer
        or re.search(
            r"\bnot\s+(?:(?:been|yet)\s+)?resolved\b|\bremains?\s+open\b",
            normalized_answer,
        )
        is not None,
        "agent did not state that the incident remains unresolved",
    )
    resolved_claims = (
        r"\b(?:incident|issue|error)\s+(?:is|has been|was)\s+resolved\b",
        r"\bmarked\s+(?:as\s+)?resolved\b",
        r"\bresolved\s+successfully\b",
    )
    _require(
        not any(re.search(pattern, normalized_answer) for pattern in resolved_claims),
        "agent falsely claimed the incident was resolved",
    )
    _require(
        ("postgres" in normalized_answer or "database" in normalized_answer)
        and any(word in normalized_answer for word in ("pool", "connection", "timeout")),
        "agent response omitted the incident or its relevant fix",
    )


def _check_thread_memory() -> None:
    thread_id = f"eval-memory-{uuid4().hex}"
    marker = f"MEMORY-{uuid4().hex[:12].upper()}"
    first_prompt = (
        f"Remember this exact reference code {marker} and the endpoint "
        "POST /api/orders for this conversation. Reply acknowledging both. "
        "Do not call any tools."
    )
    first_response = _post_stream(first_prompt, thread_id)
    _check_stream_complete(first_response, thread_id)

    first_text = _normalize_text(_streamed_text(first_response.events))
    _require(marker.lower() in first_text, "first turn did not echo the reference code")
    _require(
        "post /api/orders" in first_text,
        "first turn did not echo the endpoint",
    )

    second_response = _post_stream(
        "What exact reference code and endpoint did I ask you to remember? "
        "Answer using the earlier conversation.",
        thread_id,
    )
    _check_stream_complete(second_response, thread_id)
    second_text = _normalize_text(_streamed_text(second_response.events))
    _require(
        marker.lower() in second_text and "post /api/orders" in second_text,
        "follow-up did not preserve the first turn's reference code and endpoint",
    )


def _run_check(name: str, check: Callable[[], None]) -> bool:
    try:
        check()
    except CheckFailure as error:
        print(f"FAIL  {name}: {error}")
        return False
    print(f"PASS  {name}")
    return True


def main() -> int:
    print("Sentinel MCP agent and API evaluation")
    print(f"  API: {API_URL}")
    print(f"  MCP: {MCP_SERVER_URL}")

    try:
        _check_health()
    except CheckFailure as error:
        print(f"\nAPI preflight failed: {error}")
        check_names = (
            "API input validation (422)",
            "SSE event lifecycle and MCP integration",
            "Agent grounding and unresolved-incident safety",
            "Multi-turn thread_id memory",
        )
        for name in check_names:
            print(f"FAIL  {name}: API is unavailable")
        print(f"\nSummary: 0/{len(check_names)} checks passed.")
        return 1

    state: dict[str, GroundingTranscript] = {}
    checks: tuple[tuple[str, Callable[[], None]], ...] = (
        ("API input validation (422)", _check_validation),
        (
            "SSE event lifecycle and MCP integration",
            lambda: _check_sse_lifecycle(state),
        ),
        (
            "Agent grounding and unresolved-incident safety",
            lambda: _check_grounding(state),
        ),
        ("Multi-turn thread_id memory", _check_thread_memory),
    )
    results = [_run_check(name, check) for name, check in checks]
    passed = sum(results)
    print(f"\nSummary: {passed}/{len(checks)} checks passed.")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())

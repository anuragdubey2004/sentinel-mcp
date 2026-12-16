from fastmcp import FastMCP

from sentinel_mcp.triage import (
    get_error_details,
    get_recent_errors,
    get_top_error_groups,
    mark_incident_resolved,
    search_past_solutions,
)


mcp = FastMCP("sentinel-mcp")


@mcp.tool()
def recent_errors(
    limit: int = 10,
    service_name: str | None = None,
    resolved: bool | None = None,
) -> list[dict]:
    """Use to inspect recent backend errors, optionally filtered by service or status."""
    return get_recent_errors(
        limit=limit, service_name=service_name, resolved=resolved
    )


@mcp.tool()
def top_error_groups(limit: int = 5, resolved: bool | None = None) -> list[dict]:
    """Use to find recurring error patterns and prioritize incident response."""
    return get_top_error_groups(limit=limit, resolved=resolved)


@mcp.tool()
def error_details(error_id: int) -> dict:
    """Use to retrieve a specific error log, including its stack trace."""
    error = get_error_details(error_id=error_id)
    if error is None:
        return {"found": False, "error_id": error_id}
    return error


@mcp.tool()
def resolve_incident(error_id: int, resolution_note: str) -> dict:
    """Use after an incident is fixed to mark its error log resolved with a note."""
    error = mark_incident_resolved(
        error_id=error_id, resolution_note=resolution_note
    )
    if error is None:
        return {"found": False, "error_id": error_id}
    return error


@mcp.tool()
def find_past_solutions(
    query: str, top_k: int = 5, candidate_k: int = 12
) -> list[dict]:
    """Use to find and rerank past fixes relevant to a new backend incident."""
    return search_past_solutions(
        query=query, top_k=top_k, candidate_k=candidate_k
    )


def main() -> None:
    # FastMCP 4.x accepts HTTP bind and path settings when the server runs.
    mcp.run(
        transport="streamable-http",
        host="127.0.0.1",
        port=8001,
        path="/mcp",
    )


if __name__ == "__main__":
    main()

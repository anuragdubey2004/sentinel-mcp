from sqlalchemy import select

from sentinel_mcp.database import SessionLocal
from sentinel_mcp.embeddings import embed_document
from sentinel_mcp.models import PastSolution


SOLUTIONS = [
    {
        "error_pattern": "Redis connection timed out",
        "root_cause": "The Redis connection pool was undersized for concurrent request volume, causing callers to wait until their connection timeout.",
        "fix_steps": "Increase the pool limit based on peak concurrency; set bounded connect and read timeouts; close connections reliably; monitor pool saturation and Redis latency.",
        "service_tag": "orders-api",
    },
    {
        "error_pattern": "PostgreSQL connection pool exhausted",
        "root_cause": "Long-running transactions and sessions not being returned to the pool exhausted the API's available database connections.",
        "fix_steps": "Ensure every session is closed in a finally block or context manager; shorten transaction scope; tune pool size and overflow to database limits; alert on checked-out connection count.",
        "service_tag": "orders-api",
    },
    {
        "error_pattern": "HTTP 429 rate limit exceeded",
        "root_cause": "The service exceeded the upstream API's per-minute quota because requests were retried immediately without accounting for rate-limit headers.",
        "fix_steps": "Honor Retry-After and rate-limit reset headers; add exponential backoff with jitter; cap retries; queue non-urgent requests and track quota usage.",
        "service_tag": "billing-api",
    },
    {
        "error_pattern": "JWT token expired or invalid",
        "root_cause": "Requests used expired access tokens or tokens signed with a key that no longer matched the verifier configuration.",
        "fix_steps": "Refresh access tokens through the configured refresh flow; synchronize issuer and audience settings; support the active key ID during rotation; reject invalid tokens with a clear 401 response.",
        "service_tag": "auth-api",
    },
    {
        "error_pattern": "Upstream payment API request timed out",
        "root_cause": "The payment provider response exceeded the application's request timeout during elevated upstream latency.",
        "fix_steps": "Set a bounded connect and response timeout; retry only idempotent operations with exponential backoff; use idempotency keys for payment creation; alert on provider latency and timeout rates.",
        "service_tag": "billing-api",
    },
    {
        "error_pattern": "JSON request schema validation failed",
        "root_cause": "A client sent a payload with a missing required field and a string value where the API contract requires an integer.",
        "fix_steps": "Validate request bodies at the API boundary; return field-specific 422 details; update the client payload to match the published schema; add a contract test for the affected endpoint.",
        "service_tag": "orders-api",
    },
]


def seed_solutions() -> int:
    added = 0
    with SessionLocal() as session:
        for solution in SOLUTIONS:
            existing_id = session.scalar(
                select(PastSolution.id).where(
                    PastSolution.error_pattern == solution["error_pattern"]
                )
            )
            if existing_id is not None:
                continue

            search_text = (
                f"Error pattern: {solution['error_pattern']}\n"
                f"Service: {solution['service_tag']}\n"
                f"Root cause: {solution['root_cause']}\n"
                f"Fix steps: {solution['fix_steps']}"
            )
            session.add(
                PastSolution(
                    error_pattern=solution["error_pattern"],
                    root_cause=solution["root_cause"],
                    fix_steps=solution["fix_steps"],
                    service_tag=solution["service_tag"],
                    search_text=search_text,
                    embedding=embed_document(search_text),
                )
            )
            session.commit()
            added += 1

    return added


if __name__ == "__main__":
    print(f"Added {seed_solutions()} solutions.")

from functools import lru_cache
import math
from typing import Any

from flashrank import Ranker, RerankRequest
from sqlalchemy import func, select

from sentinel_mcp.database import SessionLocal
from sentinel_mcp.embeddings import embed_query
from sentinel_mcp.models import ErrorLog, PastSolution


# Keep limit and top_k values safely between 1 and 100.
def _clamp_limit(limit: int) -> int:
    return max(1, min(limit, 100))


# Convert an ErrorLog row into a plain dict, optionally including its stack trace.
def _serialize_error(
    error: ErrorLog, *, include_stack_trace: bool = False
) -> dict[str, object]:
    result: dict[str, object] = {
        "id": error.id,
        "service_name": error.service_name,
        "endpoint": error.endpoint,
        "status_code": error.status_code,
        "error_message": error.error_message,
        "resolved": error.resolved,
        "resolution_note": error.resolution_note,
        "created_at": error.created_at.isoformat(),
    }
    if include_stack_trace:
        result["stack_trace"] = error.stack_trace
    return result


# Fetch latest errors with optional service and resolved filters, newest first.
def get_recent_errors(
    limit: int = 10,
    service_name: str | None = None,
    resolved: bool | None = None,
) -> list[dict]:
    """Return the most recent error logs, optionally filtered by service or status."""
    statement = select(ErrorLog).order_by(
        ErrorLog.created_at.desc(), ErrorLog.id.desc()
    )
    clean_service_name = service_name.strip() if service_name is not None else None
    if clean_service_name:
        statement = statement.where(ErrorLog.service_name == clean_service_name)
    if resolved is not None:
        statement = statement.where(ErrorLog.resolved == resolved)
    statement = statement.limit(_clamp_limit(limit))

    with SessionLocal() as session:
        errors = session.scalars(statement).all()
        return [_serialize_error(error) for error in errors]


# Group matching error logs by pattern and status, ordered by count and latest time.
def get_top_error_groups(
    limit: int = 5, resolved: bool | None = None
) -> list[dict]:
    """Group recurring errors and return their counts and most recent occurrence."""
    occurrence_count = func.count(ErrorLog.id).label("occurrence_count")
    latest_created_at = func.max(ErrorLog.created_at).label("latest_created_at")
    statement = select(
        ErrorLog.service_name,
        ErrorLog.endpoint,
        ErrorLog.status_code,
        ErrorLog.error_message,
        ErrorLog.resolved,
        occurrence_count,
        latest_created_at,
    )
    if resolved is not None:
        statement = statement.where(ErrorLog.resolved == resolved)
    statement = (
        statement.group_by(
            ErrorLog.service_name,
            ErrorLog.endpoint,
            ErrorLog.status_code,
            ErrorLog.error_message,
            ErrorLog.resolved,
        )
        .order_by(occurrence_count.desc(), latest_created_at.desc())
        .limit(_clamp_limit(limit))
    )

    with SessionLocal() as session:
        rows = session.execute(statement).all()
        return [
            {
                "service_name": row.service_name,
                "endpoint": row.endpoint,
                "status_code": row.status_code,
                "error_message": row.error_message,
                "resolved": row.resolved,
                "occurrence_count": row.occurrence_count,
                "latest_created_at": (
                    row.latest_created_at.isoformat()
                    if row.latest_created_at is not None
                    else None
                ),
            }
            for row in rows
        ]


# Return full details and stack trace for one error ID, or None if not found.
def get_error_details(error_id: int) -> dict | None:
    """Return one error log with its stack trace, or None when it does not exist."""
    with SessionLocal() as session:
        error = session.get(ErrorLog, error_id)
        if error is None:
            return None
        return _serialize_error(error, include_stack_trace=True)


# Mark an error as resolved with a non-empty note and return updated details.
def mark_incident_resolved(
    error_id: int, resolution_note: str
) -> dict | None:
    """Mark an error resolved and return its updated details."""
    clean_note = resolution_note.strip()
    if not clean_note:
        raise ValueError("resolution_note must not be empty")

    with SessionLocal() as session:
        error = session.get(ErrorLog, error_id)
        if error is None:
            return None

        error.resolved = True
        error.resolution_note = clean_note
        session.commit()
        return _serialize_error(error, include_stack_trace=True)


# Cache and reuse a single local FlashRank reranker instance across calls.
@lru_cache(maxsize=1)
def _get_ranker() -> Ranker:
    return Ranker()


# Run full-text and vector search, fuse ranks with RRF, and rerank top fixes via FlashRank.
def search_past_solutions(
    query: str, top_k: int = 5, candidate_k: int = 12
) -> list[dict]:
    """Fuse full-text and vector matches, then rerank the candidates locally."""
    clean_query = query.strip()
    if not clean_query:
        raise ValueError("query must not be empty")

    top_k = _clamp_limit(top_k)
    candidate_k = _clamp_limit(candidate_k)
    query_vector = embed_query(clean_query)

    search_vector = func.to_tsvector("english", PastSolution.search_text)
    text_query = func.plainto_tsquery("english", clean_query)
    text_rank = func.ts_rank_cd(search_vector, text_query)
    solution_columns = (
        PastSolution.id,
        PastSolution.error_pattern,
        PastSolution.root_cause,
        PastSolution.fix_steps,
        PastSolution.service_tag,
        PastSolution.search_text,
    )

    with SessionLocal() as session:
        text_statement = (
            select(*solution_columns, text_rank.label("text_rank"))
            .where(search_vector.op("@@")(text_query))
            .order_by(text_rank.desc())
            .limit(candidate_k)
        )
        text_rows = session.execute(text_statement).all()

        cosine_distance = PastSolution.embedding.cosine_distance(query_vector)
        vector_statement = (
            select(*solution_columns, cosine_distance.label("cosine_distance"))
            .where(PastSolution.embedding.is_not(None))
            .order_by(cosine_distance.asc())
            .limit(candidate_k)
        )
        vector_rows = session.execute(vector_statement).all()

    candidates: dict[int, dict[str, Any]] = {}
    for rows in (text_rows, vector_rows):
        for rank, row in enumerate(rows, start=1):
            candidate = candidates.get(row.id)
            if candidate is None:
                candidate = {
                    "id": row.id,
                    "error_pattern": row.error_pattern,
                    "root_cause": row.root_cause,
                    "fix_steps": row.fix_steps,
                    "service_tag": row.service_tag,
                    "search_text": row.search_text,
                    "rrf_score": 0.0,
                }
                candidates[row.id] = candidate
            candidate["rrf_score"] += 1.0 / (60 + rank)

    if not candidates:
        return []

    passages = [
        {"id": candidate["id"], "text": candidate["search_text"]}
        for candidate in candidates.values()
    ]
    reranked_passages = _get_ranker().rerank(
        RerankRequest(query=clean_query, passages=passages)
    )

    reranked_candidates: list[dict[str, Any]] = []
    seen_candidate_ids: set[int] = set()
    for passage in reranked_passages:
        candidate_id = passage.get("id")
        score = passage.get("score")
        if (
            isinstance(candidate_id, bool)
            or not isinstance(candidate_id, int)
            or score is None
        ):
            raise RuntimeError("FlashRank returned a passage without an id or score")
        if candidate_id in seen_candidate_ids:
            raise RuntimeError("FlashRank returned a duplicate solution candidate")
        seen_candidate_ids.add(candidate_id)
        candidate = candidates.get(candidate_id)
        if candidate is None:
            raise RuntimeError("FlashRank returned an unknown solution candidate")

        rerank_score = float(score)
        if not math.isfinite(rerank_score):
            raise RuntimeError("FlashRank returned a non-finite score")
        candidate["rerank_score"] = rerank_score
        reranked_candidates.append(candidate)

    return sorted(
        reranked_candidates,
        key=lambda candidate: candidate["rerank_score"],
        reverse=True,
    )[:top_k]

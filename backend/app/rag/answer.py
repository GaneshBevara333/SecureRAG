import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional

from langchain_core.messages import SystemMessage, HumanMessage
from sqlalchemy.orm import Session

from app.retrieval.search import retrieve_chunks, SearchResult, collect_timings
from app.llm.prompts import SYSTEM_PROMPT, format_context, build_rag_prompt
from app.llm import providers
from app.rag.history import clean_history, format_history, rewrite_question

logger = logging.getLogger(__name__)

NOT_FOUND_TEXT = "not found in your documents"


def release_db_connection(db: Session) -> None:
    """End the current (read-only) transaction so the connection goes back to the pool.

    Called before any slow LLM call: otherwise a request keeps one pooled connection checked out
    for the whole time the model is thinking or streaming, and a handful of simultaneous chats
    would exhaust the pool.
    """
    db.commit()


class LLMUnavailableError(RuntimeError):
    """Raised when every configured LLM provider fails to produce an answer."""


@dataclass
class PreparedAnswer:
    """Everything needed to call the LLM: retrieved chunks plus the finished prompt."""

    question: str
    chunks: List[SearchResult]
    messages: list
    prompt_str: str
    start_time: float
    timings: Dict[str, float] = field(default_factory=dict)  # per-stage milliseconds


def _content_to_text(content: Any) -> str:
    """Normalize LLM message content (a string, or a list of text blocks) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts)
    return str(content)


def prepare_answer(
    db: Session,
    question: str,
    org_id: Optional[str] = None,
    user_id: Optional[str] = None,
    is_admin: bool = False,
    team_ids: Optional[List[str]] = None,
    retrieval_mode: str = "hybrid+rerank",
    top_k: Optional[int] = None,
    history: Optional[List[Dict[str, Any]]] = None,
) -> PreparedAnswer:
    """Retrieve ACL-filtered chunks (using conversation memory) and build the LLM prompt."""
    start_time = time.perf_counter()
    timings: Dict[str, float] = {}

    # Conversation memory: turn follow-ups ("make questions from it") into a standalone search query
    recent_history = clean_history(history)
    if recent_history:
        release_db_connection(db)  # the rewrite is an LLM call; don't hold a connection during it
        rewrite_start = time.perf_counter()
        search_query = rewrite_question(question, recent_history)
        timings["rewrite_ms"] = round((time.perf_counter() - rewrite_start) * 1000.0, 1)
    else:
        search_query = question

    retrieval_start = time.perf_counter()
    with collect_timings() as stage_timings:
        chunks: List[SearchResult] = retrieve_chunks(
            db=db,
            query=search_query,
            org_id=org_id,
            user_id=user_id,
            is_admin=is_admin,
            team_ids=team_ids,
            retrieval_mode=retrieval_mode,
            top_k=top_k,
        )
    timings.update(stage_timings)
    timings["retrieval_ms"] = round((time.perf_counter() - retrieval_start) * 1000.0, 1)
    release_db_connection(db)  # retrieval is done; the LLM call below must not hold a connection

    context_str = format_context(chunks)
    prompt_str = build_rag_prompt(question, context_str, format_history(recent_history))
    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=prompt_str),
    ]
    return PreparedAnswer(
        question=question,
        chunks=chunks,
        messages=messages,
        prompt_str=prompt_str,
        start_time=start_time,
        timings=timings,
    )


def _not_found_result(prep: PreparedAnswer) -> Dict[str, Any]:
    latency_ms = (time.perf_counter() - prep.start_time) * 1000.0
    return {
        "answer": NOT_FOUND_TEXT,
        "citations": [],
        "latency_ms": round(latency_ms, 2),
        "cache_hit": False,
        "provider": "none",
        "retrieved_chunk_ids": [],
        "scores": [],
        "prompt_tokens": max(1, (len(SYSTEM_PROMPT) + len(prep.question)) // 4),
        "completion_tokens": max(1, len(NOT_FOUND_TEXT) // 4),
        "timings": {**prep.timings, "total_ms": round(latency_ms, 1)},
    }


def _finish(prep: PreparedAnswer, answer_text: str, response: Any, llm: Any) -> Dict[str, Any]:
    """Build the final result dict (citations, token counts, provider) from an LLM response."""
    latency_ms = (time.perf_counter() - prep.start_time) * 1000.0

    prompt_tokens = 0
    completion_tokens = 0
    if response is not None:
        usage = getattr(response, "usage_metadata", None)
        if usage:
            prompt_tokens = usage.get("input_tokens", 0)
            completion_tokens = usage.get("output_tokens", 0)
        if not prompt_tokens:
            meta = getattr(response, "response_metadata", None)
            if meta:
                token_usage = meta.get("token_usage", {})
                if token_usage:
                    prompt_tokens = token_usage.get("prompt_tokens", 0)
                    completion_tokens = token_usage.get("completion_tokens", 0)

    if prompt_tokens == 0:
        prompt_tokens = max(1, (len(SYSTEM_PROMPT) + len(prep.prompt_str)) // 4)
    if completion_tokens == 0:
        completion_tokens = max(1, len(answer_text) // 4)

    if answer_text.strip().lower() == NOT_FOUND_TEXT:
        citations = []
    else:
        citations = [
            {
                "chunk_id": c.chunk_id,
                "document_id": c.document_id,
                "filename": c.filename,
                "page": c.page,
                "chunk_index": c.chunk_index,
                "score": round(c.score, 4),
            }
            for c in prep.chunks
        ]

    timings = {**prep.timings, "total_ms": round(latency_ms, 1)}
    logger.info("rag_timings %s", timings)  # per-stage milliseconds; never logs the question text

    return {
        "answer": answer_text,
        "citations": citations,
        "latency_ms": round(latency_ms, 2),
        "cache_hit": False,
        "provider": providers.determine_provider(response, llm),
        "retrieved_chunk_ids": [c.chunk_id for c in prep.chunks],
        "scores": [c.score for c in prep.chunks],
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "timings": timings,
    }


def generate_rag_answer(
    db: Session,
    question: str,
    org_id: Optional[str] = None,
    user_id: Optional[str] = None,
    is_admin: bool = False,
    team_ids: Optional[List[str]] = None,
    retrieval_mode: str = "hybrid+rerank",
    top_k: Optional[int] = None,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Retrieve relevant chunks with ACL enforcement and generate grounded answer with citations."""
    prep = prepare_answer(
        db, question, org_id, user_id, is_admin, team_ids, retrieval_mode, top_k, history
    )
    if not prep.chunks:
        return _not_found_result(prep)

    llm_start = time.perf_counter()
    try:
        llm = providers.get_llm()
        response = llm.invoke(prep.messages)
    except Exception as exc:
        logger.exception("LLM call failed")
        raise LLMUnavailableError(f"{type(exc).__name__}: {exc}") from exc
    prep.timings["llm_ms"] = round((time.perf_counter() - llm_start) * 1000.0, 1)

    answer_text = _content_to_text(response.content)
    if not answer_text.strip():
        raise LLMUnavailableError("The model returned an empty answer")
    return _finish(prep, answer_text, response, llm)


def stream_prepared_answer(prep: PreparedAnswer) -> Iterator[Dict[str, Any]]:
    """Stream the LLM's answer for an already prepared prompt.

    Yields {"type": "token", "text": ...} for each piece, then one final
    {"type": "result", "result": {...}} with citations, latency and token counts.
    """
    if not prep.chunks:
        yield {"type": "token", "text": NOT_FOUND_TEXT}
        yield {"type": "result", "result": _not_found_result(prep)}
        return

    parts: List[str] = []
    merged = None
    llm = None
    llm_start = time.perf_counter()
    try:
        llm = providers.get_llm()
        for chunk in llm.stream(prep.messages):
            text = _content_to_text(chunk.content)
            if text:
                if not parts:
                    prep.timings["llm_first_token_ms"] = round((time.perf_counter() - llm_start) * 1000.0, 1)
                parts.append(text)
                yield {"type": "token", "text": text}
            try:
                merged = chunk if merged is None else merged + chunk
            except Exception:
                merged = chunk  # some chunk types can't be merged; keep the latest for metadata
    except Exception as exc:
        logger.exception("LLM streaming failed")
        raise LLMUnavailableError(f"{type(exc).__name__}: {exc}") from exc

    prep.timings["llm_ms"] = round((time.perf_counter() - llm_start) * 1000.0, 1)
    answer_text = "".join(parts)
    if not answer_text.strip():
        raise LLMUnavailableError("The model returned an empty answer")
    yield {"type": "result", "result": _finish(prep, answer_text, merged, llm)}


def stream_rag_answer(
    db: Session,
    question: str,
    org_id: Optional[str] = None,
    user_id: Optional[str] = None,
    is_admin: bool = False,
    team_ids: Optional[List[str]] = None,
    retrieval_mode: str = "hybrid+rerank",
    top_k: Optional[int] = None,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Iterator[Dict[str, Any]]:
    """Same pipeline as generate_rag_answer, but yields the answer piece by piece."""
    prep = prepare_answer(
        db, question, org_id, user_id, is_admin, team_ids, retrieval_mode, top_k, history
    )
    yield from stream_prepared_answer(prep)

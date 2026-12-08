import json
import logging
from datetime import datetime
from typing import Dict, Optional, List, Literal
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.db.models import QueryLog
from app.rag.answer import generate_rag_answer, stream_rag_answer, LLMUnavailableError
from app.rag.compare import CompareDocumentsError, load_accessible_documents, stream_comparison
from app.auth.deps import get_current_user_or_api_key, CurrentUser
from app.auth.rate_limit import rate_limiter
from app.llm.cache import get_cached_response, set_cached_response

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/query", tags=["query"])

LLM_FAILED_MESSAGE = (
    "The language model request failed. Check GROQ_API_KEY / GEMINI_API_KEY "
    "and model names in your .env, then retry. ({detail})"
)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=8000)


class CompareRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000, description="What to compare, e.g. 'leave policy'")
    document_ids: List[str] = Field(..., min_length=2, max_length=3, description="2 to 3 documents to compare")
    retrieval_mode: str = Field("hybrid+rerank", description="'dense', 'hybrid', or 'hybrid+rerank'")


class QueryRequest(BaseModel):
    question: str = Field(..., description="The user question to answer")
    mode: str = Field("standard", description="Reserved; only 'standard' is supported")
    retrieval_mode: str = Field("hybrid+rerank", description="'dense', 'hybrid', or 'hybrid+rerank'")
    history: List[ChatTurn] = Field(
        default_factory=list,
        max_length=20,
        description="Recent chat turns (oldest first) so follow-up questions like 'explain it more' work",
    )


class CitationItem(BaseModel):
    chunk_id: str
    document_id: str
    filename: Optional[str] = None
    page: Optional[int] = None
    chunk_index: int
    score: float


class QueryResponse(BaseModel):
    answer: str
    citations: List[CitationItem]
    latency_ms: float
    cache_hit: bool = False
    query_log_id: Optional[str] = None
    timings: Optional[Dict[str, float]] = None  # per-stage milliseconds (not set for cache hits)


class QueryLogItem(BaseModel):
    id: str
    org_id: str
    user_id: str
    question: str
    answer: str
    retrieved_chunk_ids: List[str] = []
    scores: List[float] = []
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    provider: str
    cache_hit: bool
    mode: str
    created_at: datetime


@router.post("", response_model=QueryResponse)
def run_query(
    payload: QueryRequest,
    current_user: CurrentUser = Depends(get_current_user_or_api_key),
    db: Session = Depends(get_db),
):
    """
    Answer question over documents with retrieval-time access control,
    per-user rate limiting, API-key/JWT auth, and query logging with token counts.
    """
    # 1. Enforce per-user token bucket rate limiting (raises 429 with Retry-After)
    rate_limiter.check(current_user.id)

    # 2. Check response cache keyed by sha256(user_id + normalized question + corpus_version)
    # Follow-up questions depend on the conversation, so the cache (keyed by question text only) is skipped for them.
    has_history = bool(payload.history)
    cached = None
    timings = None
    if not has_history:
        cached = get_cached_response(
            db=db,
            user_id=current_user.id,
            org_id=current_user.org_id,
            question=payload.question,
        )

    if cached:
        answer = cached["answer"]
        citations = cached["citations"]
        latency_ms = 1.0
        cache_hit = True
        provider = "cache"
        prompt_tokens = 0
        completion_tokens = 0
        retrieved_chunk_ids = [c["chunk_id"] for c in citations if isinstance(c, dict) and "chunk_id" in c]
        scores = [c["score"] for c in citations if isinstance(c, dict) and "score" in c]
    else:
        # 3. Execute RAG answer generation with ACL filter inside retrieval
        try:
            result = generate_rag_answer(
                db=db,
                question=payload.question,
                org_id=current_user.org_id,
                user_id=current_user.id,
                is_admin=(current_user.role == "admin"),
                team_ids=current_user.team_ids,
                retrieval_mode=payload.retrieval_mode,
                history=[t.model_dump() for t in payload.history],
            )
        except LLMUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=LLM_FAILED_MESSAGE.format(detail=str(exc)[:200]),
            )
        answer = result["answer"]
        citations = result["citations"]
        latency_ms = result["latency_ms"]
        cache_hit = False
        provider = result.get("provider", "groq")
        prompt_tokens = result.get("prompt_tokens", 0)
        completion_tokens = result.get("completion_tokens", 0)
        retrieved_chunk_ids = result.get("retrieved_chunk_ids", [])
        scores = result.get("scores", [])
        timings = result.get("timings")

        # Store response in cache for the user's current corpus_version (standalone questions only)
        if not has_history:
            set_cached_response(
                db=db,
                user_id=current_user.id,
                org_id=current_user.org_id,
                question=payload.question,
                answer=answer,
                citations=citations,
            )

    # 4. Log prompt/completion tokens and query metadata in query_logs table
    query_log = _store_query_log(
        db,
        org_id=current_user.org_id,
        user_id=current_user.id,
        question=payload.question,
        mode=payload.mode,
        answer=answer,
        retrieved_chunk_ids=retrieved_chunk_ids,
        scores=scores,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        provider=provider,
        cache_hit=cache_hit,
    )

    return QueryResponse(
        answer=answer,
        citations=[CitationItem(**c) for c in citations],
        latency_ms=latency_ms,
        cache_hit=cache_hit,
        query_log_id=query_log.id,
        timings=timings,
    )


def _store_query_log(
    db: Session,
    *,
    org_id: str,
    user_id: str,
    question: str,
    mode: str,
    answer: str,
    retrieved_chunk_ids: list,
    scores: list,
    latency_ms: float,
    prompt_tokens: int,
    completion_tokens: int,
    provider: str,
    cache_hit: bool,
) -> QueryLog:
    query_log = QueryLog(
        org_id=org_id,
        user_id=user_id,
        question=question,
        answer=answer,
        retrieved_chunk_ids=retrieved_chunk_ids,
        scores=scores,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        provider=provider,
        cache_hit=cache_hit,
        mode=mode,
    )
    db.add(query_log)
    db.commit()
    db.refresh(query_log)
    return query_log


def _sse(payload: dict) -> str:
    """Format one Server-Sent Event."""
    return f"data: {json.dumps(payload)}\n\n"


@router.post("/stream")
def run_query_stream(
    payload: QueryRequest,
    current_user: CurrentUser = Depends(get_current_user_or_api_key),
    db: Session = Depends(get_db),
):
    """
    Same as POST /query, but streams the answer as Server-Sent Events:
    {"type": "token", "text": ...} repeatedly, then {"type": "done", ...} (or {"type": "error", ...}).
    """
    rate_limiter.check(current_user.id)

    user_id = current_user.id
    org_id = current_user.org_id
    is_admin = current_user.role == "admin"
    team_ids = list(current_user.team_ids or [])
    history = [t.model_dump() for t in payload.history]
    has_history = bool(history)

    def event_stream():
        try:
            cached = None
            if not has_history:
                cached = get_cached_response(db=db, user_id=user_id, org_id=org_id, question=payload.question)

            if cached:
                answer = cached["answer"]
                citations = cached["citations"]
                yield _sse({"type": "token", "text": answer})
                log = _store_query_log(
                    db,
                    org_id=org_id,
                    user_id=user_id,
                    question=payload.question,
                    mode=payload.mode,
                    answer=answer,
                    retrieved_chunk_ids=[c["chunk_id"] for c in citations if isinstance(c, dict) and "chunk_id" in c],
                    scores=[c["score"] for c in citations if isinstance(c, dict) and "score" in c],
                    latency_ms=1.0,
                    prompt_tokens=0,
                    completion_tokens=0,
                    provider="cache",
                    cache_hit=True,
                )
                latency_ms, cache_hit = 1.0, True
            else:
                result = None
                for event in stream_rag_answer(
                    db=db,
                    question=payload.question,
                    org_id=org_id,
                    user_id=user_id,
                    is_admin=is_admin,
                    team_ids=team_ids,
                    retrieval_mode=payload.retrieval_mode,
                    history=history,
                ):
                    if event["type"] == "token":
                        yield _sse(event)
                    else:
                        result = event["result"]

                answer = result["answer"]
                citations = result["citations"]
                latency_ms, cache_hit = result["latency_ms"], False
                if not has_history:
                    set_cached_response(
                        db=db,
                        user_id=user_id,
                        org_id=org_id,
                        question=payload.question,
                        answer=answer,
                        citations=citations,
                    )
                log = _store_query_log(
                    db,
                    org_id=org_id,
                    user_id=user_id,
                    question=payload.question,
                    mode=payload.mode,
                    answer=answer,
                    retrieved_chunk_ids=result.get("retrieved_chunk_ids", []),
                    scores=result.get("scores", []),
                    latency_ms=latency_ms,
                    prompt_tokens=result.get("prompt_tokens", 0),
                    completion_tokens=result.get("completion_tokens", 0),
                    provider=result.get("provider", "groq"),
                    cache_hit=False,
                )

            yield _sse(
                {
                    "type": "done",
                    "answer": answer,
                    "citations": citations,
                    "latency_ms": latency_ms,
                    "cache_hit": cache_hit,
                    "query_log_id": log.id,
                    "timings": None if cache_hit else result.get("timings"),
                }
            )
        except LLMUnavailableError as exc:
            yield _sse({"type": "error", "detail": LLM_FAILED_MESSAGE.format(detail=str(exc)[:200])})
        except Exception:
            logger.exception("Streaming query failed")
            yield _sse({"type": "error", "detail": "Something went wrong while generating the answer. Please try again."})
        finally:
            db.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/compare/stream")
def run_comparison_stream(
    payload: CompareRequest,
    current_user: CurrentUser = Depends(get_current_user_or_api_key),
    db: Session = Depends(get_db),
):
    """
    Compare 2 to 3 documents on a question. Each document is searched separately, so every
    document is represented in the answer. Streams Server-Sent Events like /query/stream.
    Access control is enforced twice: all chosen documents must be visible to the user, and the
    search itself is permission-filtered inside SQL.
    """
    rate_limiter.check(current_user.id)

    user_id = current_user.id
    org_id = current_user.org_id
    is_admin = current_user.role == "admin"
    team_ids = list(current_user.team_ids or [])

    try:
        documents = load_accessible_documents(
            db,
            document_ids=payload.document_ids,
            org_id=org_id,
            user_id=user_id,
            is_admin=is_admin,
            team_ids=team_ids,
        )
    except CompareDocumentsError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except LookupError:
        # same answer whether a document is missing or just not yours
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more documents were not found.")

    compared = [{"id": d.id, "filename": d.filename} for d in documents]

    def event_stream():
        try:
            result = None
            for event in stream_comparison(
                db=db,
                question=payload.question,
                documents=documents,
                org_id=org_id,
                user_id=user_id,
                is_admin=is_admin,
                team_ids=team_ids,
                retrieval_mode=payload.retrieval_mode,
            ):
                if event["type"] == "token":
                    yield _sse(event)
                else:
                    result = event["result"]

            log = _store_query_log(
                db,
                org_id=org_id,
                user_id=user_id,
                question=payload.question,
                mode="compare",
                answer=result["answer"],
                retrieved_chunk_ids=result.get("retrieved_chunk_ids", []),
                scores=result.get("scores", []),
                latency_ms=result["latency_ms"],
                prompt_tokens=result.get("prompt_tokens", 0),
                completion_tokens=result.get("completion_tokens", 0),
                provider=result.get("provider", "groq"),
                cache_hit=False,
            )
            yield _sse(
                {
                    "type": "done",
                    "answer": result["answer"],
                    "citations": result["citations"],
                    "latency_ms": result["latency_ms"],
                    "cache_hit": False,
                    "query_log_id": log.id,
                    "timings": result.get("timings"),
                    "compared_documents": compared,
                }
            )
        except LLMUnavailableError as exc:
            yield _sse({"type": "error", "detail": LLM_FAILED_MESSAGE.format(detail=str(exc)[:200])})
        except Exception:
            logger.exception("Streaming comparison failed")
            yield _sse({"type": "error", "detail": "Something went wrong while comparing. Please try again."})
        finally:
            db.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/logs", response_model=List[QueryLogItem])
def list_user_query_logs(
    current_user: CurrentUser = Depends(get_current_user_or_api_key),
    db: Session = Depends(get_db),
):
    """List query logs for the authenticated user only (users cannot read others' logs)."""
    logs = (
        db.query(QueryLog)
        .filter(QueryLog.user_id == current_user.id, QueryLog.org_id == current_user.org_id)
        .order_by(QueryLog.created_at.desc())
        .all()
    )
    return logs


@router.get("/logs/{log_id}", response_model=QueryLogItem)
def get_user_query_log(
    log_id: str,
    current_user: CurrentUser = Depends(get_current_user_or_api_key),
    db: Session = Depends(get_db),
):
    """Retrieve a single query log by ID; returns 404 if log belongs to another user or doesn't exist."""
    log = (
        db.query(QueryLog)
        .filter(QueryLog.id == log_id, QueryLog.user_id == current_user.id, QueryLog.org_id == current_user.org_id)
        .first()
    )
    if not log:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query log not found",
        )
    return log

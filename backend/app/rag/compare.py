"""Document comparison: search each chosen document separately, then ask the LLM to compare them."""
import time
from typing import Iterator, List, Dict, Any

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.orm import Session

from app.db.models import Document
from app.llm.prompts import COMPARE_SYSTEM_PROMPT, build_compare_prompt, format_context
from app.rag.answer import PreparedAnswer, release_db_connection, stream_prepared_answer
from app.retrieval.acl import build_acl_condition
from app.retrieval.search import SearchResult, collect_timings, retrieve_chunks

MIN_COMPARE_DOCUMENTS = 2
MAX_COMPARE_DOCUMENTS = 3
CHUNKS_PER_DOCUMENT = 5


class CompareDocumentsError(ValueError):
    """The requested documents can't be compared (not found, not accessible, or wrong count)."""


def load_accessible_documents(
    db: Session,
    document_ids: List[str],
    org_id: str,
    user_id: str,
    is_admin: bool,
    team_ids: List[str],
) -> List[Document]:
    """Return the requested documents, in the requested order, only if the user may see ALL of them.

    A document the user cannot access is reported exactly like one that does not exist,
    so comparison can never be used to discover other people's documents.
    """
    if len(set(document_ids)) != len(document_ids):
        raise CompareDocumentsError("Pick different documents to compare.")
    if not (MIN_COMPARE_DOCUMENTS <= len(document_ids) <= MAX_COMPARE_DOCUMENTS):
        raise CompareDocumentsError(
            f"Pick {MIN_COMPARE_DOCUMENTS} to {MAX_COMPARE_DOCUMENTS} documents to compare."
        )

    acl = build_acl_condition(user_id=user_id, org_id=org_id, is_admin=is_admin, team_ids=team_ids)
    docs = db.query(Document).filter(Document.id.in_(document_ids), acl).all()
    by_id = {d.id: d for d in docs}
    if len(by_id) != len(document_ids):
        raise LookupError("One or more documents were not found.")
    return [by_id[i] for i in document_ids]


def prepare_comparison(
    db: Session,
    question: str,
    documents: List[Document],
    org_id: str,
    user_id: str,
    is_admin: bool,
    team_ids: List[str],
    retrieval_mode: str = "hybrid+rerank",
) -> PreparedAnswer:
    """Retrieve the best chunks from EACH document (so one document can't crowd out the others)."""
    start_time = time.perf_counter()

    all_chunks: List[SearchResult] = []
    blocks = []
    with collect_timings() as stage_timings:
        for index, doc in enumerate(documents):
            label = f"Document {chr(ord('A') + index)}"
            chunks = retrieve_chunks(
                db=db,
                query=question,
                org_id=org_id,
                user_id=user_id,
                is_admin=is_admin,
                team_ids=team_ids,
                retrieval_mode=retrieval_mode,
                top_k=CHUNKS_PER_DOCUMENT,
                document_ids=[doc.id],  # always combined with the access check inside the SQL
            )
            all_chunks.extend(chunks)
            if chunks:
                context = format_context(chunks)
            else:
                context = "(No relevant passages were found in this document for the request.)"
            blocks.append((label, doc.filename, context))

    timings = dict(stage_timings)
    timings["retrieval_ms"] = round((time.perf_counter() - start_time) * 1000.0, 1)
    release_db_connection(db)  # retrieval is done; don't hold a connection while the LLM writes

    prompt_str = build_compare_prompt(question, blocks)
    messages = [
        SystemMessage(content=COMPARE_SYSTEM_PROMPT),
        HumanMessage(content=prompt_str),
    ]
    return PreparedAnswer(
        question=question,
        chunks=all_chunks,
        messages=messages,
        prompt_str=prompt_str,
        start_time=start_time,
        timings=timings,
    )


def stream_comparison(
    db: Session,
    question: str,
    documents: List[Document],
    org_id: str,
    user_id: str,
    is_admin: bool,
    team_ids: List[str],
    retrieval_mode: str = "hybrid+rerank",
) -> Iterator[Dict[str, Any]]:
    prep = prepare_comparison(db, question, documents, org_id, user_id, is_admin, team_ids, retrieval_mode)
    yield from stream_prepared_answer(prep)

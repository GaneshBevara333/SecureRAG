"""Conversation memory helpers: clean recent chat turns and rewrite follow-ups into standalone questions."""
import logging
import re
from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage

from app.llm import providers

logger = logging.getLogger(__name__)

MAX_HISTORY_MESSAGES = 6   # last 3 question/answer pairs
MAX_TURN_CHARS = 1200      # per message, keeps the prompt small

_CITATION_RE = re.compile(r"\[Doc:[^\]]*\]")

REWRITE_SYSTEM_PROMPT = (
    "You rewrite follow-up questions for a document search system. "
    "Given a conversation and the user's latest message, rewrite the latest message as ONE "
    "standalone search query that makes sense without the conversation. Replace pronouns like "
    "'it', 'this', 'that', 'them' with what they refer to (topic, document name). "
    "If the message is already standalone, return it unchanged. "
    "Output ONLY the rewritten query, with no explanation and no quotes."
)


def clean_history(history: Optional[List[Dict[str, Any]]]) -> List[Dict[str, str]]:
    """Keep the last few turns, drop inline citation tags, and trim long messages."""
    cleaned: List[Dict[str, str]] = []
    for turn in (history or [])[-MAX_HISTORY_MESSAGES:]:
        role = turn.get("role")
        content = turn.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        content = _CITATION_RE.sub("", content).strip()
        if not content:
            continue
        cleaned.append({"role": role, "content": content[:MAX_TURN_CHARS]})
    return cleaned


def format_history(history: List[Dict[str, str]]) -> str:
    lines = []
    for turn in history:
        speaker = "User" if turn["role"] == "user" else "Assistant"
        lines.append(f"{speaker}: {turn['content']}")
    return "\n".join(lines)


def rewrite_question(question: str, history: List[Dict[str, str]]) -> str:
    """Turn a follow-up like 'make questions from it' into a standalone search query.

    Falls back to the original question on any problem, so memory can never break a query.
    """
    if not history:
        return question
    try:
        llm = providers.get_llm()
        if isinstance(llm, providers.StubChatModel):
            return question  # no real LLM configured; rewriting would return placeholder text
        response = llm.invoke(
            [
                SystemMessage(content=REWRITE_SYSTEM_PROMPT),
                HumanMessage(
                    content=f"Conversation:\n{format_history(history)}\n\n"
                    f"Latest message: {question}\n\nStandalone query:"
                ),
            ]
        )
        text = response.content if isinstance(response.content, str) else str(response.content)
        lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
        rewritten = lines[0].strip(" \"'") if lines else ""
        if not rewritten or len(rewritten) > 500:
            return question
        return rewritten
    except Exception:
        logger.exception("Question rewrite failed; using the original question")
        return question

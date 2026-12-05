from langchain_core.messages import AIMessage

from app.auth.rate_limit import rate_limiter
from app.llm import providers
from app.rag import answer as answer_module
from app.rag.history import clean_history, rewrite_question


class FakeLLM:
    """Pretends to be a real LLM: rewrites follow-ups and answers normally. Records every call."""

    def __init__(self):
        self.calls = []

    def invoke(self, messages, *args, **kwargs):
        system = messages[0].content
        self.calls.append(system)
        if system.startswith("You rewrite follow-up questions"):
            return AIMessage(content="warranty period of the X200 widget")
        return AIMessage(content="The warranty is 24 months.")


def _register(client, email):
    rate_limiter.reset()
    res = client.post(
        "/auth/register",
        json={"org_name": "Memory Corp", "email": email, "password": "password123"},
    )
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _upload(client, headers):
    res = client.post(
        "/documents",
        headers=headers,
        files={"file": ("x200.txt", b"The warranty period for the X200 widget is 24 months.", "text/plain")},
        data={"visibility": "org"},
    )
    assert res.status_code == 200


def test_clean_history_trims_strips_citations_and_drops_bad_turns():
    raw = [{"role": "user", "content": f"question {i}"} for i in range(10)]
    raw.append({"role": "assistant", "content": "Answer text [Doc: a.pdf, Page: 1, Chunk: 2] more text"})
    raw.append({"role": "system", "content": "ignore me"})
    raw.append({"role": "user", "content": "   "})
    cleaned = clean_history(raw)
    assert len(cleaned) <= 6
    assert all(t["role"] in ("user", "assistant") for t in cleaned)
    assistant = [t for t in cleaned if t["role"] == "assistant"][0]
    assert "[Doc:" not in assistant["content"]
    assert "Answer text" in assistant["content"]


def test_rewrite_question_without_history_is_unchanged():
    assert rewrite_question("what is it?", []) == "what is it?"


def test_follow_up_is_rewritten_before_retrieval(client, monkeypatch):
    headers = _register(client, "memory1@corp.local")
    _upload(client, headers)

    fake = FakeLLM()
    monkeypatch.setattr(providers, "get_llm", lambda *a, **k: fake)

    seen_queries = []
    real_retrieve = answer_module.retrieve_chunks

    def spy(*args, **kwargs):
        seen_queries.append(kwargs["query"])
        return real_retrieve(*args, **kwargs)

    monkeypatch.setattr(answer_module, "retrieve_chunks", spy)

    res = client.post(
        "/query",
        headers=headers,
        json={
            "question": "how long is it?",
            "history": [
                {"role": "user", "content": "Tell me about the X200 widget warranty"},
                {"role": "assistant", "content": "It has a warranty. [Doc: x200.txt, Page: 1, Chunk: 0]"},
            ],
        },
    )
    assert res.status_code == 200
    assert seen_queries == ["warranty period of the X200 widget"]
    assert any(c.startswith("You rewrite follow-up questions") for c in fake.calls)


def test_no_history_means_no_rewrite_call(client, monkeypatch):
    headers = _register(client, "memory2@corp.local")
    _upload(client, headers)

    fake = FakeLLM()
    monkeypatch.setattr(providers, "get_llm", lambda *a, **k: fake)

    res = client.post("/query", headers=headers, json={"question": "What is the X200 warranty period?"})
    assert res.status_code == 200
    assert not any(c.startswith("You rewrite follow-up questions") for c in fake.calls)


def test_follow_ups_bypass_the_cache(client, monkeypatch):
    headers = _register(client, "memory3@corp.local")
    _upload(client, headers)
    monkeypatch.setattr(providers, "get_llm", lambda *a, **k: FakeLLM())

    body = {
        "question": "and how long is it?",
        "history": [{"role": "user", "content": "X200 warranty?"}, {"role": "assistant", "content": "It exists."}],
    }
    first = client.post("/query", headers=headers, json=body)
    second = client.post("/query", headers=headers, json=body)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["cache_hit"] is False
    assert second.json()["cache_hit"] is False


def test_rewrite_failure_falls_back_to_original_question(monkeypatch):
    class Boom:
        def invoke(self, *a, **k):
            raise RuntimeError("down")

    monkeypatch.setattr(providers, "get_llm", lambda *a, **k: Boom())
    out = rewrite_question("explain it", [{"role": "user", "content": "topic"}])
    assert out == "explain it"

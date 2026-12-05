import json

from langchain_core.messages import AIMessageChunk

from app.auth.rate_limit import rate_limiter
from app.llm import providers


class FakeStreamingLLM:
    def stream(self, messages, *args, **kwargs):
        for piece in ["The warranty ", "is ", "24 months."]:
            yield AIMessageChunk(content=piece)

    def invoke(self, *args, **kwargs):  # not used by these tests
        raise AssertionError("invoke should not be called for streaming")


class ExplodingStreamLLM:
    def stream(self, messages, *args, **kwargs):
        raise RuntimeError("provider exploded")
        yield  # pragma: no cover


def _register(client, email):
    rate_limiter.reset()
    res = client.post(
        "/auth/register",
        json={"org_name": "Stream Corp", "email": email, "password": "password123"},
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


def _events(response):
    events = []
    for block in response.text.split("\n\n"):
        block = block.strip()
        if block.startswith("data:"):
            events.append(json.loads(block[len("data:"):].strip()))
    return events


def test_stream_sends_tokens_then_done(client, monkeypatch):
    headers = _register(client, "stream1@corp.local")
    _upload(client, headers)
    monkeypatch.setattr(providers, "get_llm", lambda *a, **k: FakeStreamingLLM())

    res = client.post("/query/stream", headers=headers, json={"question": "What is the X200 warranty period?"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    events = _events(res)
    tokens = [e["text"] for e in events if e["type"] == "token"]
    done = events[-1]
    assert tokens == ["The warranty ", "is ", "24 months."]
    assert done["type"] == "done"
    assert done["answer"] == "".join(tokens)
    assert done["cache_hit"] is False
    assert done["query_log_id"]
    assert len(done["citations"]) >= 1


def test_stream_works_with_stub_llm(client):
    headers = _register(client, "stream2@corp.local")
    _upload(client, headers)
    res = client.post("/query/stream", headers=headers, json={"question": "What is the X200 warranty period?"})
    events = _events(res)
    assert events[-1]["type"] == "done"
    assert events[-1]["answer"]


def test_stream_second_identical_question_is_a_cache_hit(client, monkeypatch):
    headers = _register(client, "stream3@corp.local")
    _upload(client, headers)
    monkeypatch.setattr(providers, "get_llm", lambda *a, **k: FakeStreamingLLM())

    body = {"question": "What is the X200 warranty period?"}
    first = _events(client.post("/query/stream", headers=headers, json=body))
    second = _events(client.post("/query/stream", headers=headers, json=body))
    assert first[-1]["cache_hit"] is False
    assert second[-1]["cache_hit"] is True
    assert second[-1]["answer"] == first[-1]["answer"]


def test_stream_with_no_documents_says_not_found(client):
    headers = _register(client, "stream4@corp.local")
    events = _events(client.post("/query/stream", headers=headers, json={"question": "anything at all?"}))
    assert events[0] == {"type": "token", "text": "not found in your documents"}
    assert events[-1]["type"] == "done"
    assert events[-1]["citations"] == []


def test_stream_llm_failure_becomes_error_event(client, monkeypatch):
    headers = _register(client, "stream5@corp.local")
    _upload(client, headers)
    monkeypatch.setattr(providers, "get_llm", lambda *a, **k: ExplodingStreamLLM())

    res = client.post("/query/stream", headers=headers, json={"question": "What is the X200 warranty period?"})
    assert res.status_code == 200  # the stream itself started fine; the failure is reported as an event
    events = _events(res)
    assert events[-1]["type"] == "error"
    assert "language model" in events[-1]["detail"].lower()


def test_stream_requires_login(client):
    res = client.post("/query/stream", json={"question": "hi"})
    assert res.status_code in (401, 403)

import json

from langchain_core.messages import AIMessageChunk

from app.auth.rate_limit import rate_limiter
from app.llm import providers
from app.retrieval.search import retrieve_chunks


class RecordingLLM:
    """Streams a fixed comparison and remembers the prompt it was given."""

    def __init__(self):
        self.messages = None

    def stream(self, messages, *args, **kwargs):
        self.messages = messages
        for piece in ["## Summary\n", "Both cover leave.", "\n"]:
            yield AIMessageChunk(content=piece)

    def invoke(self, *args, **kwargs):
        raise AssertionError("invoke should not be used for comparison")


def _events(response):
    out = []
    for block in response.text.split("\n\n"):
        block = block.strip()
        if block.startswith("data:"):
            out.append(json.loads(block[len("data:"):].strip()))
    return out


def _register(client, email, org="Compare Org"):
    rate_limiter.reset()
    res = client.post("/auth/register", json={"org_name": org, "email": email, "password": "password123"})
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _login(client, email):
    rate_limiter.reset()
    res = client.post("/auth/login", json={"email": email, "password": "password123"})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _upload(client, headers, name, text, visibility="org"):
    res = client.post(
        "/documents",
        headers=headers,
        files={"file": (name, text.encode(), "text/plain")},
        data={"visibility": visibility},
    )
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _two_policies(client, headers):
    a = _upload(client, headers, "policy_2023.txt", "Leave policy 2023: employees get 12 casual leaves per year.")
    b = _upload(client, headers, "policy_2024.txt", "Leave policy 2024: employees get 18 casual leaves per year.")
    return a, b


def test_compare_streams_and_includes_every_document(client, monkeypatch):
    admin = _register(client, "cmp1@x.com")
    a, b = _two_policies(client, admin)
    llm = RecordingLLM()
    monkeypatch.setattr(providers, "get_llm", lambda *args, **kw: llm)

    res = client.post(
        "/query/compare/stream",
        headers=admin,
        json={"question": "How many casual leaves?", "document_ids": [a, b]},
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    events = _events(res)
    tokens = "".join(e["text"] for e in events if e["type"] == "token")
    done = events[-1]
    assert done["type"] == "done"
    assert done["answer"] == tokens
    assert [d["filename"] for d in done["compared_documents"]] == ["policy_2023.txt", "policy_2024.txt"]
    assert {c["filename"] for c in done["citations"]} == {"policy_2023.txt", "policy_2024.txt"}

    prompt = llm.messages[1].content
    assert "Document A: policy_2023.txt" in prompt
    assert "Document B: policy_2024.txt" in prompt
    assert "12 casual leaves" in prompt and "18 casual leaves" in prompt
    assert "Comparison request: How many casual leaves?" in prompt
    assert "## Differences" in llm.messages[0].content


def test_each_document_is_searched_on_its_own(client, monkeypatch):
    """A document with many matching chunks must not crowd out the other one."""
    admin = _register(client, "cmp2@x.com")
    loud = _upload(client, admin, "loud.txt", "\n\n".join(f"Leave leave leave rule number {i}. " * 20 for i in range(30)))
    quiet = _upload(client, admin, "quiet.txt", "Leave: one day.")
    llm = RecordingLLM()
    monkeypatch.setattr(providers, "get_llm", lambda *args, **kw: llm)

    res = client.post(
        "/query/compare/stream",
        headers=admin,
        json={"question": "leave rules", "document_ids": [loud, quiet], "retrieval_mode": "hybrid"},
    )
    done = _events(res)[-1]
    assert {c["filename"] for c in done["citations"]} == {"loud.txt", "quiet.txt"}


def test_search_can_be_limited_to_chosen_documents(client, db_session):
    admin = _register(client, "cmp3@x.com")
    a, b = _two_policies(client, admin)
    me = client.get("/orgs/members", headers=admin).json()[0]

    for mode in ("dense", "hybrid", "hybrid+rerank"):
        results = retrieve_chunks(
            db=db_session,
            query="casual leaves",
            org_id=me["org_id"],
            user_id=me["id"],
            is_admin=True,
            team_ids=[],
            retrieval_mode=mode,
            top_k=10,
            document_ids=[b],
        )
        assert results, mode
        assert {r.document_id for r in results} == {b}, mode


def test_cannot_compare_documents_you_cannot_see(client, monkeypatch):
    admin = _register(client, "cmp4@x.com")
    client.post("/orgs/members", headers=admin, json={"email": "cmp4-m@x.com", "password": "password123", "role": "member"})
    member = _login(client, "cmp4-m@x.com")

    shared = _upload(client, admin, "shared.txt", "Everyone may read this.", visibility="org")
    secret = _upload(client, admin, "secret.txt", "Salary table: confidential.", visibility="private")
    monkeypatch.setattr(providers, "get_llm", lambda *args, **kw: RecordingLLM())

    blocked = client.post("/query/compare/stream", headers=member, json={"question": "salary", "document_ids": [shared, secret]})
    missing = client.post("/query/compare/stream", headers=member, json={"question": "salary", "document_ids": [shared, "does-not-exist"]})
    # a private document looks exactly like one that doesn't exist
    assert blocked.status_code == 404 and missing.status_code == 404
    assert blocked.json() == missing.json()

    # the admin (who can see everything in the org) may compare them
    ok = client.post("/query/compare/stream", headers=admin, json={"question": "salary", "document_ids": [shared, secret]})
    assert ok.status_code == 200


def test_cannot_compare_documents_of_another_organization(client, monkeypatch):
    org_a = _register(client, "cmp5-a@x.com", org="Org A")
    org_b = _register(client, "cmp5-b@x.com", org="Org B")
    mine = _upload(client, org_b, "mine.txt", "My own document.")
    theirs = _upload(client, org_a, "theirs.txt", "Another company's document.")
    monkeypatch.setattr(providers, "get_llm", lambda *args, **kw: RecordingLLM())

    res = client.post("/query/compare/stream", headers=org_b, json={"question": "anything", "document_ids": [mine, theirs]})
    assert res.status_code == 404


def test_document_count_is_validated(client):
    admin = _register(client, "cmp6@x.com")
    a = _upload(client, admin, "a.txt", "alpha")
    b = _upload(client, admin, "b.txt", "beta")
    c = _upload(client, admin, "c.txt", "gamma")
    d = _upload(client, admin, "d.txt", "delta")

    assert client.post("/query/compare/stream", headers=admin, json={"question": "q", "document_ids": [a]}).status_code == 422
    assert client.post("/query/compare/stream", headers=admin, json={"question": "q", "document_ids": [a, b, c, d]}).status_code == 422
    dup = client.post("/query/compare/stream", headers=admin, json={"question": "q", "document_ids": [a, a]})
    assert dup.status_code == 400


def test_comparison_is_logged_and_requires_login(client, monkeypatch):
    admin = _register(client, "cmp7@x.com")
    a, b = _two_policies(client, admin)
    monkeypatch.setattr(providers, "get_llm", lambda *args, **kw: RecordingLLM())

    assert client.post("/query/compare/stream", json={"question": "q", "document_ids": [a, b]}).status_code in (401, 403)

    client.post("/query/compare/stream", headers=admin, json={"question": "leaves?", "document_ids": [a, b]})
    logs = client.get("/query/logs", headers=admin).json()
    assert any(l["question"] == "leaves?" for l in logs)


def test_llm_failure_during_comparison_becomes_error_event(client, monkeypatch):
    class Boom:
        def stream(self, *args, **kwargs):
            raise RuntimeError("provider exploded")
            yield  # pragma: no cover

    admin = _register(client, "cmp8@x.com")
    a, b = _two_policies(client, admin)
    monkeypatch.setattr(providers, "get_llm", lambda *args, **kw: Boom())

    events = _events(client.post("/query/compare/stream", headers=admin, json={"question": "q", "document_ids": [a, b]}))
    assert events[-1]["type"] == "error"
    assert "language model" in events[-1]["detail"].lower()

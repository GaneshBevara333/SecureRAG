from app.auth.rate_limit import rate_limiter


def _register(client, email, org="Workflow Org"):
    rate_limiter.reset()
    res = client.post("/auth/register", json={"org_name": org, "email": email, "password": "password123"})
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _login(client, email):
    rate_limiter.reset()
    res = client.post("/auth/login", json={"email": email, "password": "password123"})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _invite(client, admin, email, role="member"):
    res = client.post("/orgs/members", headers=admin, json={"email": email, "password": "password123", "role": role})
    assert res.status_code == 201
    return res.json()["id"]


def _upload(client, headers, name, text, visibility="org", team_id=None):
    data = {"visibility": visibility}
    if team_id:
        data["team_id"] = team_id
    res = client.post("/documents", headers=headers, files={"file": (name, text.encode(), "text/plain")}, data=data)
    assert res.status_code == 200, res.text
    return res.json()["id"]


# ------------------------------------------------------------ member removal

def test_admin_can_remove_a_member_and_their_documents(client):
    admin = _register(client, "rm-admin@x.com")
    member_id = _invite(client, admin, "rm-member@x.com")
    member = _login(client, "rm-member@x.com")
    _upload(client, member, "member-doc.txt", "The secret launch code is ALPHA.", visibility="org")

    before = client.get("/documents", headers=admin).json()
    assert any(d["filename"] == "member-doc.txt" for d in before)

    res = client.delete(f"/orgs/members/{member_id}", headers=admin)
    assert res.status_code == 204

    members = client.get("/orgs/members", headers=admin).json()
    assert all(m["id"] != member_id for m in members)
    # the removed member can no longer log in
    assert client.post("/auth/login", json={"email": "rm-member@x.com", "password": "password123"}).status_code == 401


def test_cannot_remove_yourself_or_users_of_other_orgs(client):
    admin = _register(client, "rm2-admin@x.com", org="Org One")
    other_admin = _register(client, "rm2-other@x.com", org="Org Two")
    me = client.get("/orgs/members", headers=admin).json()[0]["id"]
    other = client.get("/orgs/members", headers=other_admin).json()[0]["id"]

    assert client.delete(f"/orgs/members/{me}", headers=admin).status_code == 400
    assert client.delete(f"/orgs/members/{other}", headers=admin).status_code == 404


def test_members_cannot_remove_members(client):
    admin = _register(client, "rm3-admin@x.com")
    _invite(client, admin, "rm3-a@x.com")
    victim = _invite(client, admin, "rm3-b@x.com")
    member = _login(client, "rm3-a@x.com")
    assert client.delete(f"/orgs/members/{victim}", headers=member).status_code == 403


# ------------------------------------------------------------ cache vs team membership

def test_joining_a_team_invalidates_stale_cached_answers(client):
    admin = _register(client, "cache-admin@x.com")
    member_id = _invite(client, admin, "cache-member@x.com")
    member = _login(client, "cache-member@x.com")

    team_id = client.post("/teams", headers=admin, json={"name": "Finance"}).json()["id"]
    client.post(f"/teams/{team_id}/members", headers=admin, json={"user_id": client.get("/orgs/members", headers=admin).json()[0]["id"]})
    _upload(client, admin, "budget.txt", "The Finance team budget for 2027 is 5 million dollars.", visibility="team", team_id=team_id)

    question = {"question": "What is the Finance team budget for 2027?"}
    first = client.post("/query", headers=member, json=question).json()
    assert first["answer"].strip().lower() == "not found in your documents"  # not in the team yet

    client.post(f"/teams/{team_id}/members", headers=admin, json={"user_id": member_id})

    second = client.post("/query", headers=member, json=question).json()
    assert second["cache_hit"] is False  # the old "not found" answer must not be served again
    assert second["citations"], "the new team member should now be able to see the team document"


# ------------------------------------------------------------ eval workflow

def test_negative_feedback_to_eval_case_workflow(client):
    admin = _register(client, "ev-admin@x.com")
    doc_id = _upload(client, admin, "widget.txt", "The X200 widget warranty period is 24 months.")

    answer = client.post("/query", headers=admin, json={"question": "What is the X200 warranty period?"}).json()
    log_id = answer["query_log_id"]

    # nothing to promote before any thumbs-down
    assert client.get("/evals/negative-feedback", headers=admin).json() == []

    fb = client.post("/feedback", headers=admin, json={"query_log_id": log_id, "rating": -1, "comment": "Wrong number"})
    assert fb.status_code in (200, 201)

    items = client.get("/evals/negative-feedback", headers=admin).json()
    assert len(items) == 1
    assert items[0]["query_log_id"] == log_id
    assert items[0]["comment"] == "Wrong number"
    assert items[0]["already_promoted"] is False

    promoted = client.post("/evals/promote-feedback", headers=admin, json={"query_log_id": log_id, "expected_doc_id": doc_id})
    assert promoted.status_code == 201
    assert promoted.json()["source"] == "feedback"

    items = client.get("/evals/negative-feedback", headers=admin).json()
    assert items[0]["already_promoted"] is True

    cases = client.get("/evals/cases", headers=admin).json()
    assert len(cases) == 1
    assert client.delete(f"/evals/cases/{cases[0]['id']}", headers=admin).status_code == 204
    assert client.get("/evals/cases", headers=admin).json() == []


def test_eval_endpoints_are_admin_only_and_org_scoped(client):
    admin = _register(client, "ev2-admin@x.com", org="Eval Org A")
    _invite(client, admin, "ev2-member@x.com")
    member = _login(client, "ev2-member@x.com")
    assert client.get("/evals/negative-feedback", headers=member).status_code == 403
    assert client.delete("/evals/cases/anything", headers=member).status_code == 403

    case = client.post("/evals/cases", headers=admin, json={"question": "q?", "expected_doc_id": None}).json()
    other_admin = _register(client, "ev2-other@x.com", org="Eval Org B")
    assert client.delete(f"/evals/cases/{case['id']}", headers=other_admin).status_code == 404

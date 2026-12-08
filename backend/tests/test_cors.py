from app.main import build_allowed_origins


def test_extra_origins_are_added_to_local_dev_origins():
    origins = build_allowed_origins("https://my-app.vercel.app/, https://other.example.com")
    assert "https://my-app.vercel.app" in origins  # trailing slash removed
    assert "https://other.example.com" in origins
    assert "http://localhost:5173" in origins


def test_empty_setting_keeps_only_local_dev_origins():
    assert "https://my-app.vercel.app" not in build_allowed_origins("")
    assert build_allowed_origins("") == build_allowed_origins(" , ")


def test_no_wildcard_origin_is_ever_allowed():
    assert "*" not in build_allowed_origins("")


def test_preflight_allows_known_origin_and_blocks_unknown(client):
    ok = client.options(
        "/query/stream",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"

    blocked = client.options(
        "/query/stream",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in blocked.headers

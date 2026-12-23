"""Login, foreign web sites, foreign names, oversized requests, headers and the web files."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from coilmin_server import access, routes
from coilmin_server.config import Config, usable_cores
from fastapi.testclient import TestClient
from test_server_kit import config, error, ok, running, small_batch


@pytest.fixture
def web(tmp_path: Path) -> Path:
    folder = tmp_path / "web"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>Coilmin</title>")
    (folder / "assets/app-1a2b.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("secret")
    return folder


@pytest.fixture
def client(tmp_path: Path, web: Path) -> Iterator[TestClient]:
    with running(config(tmp_path)) as c:
        yield c


@pytest.fixture
def locked(tmp_path: Path, web: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(routes, "WRONG_PASSWORD_DELAY", 0)
    with running(config(tmp_path, password="Bläh-42")) as c:
        yield c


def test_without_a_password_everybody_is_signed_in(client: TestClient) -> None:
    session = ok(client.get("/api/session"))
    assert session == {
        "auth_required": False,
        "signed_in": True,
        "version": "1.0.0",
        "limits": {"upload_mb": 10, "rows": 5000, "max_seconds": 600},
    }
    assert ok(client.post("/api/login", json={"password": "x"}))["signed_in"]
    ok(client.get("/api/batches"))


def test_with_a_password_nothing_works_without_it(locked: TestClient) -> None:
    assert ok(locked.get("/api/health")) == {"ok": True}
    session = ok(locked.get("/api/session"))
    assert session["auth_required"] and not session["signed_in"]
    assert locked.get("/").status_code == 200  # the sign-in screen
    for path in ("/api/batches", "/api/lines", "/api/plans/x/plan.csv", "/api/jobs/x/events", "/api/nothing"):
        error(locked.get(path), 401, "login_required")
    error(locked.post("/api/batches", json={"name": "x"}), 401, "login_required")
    error(locked.post("/api/login", json={"password": "wrong"}), 401, "wrong_password")

    answer = locked.post("/api/login", json={"password": "Bläh-42"})
    assert ok(answer)["signed_in"]
    cookie = answer.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
    small_batch(locked)
    assert ok(locked.get("/api/session"))["signed_in"]

    token = locked.cookies[access.COOKIE]
    ok(locked.post("/api/logout"))
    error(locked.get("/api/batches"), 401, "login_required")
    locked.cookies.set(access.COOKIE, token)  # a stolen copy is worth nothing after signing out
    error(locked.get("/api/batches"), 401, "login_required")


def test_a_session_survives_a_restart_but_not_a_new_password(tmp_path: Path) -> None:
    cfg = config(tmp_path, password="one")
    with running(cfg) as client:
        ok(client.post("/api/login", json={"password": "one"}))
        token = client.cookies[access.COOKIE]
    assert token.encode() not in b"".join(p.read_bytes() for p in cfg.data.iterdir())
    with running(cfg, cookies={access.COOKIE: token}) as client:
        ok(client.get("/api/batches"))
    with running(config(tmp_path, password="two"), cookies={access.COOKIE: token}) as client:
        error(client.get("/api/batches"), 401, "login_required")


def test_the_cookie_is_only_sent_over_https_when_there_is_https(tmp_path: Path) -> None:
    with running(config(tmp_path, password="one"), base_url="https://localhost") as client:
        assert "secure" in client.post("/api/login", json={"password": "one"}).headers["set-cookie"].lower()


def test_guessing_is_slowed_down(locked: TestClient) -> None:
    for _ in range(access.PER_CLIENT):
        error(locked.post("/api/login", json={"password": "wrong"}), 401, "wrong_password")
    answer = locked.post("/api/login", json={"password": "Bläh-42"})
    assert 0 < error(answer, 429, "too_many_attempts")["seconds"] <= access.WINDOW_SECONDS
    assert int(answer.headers["retry-after"]) > 0


@pytest.mark.parametrize(
    ("headers", "allowed"),
    [
        ({}, True),  # curl
        ({"Origin": "http://localhost"}, True),
        ({"Origin": "http://localhost:80"}, True),
        ({"Origin": "http://localhost:5173"}, False),
        ({"Origin": "https://evil.example"}, False),
        ({"Origin": "null"}, False),
        ({"Origin": "http://[broken"}, False),
        ({"Sec-Fetch-Site": "same-origin", "Origin": "https://plans.example"}, True),  # behind a proxy
        ({"Sec-Fetch-Site": "none"}, True),
        ({"Sec-Fetch-Site": "same-site", "Origin": "http://localhost"}, False),
        ({"Sec-Fetch-Site": "cross-site"}, False),
    ],
)
def test_other_web_sites_cannot_change_anything(client: TestClient, headers: dict[str, str], allowed: bool) -> None:
    answer = client.post("/api/batches", json={"name": "x"}, headers=headers)
    if allowed:
        ok(answer, 201)
    else:
        error(answer, 403, "cross_origin")
        assert ok(client.get("/api/batches")) == []


def test_a_form_of_another_site_cannot_pose_as_json(client: TestClient) -> None:
    answer = client.post("/api/batches", content='{"name": "x"}', headers={"Content-Type": "text/plain"})
    error(answer, 422, "validation_failed")


def test_only_known_host_names_are_answered(tmp_path: Path, web: Path) -> None:
    with running(config(tmp_path)) as client:
        for host in ("localhost", "LOCALHOST:8000", "127.0.0.1:18110", "[::1]", "[::1]:8000", "localhost."):
            assert client.get("/api/session", headers={"Host": host}).status_code == 200, host
        for host in ("evil.example", "localhost.evil.example:8000", "[::2]:8000", "", "evil.example#localhost"):
            error(client.get("/api/session", headers={"Host": host}), 400, "unknown_host")
            error(client.get("/", headers={"Host": host}), 400, "unknown_host")
        ok(client.get("/api/health", headers={"Host": "10.0.0.7"}))
    with running(config(tmp_path, hosts=None)) as client:
        ok(client.get("/api/session", headers={"Host": "anything"}))


def test_a_prefix_in_front_of_the_app_does_not_open_a_way_around_the_login(tmp_path: Path) -> None:
    with running(config(tmp_path, password="one"), root_path="/coilmin") as client:
        error(client.get("/api/batches"), 401, "login_required")
        error(client.get("/coilmin/api/batches"), 401, "login_required")


def test_large_requests_are_refused_whatever_they_say_about_their_size(client: TestClient) -> None:
    chunk = b" " * (1024 * 1024)
    headers = {"Content-Type": "application/json"}
    error(client.post("/api/batches", content=(chunk for _ in range(12)), headers=headers), 413, "too_large")
    error(client.post("/api/batches", content=chunk * 12, headers=headers), 413, "too_large")
    ok(client.post("/api/batches", content=(b'{"name": "x"', chunk, b"}"), headers=headers), 201)


def test_unknown_addresses_and_methods(client: TestClient) -> None:
    for path in ("/api", "/api/", "/api/nothing", "/api/batches/x/y/z", "/api/batches/", "/api/openapi.json"):
        error(client.get(path), 404, "not_found")
    error(client.delete("/api/health"), 405, "method_not_allowed")


def test_every_answer_has_the_security_headers(client: TestClient) -> None:
    for path in ("/", "/api/health", "/api/nothing", "/assets/app-1a2b.js"):
        headers = client.get(path).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert "script-src 'self';" in headers["content-security-policy"]
        assert headers["x-frame-options"] == "DENY"
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_an_unexpected_error_does_not_leak_details(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*args: object) -> None:
        raise RuntimeError("the password is swordfish")

    monkeypatch.setattr(routes.Planning, "summaries", explode)
    answer = client.get("/api/batches")
    error(answer, 500, "internal_error")
    assert "swordfish" not in answer.text and answer.headers["x-content-type-options"] == "nosniff"


def test_the_web_files(client: TestClient) -> None:
    for path in ("/", "/index.html", "/batches/abc", "/anything/deep/er"):
        answer = client.get(path)
        assert "<title>Coilmin" in answer.text and answer.headers["cache-control"] == "no-cache", path
    script = client.get("/assets/app-1a2b.js")
    assert "immutable" in script.headers["cache-control"] and "javascript" in script.headers["content-type"]
    error(client.get("/assets/gone.js"), 404, "not_found")
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "//secret.txt", "/%00.txt"):
        assert "secret" not in client.get(path).text


def test_the_api_works_without_the_web_files(tmp_path: Path) -> None:
    with running(config(tmp_path)) as client:
        ok(client.get("/api/lines"))
        error(client.get("/"), 404, "not_found")


def test_settings_from_the_environment(tmp_path: Path) -> None:
    default = Config.from_env({})
    assert default.password is None and default.jobs == 1 and default.workers >= 1
    assert default.hosts == {"localhost", "127.0.0.1", "[::1]"}
    env = {"COILMIN_PASSWORD": "p", "COILMIN_WORKERS": "3", "COILMIN_JOBS": "2", "COILMIN_HOSTS": "Plans.example, 10.0.0.7"}
    c = Config.from_env(env | {"COILMIN_DATA": str(tmp_path)})
    assert (c.password, c.workers, c.jobs, c.data) == ("p", 3, 2, tmp_path)
    assert c.hosts == {"plans.example", "10.0.0.7"} and "'p'" not in repr(c)
    assert Config.from_env({"COILMIN_HOSTS": "*", "COILMIN_PASSWORD": ""}).hosts is None
    for wrong in ("0", "-1", "two", "1.5"):
        with pytest.raises(ValueError, match="COILMIN_WORKERS"):
            Config.from_env({"COILMIN_WORKERS": wrong})


def test_cores_respect_the_quota_of_the_container(tmp_path: Path) -> None:
    (tmp_path / "cpu.max").write_text("150000 100000\n")
    assert usable_cores(tmp_path) == 1
    (tmp_path / "cpu.max").write_text("max 100000\n")
    everything = usable_cores(tmp_path)
    assert everything >= 1
    (tmp_path / "cpu.max").unlink()
    (tmp_path / "cpu").mkdir()
    (tmp_path / "cpu/cpu.cfs_quota_us").write_text("100000")
    (tmp_path / "cpu/cpu.cfs_period_us").write_text("100000")
    assert usable_cores(tmp_path) == 1

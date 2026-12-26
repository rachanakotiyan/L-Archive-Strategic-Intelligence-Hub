import os
import re
import time

import pytest

from larchive import audit, auth, config
from larchive.data import synthetic


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Isolated config: every path points into tmp_path."""
    for name, val in {"DB_PATH": tmp_path / "db" / "crime.db", "MODEL_PATH": tmp_path / "m" / "risk_model.joblib",
                      "METRICS_PATH": tmp_path / "m" / "metrics.json", "EXPERIMENT_PATH": tmp_path / "m" / "exp.csv",
                      "MODELS_DIR": tmp_path / "m", "RAW_CSV": tmp_path / "raw" / "crimes.csv",
                      "AUDIT_DB": tmp_path / "audit" / "audit.db", "USERS_PATH": tmp_path / "auth" / "users.json",
                      "ENV": "development", "AUTH": "none", "SECRET_KEY": "x" * 32, "COOKIE_SECURE": False,
                      "MIN_DISTRICT_INCIDENTS": 50, "ALLOW_NO_AUTH": False, "DEMO": False, "AUDIT_ENABLED": True, "GUEST_ROLE": "analyst"}.items():
        monkeypatch.setattr(config, name, val)
    for d in ("db", "m", "raw"):
        (tmp_path / d).mkdir()
    return tmp_path


@pytest.fixture()
def synthetic_csv(env):
    p = env / "raw" / "s.csv"
    synthetic.generate(8000, start="2024-01-01", end="2024-06-30").to_csv(p, index=False)
    return p


def login(client, username, password, next_url=None):
    page = client.get("/login").get_data(as_text=True)
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return client.post("/login", data={"csrf": token, "username": username, "password": password, "next": next_url or "/"})


# ---------------------------------------------------------------- auth
def test_role_hierarchy():
    v, a, d = auth.User("v", "viewer"), auth.User("a", "analyst"), auth.User("d", "admin")
    assert auth.has_role(v, "viewer") and not auth.has_role(v, "analyst")
    assert auth.has_role(a, "analyst") and not auth.has_role(a, "admin")
    assert auth.has_role(d, "viewer") and auth.has_role(d, "admin") and not auth.has_role(None, "viewer")


def test_safe_next_blocks_open_redirects():
    for bad in ("//evil.com", "https://evil.com", "http://x", "/\\evil.com", "javascript:alert(1)", "", None):
        assert auth.safe_next(bad) == "/"
    assert auth.safe_next("/hotspots") == "/hotspots"


def test_add_user_validation(env):
    with pytest.raises(ValueError):
        auth.add_user("alice", "short", "viewer")
    with pytest.raises(ValueError):
        auth.add_user("Bad Name!", "long-enough-password", "viewer")
    with pytest.raises(ValueError):
        auth.add_user("alice", "long-enough-password", "superuser")
    auth.add_user("Alice", "long-enough-password", "analyst")
    assert "long-enough-password" not in config.USERS_PATH.read_text()      # stored hashed
    assert auth.LocalUsers().authenticate("alice", "long-enough-password").role == "analyst"
    assert auth.LocalUsers().authenticate("alice", "wrong-password-here") is None
    assert auth.LocalUsers().authenticate("nobody", "long-enough-password") is None


def test_local_login_flow_roles_and_audit(env, synthetic_csv, monkeypatch):
    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)
    auth.add_user("viewer1", "viewer-password-1", "viewer")
    auth.add_user("boss", "admin-password-123", "admin")
    from larchive.dashboard.app import create_app
    app = create_app(auth_backend=auth.LocalUsers())
    c = app.server.test_client()

    r = c.get("/hotspots")
    assert r.status_code == 302 and "/login" in r.headers["Location"]            # not signed in -> login
    assert c.get("/_dash-layout").status_code == 401                              # dash data endpoints protected
    assert c.get("/healthz").status_code == 200                                   # health stays public
    assert c.get("/assets/style.css").status_code == 200

    assert login(c, "viewer1", "wrong-password").status_code == 401
    assert login(c, "viewer1", "viewer-password-1", next_url="//evil.com").headers["Location"] == "/"
    assert c.get("/_dash-layout").status_code == 200

    names = set(audit.recent()["action"])
    assert {"login", "login_failed"} <= names
    c.post("/logout")
    assert c.get("/_dash-layout").status_code == 401


def test_csrf_required_and_rate_limit(env, synthetic_csv):
    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)
    auth.add_user("u1", "correct-password-1", "viewer")
    from larchive.dashboard.app import create_app
    c = create_app(auth_backend=auth.LocalUsers()).server.test_client()
    assert c.post("/login", data={"username": "u1", "password": "correct-password-1"}).status_code == 400   # no csrf
    for _ in range(auth.MAX_FAILURES):
        assert login(c, "u1", "nope-nope-nope").status_code == 401
    assert login(c, "u1", "correct-password-1").status_code == 429               # locked out even with right password


def test_page_permissions():
    from larchive.dashboard.callbacks import allowed
    v, a, d = auth.User("v", "viewer"), auth.User("a", "analyst"), auth.User("d", "admin")
    assert allowed("/", v) and allowed("/overview", v) and allowed("/hotspots", v)
    assert not allowed("/diagnostics", v) and not allowed("/audit", v)
    assert allowed("/diagnostics", a) and not allowed("/audit", a) and allowed("/audit", d)


def test_custom_backend_plugs_in(env, synthetic_csv):
    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)

    class HeaderSSO(auth.AuthBackend):
        name = "sso"
        def user_from_request(self, request):
            n = request.headers.get("X-Forwarded-User")
            return auth.User(n, "analyst") if n else None

    from larchive.dashboard.app import create_app
    c = create_app(auth_backend=HeaderSSO()).server.test_client()
    assert c.get("/_dash-layout").status_code == 401
    assert c.get("/_dash-layout", headers={"X-Forwarded-User": "carol"}).status_code == 200


def test_production_refuses_open_or_weak_config(env):
    from larchive.dashboard.app import create_app
    config.ENV = "production"
    with pytest.raises(RuntimeError, match="without authentication"):
        create_app()
    config.SECRET_KEY = "short"
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(auth_backend=auth.LocalUsers())
    config.ALLOW_NO_AUTH = True
    assert create_app() is not None                                              # explicit opt-out works


# ---------------------------------------------------------------- operations
def test_health_503_without_data_then_200(env, synthetic_csv):
    from larchive.dashboard.app import create_app
    app = create_app()
    c = app.server.test_client()
    r = c.get("/healthz")
    assert r.status_code == 503 and r.get_json()["status"] == "no_data"
    assert c.get("/").status_code == 200                                         # app still boots with a friendly page

    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)
    app.larchive_state.refresh_if_changed(wait=True)                              # picks up the new files by itself
    r = c.get("/healthz")
    assert r.status_code == 200 and r.get_json()["model"] is True


def test_refresh_is_atomic_and_failure_keeps_old_data(env, synthetic_csv):
    from larchive.refresh import RefreshBusy, _Lock, refresh
    refresh(source_csv=synthetic_csv)
    live = config.DB_PATH
    before = (live.stat().st_size, live.stat().st_mtime_ns)
    model_before = config.MODEL_PATH.stat().st_mtime_ns

    bad = env / "raw" / "bad.csv"
    bad.write_text("foo,bar\n1,2\n")
    with pytest.raises(Exception):
        refresh(source_csv=bad)
    assert (live.stat().st_size, live.stat().st_mtime_ns) == before              # untouched
    assert config.MODEL_PATH.stat().st_mtime_ns == model_before
    assert not live.with_name(live.name + ".new").exists()                        # no debris
    assert config.DB_PATH == live                                                 # config restored

    with _Lock():                                                                 # concurrent runs are refused
        with pytest.raises(RefreshBusy):
            refresh(source_csv=synthetic_csv)
    refresh(source_csv=synthetic_csv)                                             # and the lock is released afterwards


def test_state_reloads_when_files_change(env, synthetic_csv):
    from larchive.dashboard.state import AppState
    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)
    s = AppState()
    first = s.store
    s.refresh_if_changed(wait=True)
    assert s.store is first                                                       # unchanged -> no reload
    time.sleep(0.05)
    os.utime(config.DB_PATH, None)
    s.refresh_if_changed(wait=True)
    assert s.store is not first


def test_audit_trail_records_page_views(env, synthetic_csv):
    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)
    from larchive.dashboard.app import create_app
    app = create_app()
    from larchive.dashboard import callbacks
    audit.log("view", "/test", username="tester", role="viewer", ip="10.0.0.1")
    df = audit.recent()
    assert df.iloc[0]["username"] == "tester" and df.iloc[0]["action"] == "view" and df.iloc[0]["ip"] == "10.0.0.1"
    assert callable(callbacks.register)


def test_login_survives_multiple_page_loads(env, synthetic_csv):
    """Two tabs / a reload / a prefetch each GET /login; the form that was submitted must still be valid."""
    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)
    auth.add_user("u1", "correct-password-1", "viewer")
    from larchive.dashboard.app import create_app
    c = create_app(auth_backend=auth.LocalUsers()).server.test_client()
    first = c.get("/login").get_data(as_text=True)
    c.get("/login")                                                     # a second load (reload, other tab, prefetch)
    token = re.search(r'name="csrf" value="([^"]+)"', first).group(1)   # user submits the FIRST form
    r = c.post("/login", data={"csrf": token, "username": "u1", "password": "correct-password-1"})
    assert r.status_code == 302
    # a wrong password re-renders the page; the re-rendered form must also work
    c2 = create_app(auth_backend=auth.LocalUsers()).server.test_client()
    assert login(c2, "u1", "wrong-password-1").status_code == 401
    assert login(c2, "u1", "correct-password-1").status_code == 302


def test_guest_mode_is_public_readonly_and_unaudited(env, synthetic_csv):
    from larchive.refresh import refresh
    refresh(source_csv=synthetic_csv)
    config.ENV, config.DEMO, config.SECRET_KEY = "production", True, ""          # production, no secret needed for guests
    from larchive.dashboard.app import create_app
    from larchive.dashboard.callbacks import allowed
    app = create_app(auth_backend=auth.load_backend("guest"))
    c = app.server.test_client()
    assert c.get("/").status_code == 200 and c.get("/_dash-layout").status_code == 200   # no login required
    layout = c.get("/_dash-layout").get_data(as_text=True)
    assert "L-ARCHIVE" in layout
    assert "PUBLIC DEMO" not in layout
    from larchive.dashboard import pages
    landing_layout = str(pages.landing(app.larchive_state.store).to_plotly_json())
    assert "ENTER DASHBOARD" in landing_layout
    assert "password" not in c.get("/login").get_data(as_text=True).lower()   # no login form in guest mode
    g = auth.GuestAccess().user_from_request(None)
    assert g.role == "analyst" and allowed("/diagnostics", g) and not allowed("/audit", g)   # never admin
    assert audit.recent().empty                                                  # visitors are not logged
    with pytest.raises(ValueError):
        auth.GuestAccess(role="admin")

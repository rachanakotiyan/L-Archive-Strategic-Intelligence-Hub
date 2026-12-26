"""Authentication & authorisation hooks.

Pick a backend with LARCHIVE_AUTH:
    none                      development only; everyone is a local admin (refused in production)
    guest                     public read-only demo: no login, never admin, visitors are not audit-logged
    local                     demo-grade username/password login using data/auth/users.json
    package.module:ClassName  YOUR backend (SSO, LDAP, OIDC proxy headers, ...): subclass AuthBackend

Plugging in your own authentication = implement ONE class:

    from larchive.auth import AuthBackend, User

    class HeaderSSO(AuthBackend):
        name = "sso"
        uses_login_form = False                       # your proxy does the login
        def user_from_request(self, request):         # called on every request
            name = request.headers.get("X-Forwarded-User")
            return User(name, role="analyst") if name else None   # None -> 401

then set LARCHIVE_AUTH=mycompany.auth:HeaderSSO. Roles (viewer < analyst < admin) and the
audit log work unchanged. Behind a proxy that sets identity headers, make sure the app is
reachable ONLY through that proxy.
"""
from __future__ import annotations

import argparse
import getpass
import importlib
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, abort, g, jsonify, redirect, render_template_string, request, session
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from larchive import audit, config

ROLES = ("viewer", "analyst", "admin")
MIN_PASSWORD_LENGTH = 10
USERNAME_RE = re.compile(r"^[a-z0-9._-]{2,40}$")
_DUMMY_HASH = generate_password_hash("timing-equaliser-not-a-password")
MAX_FAILURES, FAILURE_WINDOW_S = 5, 600


@dataclass(frozen=True)
class User:
    username: str
    role: str = "viewer"


def has_role(user: User | None, minimum: str) -> bool:
    return user is not None and user.role in ROLES and ROLES.index(user.role) >= ROLES.index(minimum)


# ------------------------------------------------------------------ backends
class AuthBackend:
    """Subclass this to plug in your own authentication."""
    name = "custom"
    uses_login_form = False
    needs_secret = True            # False for backends that never store a session

    def user_from_request(self, request) -> User | None:
        """Identify the caller from the request itself (headers, tokens, client certs). None = not identified."""
        return None

    def authenticate(self, username: str, password: str) -> User | None:
        """Check credentials from the built-in login form. Only called if uses_login_form is True."""
        return None

    def lookup(self, username: str) -> User | None:
        """Re-validate a user already in the session (so removed/changed users take effect). None = invalid."""
        return None


class NoAuth(AuthBackend):
    name = "none"
    needs_secret = False

    def user_from_request(self, request) -> User:
        return User("local", "admin")


class GuestAccess(AuthBackend):
    """Public read-only demo: everyone is a 'guest' with a limited role, no login. Never admin.
    Pair with LARCHIVE_DEMO=1. Only use with public data. Visitor activity is not audit-logged."""
    name = "guest"
    needs_secret = False

    def __init__(self, role: str | None = None):
        self.role = role or config.GUEST_ROLE
        if self.role not in ("viewer", "analyst"):
            raise ValueError("LARCHIVE_GUEST_ROLE must be 'viewer' or 'analyst' (guests are never admins)")

    def user_from_request(self, request) -> User:
        return User("guest", self.role)


class LocalUsers(AuthBackend):
    """Demo-grade: salted scrypt hashes in a JSON file. Fine for a small team; replace with SSO for anything larger."""
    name = "local"
    uses_login_form = True

    def __init__(self, path: Path | None = None):
        self._path = path
        self._cache: tuple[float, dict] | None = None

    def _users(self) -> dict:
        path = Path(self._path or config.USERS_PATH)
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            return {}
        if self._cache is None or self._cache[0] != mtime:
            self._cache = (mtime, json.loads(path.read_text()))
        return self._cache[1]

    def authenticate(self, username: str, password: str) -> User | None:
        rec = self._users().get((username or "").strip().lower())
        ok = check_password_hash(rec["hash"] if rec else _DUMMY_HASH, password or "")   # same work either way
        return User(username.strip().lower(), rec["role"]) if rec and ok and rec.get("role") in ROLES else None

    def lookup(self, username: str) -> User | None:
        rec = self._users().get(username)
        return User(username, rec["role"]) if rec and rec.get("role") in ROLES else None


def add_user(username: str, password: str, role: str, path: Path | None = None) -> None:
    username = username.strip().lower()
    if not USERNAME_RE.match(username):
        raise ValueError("username must be 2-40 characters: a-z 0-9 . _ -")
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    path = Path(path or config.USERS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    users = json.loads(path.read_text()) if path.exists() else {}
    users[username] = {"hash": generate_password_hash(password), "role": role}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(users, indent=2))
    try:
        os.chmod(tmp, 0o600)
    except OSError:  # pragma: no cover (Windows)
        pass
    os.replace(tmp, path)


def load_backend(spec: str | None = None) -> AuthBackend:
    spec = (spec or config.AUTH or "none").strip()
    if spec == "none":
        return NoAuth()
    if spec == "local":
        return LocalUsers()
    if spec == "guest":
        return GuestAccess()
    if ":" in spec:
        mod, cls = spec.split(":", 1)
        return getattr(importlib.import_module(mod), cls)()
    raise ValueError(f"Unknown LARCHIVE_AUTH '{spec}'. Use none, local, or package.module:ClassName")


# ------------------------------------------------------------------ flask wiring
def current_user() -> User | None:
    return getattr(g, "user", None)


class RateLimiter:
    """Per-process login throttle. Behind several workers, also rate-limit at the proxy."""

    def __init__(self):
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < FAILURE_WINDOW_S]
            self._hits[key] = hits
            return len(hits) >= MAX_FAILURES

    def fail(self, key: str) -> None:
        with self._lock:
            self._hits.setdefault(key, []).append(time.time())

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


def safe_next(target: str | None) -> str:
    """Only same-site relative paths: blocks open redirects such as //evil.com or https://evil.com."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target if not urlparse(target).netloc and not urlparse(target).scheme else "/"


LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · L-Archive</title><style>
:root{--bg:#060607;--panel:#0e0e10;--line:#26262b;--text:#e6e6e6;--muted:#8a8f98;--red:#e74c3c;--red-dim:#8b0000;
--font:ui-monospace,"Cascadia Mono",Consolas,"Courier New",monospace}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(ellipse at 50% 0,#1a0b0b,var(--bg) 60%);
color:var(--text);font-family:var(--font);font-size:14px}
.box{width:min(380px,92vw);background:var(--panel);border:1px solid var(--line);border-radius:4px;padding:30px 28px;box-shadow:0 0 40px rgba(231,76,60,.10)}
h1{margin:0;color:var(--red);letter-spacing:6px;font-size:22px;text-shadow:0 0 14px rgba(231,76,60,.35)}
.sub{color:var(--muted);font-size:10px;letter-spacing:2.4px;margin:4px 0 26px}
label{display:block;color:var(--red);font-size:10.5px;letter-spacing:2px;margin:16px 0 6px}
input{width:100%;padding:10px 12px;background:#141417;border:1px solid var(--line);border-radius:3px;color:var(--text);font:inherit}
input:focus{outline:none;border-color:var(--red)}
button{width:100%;margin-top:24px;padding:11px;background:var(--red-dim);border:1px solid var(--red);color:#fff;letter-spacing:3px;font:inherit;cursor:pointer;border-radius:3px}
button:hover{background:#a30000}.err{margin-top:16px;padding:9px 12px;border-left:3px solid var(--red);background:#1a0e0e;font-size:12.5px}
.note{margin-top:22px;color:var(--muted);font-size:11px;line-height:1.5}</style></head><body>
<form class="box" method="post" action="/login" autocomplete="off">
<h1>L-ARCHIVE</h1><div class="sub">STRATEGIC INTELLIGENCE HUB</div>
<input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="next" value="{{ next }}">
<label for="u">USERNAME</label><input id="u" name="username" autocomplete="username" required autofocus>
<label for="p">PASSWORD</label><input id="p" name="password" type="password" autocomplete="current-password" required>
{% if error %}<div class="err">{{ error }}</div>{% endif %}
<button type="submit">SIGN IN</button>
<div class="note">Authorised use only. Activity on this system is logged.</div></form></body></html>"""

PUBLIC_PATHS = {"/login", "/logout", "/healthz"}
PUBLIC_PREFIXES = ("/assets/", "/_favicon.ico")


def install(server: Flask, backend: AuthBackend) -> None:
    secret = config.SECRET_KEY
    if config.ENV == "production":
        if backend.name == "none" and not config.ALLOW_NO_AUTH:
            raise RuntimeError("Refusing to start in production without authentication. Set LARCHIVE_AUTH=local "
                               "(or your own backend). To run open anyway, set LARCHIVE_ALLOW_NO_AUTH=1.")
        if backend.needs_secret and len(secret) < 16:
            raise RuntimeError("LARCHIVE_SECRET_KEY must be set to a random string of 16+ characters in production "
                               "(e.g. `python -c \"import secrets; print(secrets.token_hex(32))\"`).")
    server.secret_key = secret or secrets.token_hex(32)       # per-process random key is fine for development only
    server.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                         SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
                         PERMANENT_SESSION_LIFETIME=timedelta(hours=config.SESSION_HOURS))
    if config.TRUST_PROXY:
        server.wsgi_app = ProxyFix(server.wsgi_app, x_for=1, x_proto=1, x_host=1)  # type: ignore[method-assign]
    limiter = RateLimiter()

    def resolve() -> User | None:
        u = backend.user_from_request(request)
        if u is not None:
            return u
        name = session.get("user")
        return backend.lookup(name) if name else None

    @server.before_request
    def guard():
        path = request.path
        if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
            return None
        user = resolve()
        if user is None:
            if path.startswith("/_dash") or request.method != "GET" or not backend.uses_login_form:
                return jsonify(error="authentication required"), 401
            return redirect("/login?next=" + path)
        g.user = user
        return None

    @server.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if resp.mimetype == "text/html" and backend.name != "none":
            resp.headers["Cache-Control"] = "no-store"
        return resp

    if not backend.uses_login_form:
        return

    def render(error: str | None = None, status: int = 200):
        if not session.get("csrf"):                 # keep the same token across reloads / tabs / failed attempts
            session["csrf"] = secrets.token_urlsafe(24)
        html = render_template_string(LOGIN_HTML, csrf=session["csrf"], error=error,
                                      next=safe_next(request.values.get("next")))
        return html, status

    @server.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render()
        form = request.form
        expected = session.get("csrf")
        if not expected or not secrets.compare_digest(expected, form.get("csrf", "")):   # empty token never matches
            return render("Session expired. Please try again.", 400)
        username = (form.get("username") or "").strip().lower()
        key = f"{request.remote_addr}|{username}"
        if limiter.blocked(key):
            audit.log("login_blocked", {"username": username}, ip=request.remote_addr)
            return render("Too many attempts. Try again in a few minutes.", 429)
        user = backend.authenticate(username, form.get("password") or "")
        if user is None:
            limiter.fail(key)
            audit.log("login_failed", {"username": username}, ip=request.remote_addr)
            return render("Invalid username or password.", 401)
        limiter.clear(key)
        next_url = safe_next(form.get("next"))
        session.clear()
        session["user"] = user.username
        session.permanent = True
        audit.log("login", "", username=user.username, role=user.role, ip=request.remote_addr)
        return redirect(next_url)

    @server.route("/logout", methods=["POST"])
    def logout():
        user = resolve()
        if user:
            audit.log("logout", "", username=user.username, role=user.role, ip=request.remote_addr)
        session.clear()
        return redirect("/login")


def main() -> None:
    ap = argparse.ArgumentParser(description="Create or update a local dashboard user (LARCHIVE_AUTH=local).")
    ap.add_argument("username")
    ap.add_argument("--role", choices=ROLES, default="viewer")
    ap.add_argument("--password", help="omit to be prompted (recommended; avoids shell history)")
    a = ap.parse_args()
    pw = a.password or getpass.getpass("Password: ")
    if not a.password and getpass.getpass("Repeat password: ") != pw:
        raise SystemExit("Passwords do not match.")
    try:
        add_user(a.username, pw, a.role)
    except ValueError as exc:
        raise SystemExit(f"Error: {exc}")
    print(f"User '{a.username.strip().lower()}' saved with role '{a.role}' -> {config.USERS_PATH}")


if __name__ == "__main__":
    main()

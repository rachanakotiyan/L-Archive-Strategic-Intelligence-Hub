# Deploying L-Archive

## Quick start (Docker)
```bash
cp .env.example .env            # then edit: set LARCHIVE_SECRET_KEY (see the comment in the file)
docker compose up -d --build    # starts the dashboard and the daily refresh job
docker compose run --rm app python lar.py adduser alice --role admin   # prompts for a password
```
The first refresh downloads about 3 years of Chicago data and trains the model (several minutes). Until then
`/healthz` returns 503 and the dashboard shows "No data yet"; it switches over by itself, no restart.
Open http://localhost:8050 (see "HTTPS" below: sign-in needs HTTPS unless you set `LARCHIVE_COOKIE_SECURE=0` for a local test).

## Configuration (environment variables)
| Variable | Default | Purpose |
|---|---|---|
| `LARCHIVE_ENV` | development | `production` enables strict startup checks |
| `LARCHIVE_AUTH` | none | `none`, `local`, or `package.module:ClassName` (your backend) |
| `LARCHIVE_SECRET_KEY` | (random per start) | Signs session cookies. Required (16+ chars) in production |
| `LARCHIVE_ALLOW_NO_AUTH` | 0 | Explicit opt-out; production refuses to start with `none` otherwise |
| `LARCHIVE_COOKIE_SECURE` | 1 in production | Cookies only over HTTPS |
| `LARCHIVE_TRUST_PROXY` | 0 | 1 when behind nginx/Caddy/ALB so audit IPs are real |
| `LARCHIVE_SESSION_HOURS` | 8 | Session lifetime |
| `LARCHIVE_LOG_FORMAT` / `_LEVEL` | text / INFO | `json` for log aggregators |
| `LARCHIVE_MAP_STYLE` | carto-darkmatter | `white-bg` if map tiles are blocked |
| `LARCHIVE_DB`, `LARCHIVE_AUDIT_DB`, `LARCHIVE_USERS` | under `data/` | Override file locations |
| `SOCRATA_APP_TOKEN` | none | Free token avoids download rate limits |

## Roles
`viewer` sees Overview, Hotspots, Typical Risk, Emerging Activity, Patterns. `analyst` adds Diagnostics. `admin` adds the Audit Log.
Change the page-to-role map in `dashboard/pages.py` (`PAGE_ROLE`).

## Plugging in your own authentication
Implement one class and point `LARCHIVE_AUTH` at it. Nothing else changes: roles, the audit log and the sign-out UI all follow.
```python
# mycompany/auth.py
from larchive.auth import AuthBackend, User

class HeaderSSO(AuthBackend):
    name = "sso"
    uses_login_form = False                        # your identity proxy handles sign-in
    def user_from_request(self, request):          # runs on every request
        name = request.headers.get("X-Forwarded-User")
        return User(name, role="analyst") if name else None     # None -> 401
```
`LARCHIVE_AUTH=mycompany.auth:HeaderSSO`. For a password form, set `uses_login_form = True` and implement `authenticate(username, password)` and
`lookup(username)` (see `LocalUsers`). If you trust identity headers, make sure the app is reachable ONLY through your proxy.

## Data refresh
`python lar.py refresh` (the `refresh` service runs it every 24h). It builds the new database and model beside the live ones and swaps
them in with atomic renames only if every step succeeds. A failed download or crash leaves the current data untouched. The dashboard
detects the new files and reloads in the background. Re-run `python lar.py experiment` now and then to refresh the Diagnostics comparison.

## HTTPS
Run behind a TLS-terminating proxy and set `LARCHIVE_TRUST_PROXY=1`. Minimal Caddy example:
```
larchive.example.com {
    reverse_proxy app:8050
}
```

## Backups
Back up the `larchive-data` volume's `auth/` (users) and `audit/` (audit trail). The crime database and models are rebuilt by `refresh`.

## Production checklist
- [ ] Strong `LARCHIVE_SECRET_KEY`; `.env` not committed
- [ ] HTTPS in front; `LARCHIVE_TRUST_PROXY=1`
- [ ] Authentication backend decided (local login is demo-grade: fine for a small team, use SSO beyond that)
- [ ] Users created; default accounts none
- [ ] Audit database backed up and its retention policy agreed
- [ ] Rate limiting also applied at the proxy (the built-in login throttle is per worker process)
- [ ] Legal/ethics review of use: the dashboard is decision support about places and times, never about individuals

## Known limits
- SQLite and an in-memory dataset suit one node and a few million rows. Beyond that, move to Postgres and a query layer.
- Each gunicorn worker holds its own copy of the data (roughly 100-300 MB for 500k incidents after a reload).
- Audit writes fail open (a failed write is logged, the request continues). Change `audit.log` to fail closed if your policy requires it.
- The Docker image itself was not built in the environment where this was developed (no Docker daemon). The gunicorn command, refresh,
  health check, login and reload flow were all tested directly. Run `docker compose up --build` once and tell me if anything differs.


## Public demo

For a link anyone can open (portfolio), use `Dockerfile.demo` / `render.yaml` with `LARCHIVE_AUTH=guest`. See [DEMO.md](DEMO.md). Guest mode is never admin and does not store visitor IPs. Do not use it for private data.

## Settings added for the demo

`LARCHIVE_AUTH=guest`, `LARCHIVE_GUEST_ROLE` (viewer|analyst), `LARCHIVE_DEMO=1` (banner), `LARCHIVE_AUDIT=0`, `LARCHIVE_WORKERS`, `LARCHIVE_AUTO_REFRESH_HOURS`, `LARCHIVE_NO_BOOTSTRAP`, `LARCHIVE_REFRESH_YEARS`, `PORT`.

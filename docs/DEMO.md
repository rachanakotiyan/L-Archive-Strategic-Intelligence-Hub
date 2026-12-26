# Public demo (for your portfolio)

A visitor opens the link and sees the dashboard immediately: **no login, read-only, no personal data**.
Your private deployment (local users, admin, audit log) is unchanged: this is a separate image.

## How it differs from the real deployment

| | Real deployment (`Dockerfile`) | Public demo (`Dockerfile.demo`) |
|---|---|---|
| Auth | `LARCHIVE_AUTH=local` (or your hook) | `LARCHIVE_AUTH=guest`: everyone is a guest |
| Role | admin / analyst / viewer | guest is **analyst** (sees Diagnostics), **never admin** |
| Audit log | on | **off**: visitor IPs are not stored |
| Data | refreshed daily from the portal | **baked in at build time** (1 year), redeploy to update |
| Banner | none | "PUBLIC DEMO ... not for operational use" |

Set `LARCHIVE_GUEST_ROLE=viewer` to hide Diagnostics from visitors. Admin is refused.

## Try it locally (needs Docker and internet for the build)

```powershell
docker build -f Dockerfile.demo -t larchive-demo .
docker run --rm -p 8050:8050 larchive-demo
# open http://localhost:8050
```

The build downloads one year of Chicago data, trains and runs all analyses (a few minutes).
`--build-arg DEMO_YEARS=2` bakes more history (more RAM, slower build).

## Hosting options

* **Render (free)**: `render.yaml` is included. Push the repo to GitHub, then Render dashboard -> New -> Blueprint -> pick the repo. Free instances sleep when idle, so the first visit takes ~30-60 s to wake. They have 512 MB RAM.
* **Any Docker host** (Fly.io, Railway, a small VPS): build `Dockerfile.demo`, expose `$PORT` (default 8050), health check `/healthz`.
* **Small VPS ($4-6/mo)**: always on, no cold start. `docker run -d -p 80:8050 --restart unless-stopped larchive-demo`.

## Memory (measured here on ~250k synthetic rows, about one year of Chicago volume)

* data load + serve, 1 worker: gunicorn master ~300 MB peak, worker ~190 MB (shared pages), so roughly 300-350 MB total. Fits Render free (512 MB) but with little headroom.
* the refresh/training step peaks at ~440 MB, but it runs at **image build**, not on the free instance.
* Real data has more columns than my synthetic set; if the free instance restarts with out-of-memory errors, use `DEMO_YEARS=1` (default), or a 1 GB plan.

## Updating the demo data

Redeploy (Render: Manual Deploy -> Clear build cache & deploy). Or set `LARCHIVE_AUTO_REFRESH_HOURS=24` on a host with persistent memory headroom; the app reloads the new data without restart. Not recommended on the free tier (the refresh needs ~440 MB on top of the server).

## Checklist before you share the link

* Visit it yourself, check the Overview map loads and the banner shows.
* Put the link in `url:` of `l-archive.md` and set `status: live`.
* Take portfolio screenshots from the **real-data** instance, not from synthetic runs.

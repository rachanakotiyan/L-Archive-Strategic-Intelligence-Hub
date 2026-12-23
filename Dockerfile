# L-Archive dashboard. Build: docker build -t larchive .   Run: see docker-compose.yml and docs/DEPLOYMENT.md
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LARCHIVE_ENV=production LARCHIVE_HOME=/app PYTHONPATH=/app/src

WORKDIR /app
RUN useradd --create-home --uid 1000 larchive

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml lar.py ./
COPY src ./src
RUN mkdir -p data/raw data/db data/sample data/auth data/audit models && chown -R larchive:larchive /app
USER larchive

EXPOSE 8050
# 200 only once data is loaded; 503 while waiting for the first refresh
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8050/healthz', timeout=4)"

# --preload loads the data once and shares it between workers
CMD ["gunicorn", "--bind", "0.0.0.0:8050", "--workers", "2", "--threads", "4", "--timeout", "120", \
     "--preload", "--access-logfile", "-", "larchive.dashboard.app:create_server()"]

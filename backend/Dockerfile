# Production image for the Extensyv API and worker.
#   docker build -t extensyv-backend backend/
#   API:     docker run extensyv-backend                      (RUN_WORKER=false by default in this image)
#   worker:  docker run extensyv-backend python -m app.worker
#   migrate: docker run extensyv-backend alembic upgrade head
FROM python:3.12-slim AS build
WORKDIR /src
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY pyproject.toml ./
COPY app ./app
RUN python -m venv /opt/venv && /opt/venv/bin/pip install .

FROM python:3.12-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    ENV=production RUN_WORKER=false
RUN groupadd --system --gid 10001 extensyv && useradd --system --uid 10001 --gid extensyv --no-create-home extensyv \
    # where uploaded documents are sealed; a named volume mounts over it in production
    && mkdir -p /var/lib/extensyv/documents && chown 10001:10001 /var/lib/extensyv/documents
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY --chown=root:root app ./app
COPY --chown=root:root alembic.ini ./
COPY --chown=root:root migrations ./migrations
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"
# --proxy-headers: trust X-Forwarded-For/Proto from the reverse proxy only (FORWARDED_ALLOW_IPS)
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\" --no-server-header"]

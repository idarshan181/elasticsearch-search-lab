FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
WORKDIR /srv
# Dependencies come from the lock file, so the image does not pick up newer releases by itself.
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PATH=/srv/.venv/bin:$PATH
COPY server/app app
COPY viz viz
ENV VIZ_DIR=/srv/viz DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python", "-m", "app"]

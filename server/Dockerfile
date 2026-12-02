FROM docker:29-cli AS docker-cli
FROM ghcr.io/astral-sh/uv:0.11.7 AS uv
FROM python:3.14-slim-bookworm

COPY --from=uv /uv /usr/local/bin/uv
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /app/server
ENV PATH="/app/server/.venv/bin:$PATH" UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY alembic.ini ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

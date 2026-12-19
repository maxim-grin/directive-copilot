# One image for the app and the commands: `python -m copilot.migrate`,
# `copilot.ingest` and `copilot.search`.

FROM node:22.23.5-trixie-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.12.16-slim-trixie AS deps
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# The venv links to this stage's interpreter, which the last stage also has.
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN uv sync --locked --no-dev

FROM python:3.12.16-slim-trixie
WORKDIR /app
COPY --from=deps /app/.venv .venv
# Source layout, not an installed package: web/dist, the migrations, the PDFs,
# pyproject.toml (the version) and config/prices.yaml are found by paths relative to copilot/.
COPY pyproject.toml pyproject.toml
COPY copilot copilot
COPY data/raw data/raw
COPY config config
COPY --from=web /web/dist web/dist
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
# Numeric, so Kubernetes can check runAsNonRoot.
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "copilot.api:app", "--host", "0.0.0.0", "--port", "8000"]

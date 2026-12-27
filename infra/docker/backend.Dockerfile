FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/ ./
RUN uv sync --locked --no-dev
RUN useradd --system --uid 10001 flowcraft && install -d -o flowcraft /var/lib/flowcraft/artifacts
USER flowcraft
CMD ["uvicorn", "flowcraft.api.main:create_app", "--factory", "--no-access-log", "--host", "0.0.0.0", "--port", "8000"]

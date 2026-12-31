FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
WORKDIR /app
COPY uv.lock pyproject.toml ./
RUN uv sync --frozen --no-dev --no-cache --no-install-project
COPY app app
RUN uv sync --frozen --no-dev --no-cache
COPY migrations migrations
COPY alembic.ini .
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8000
CMD ["python","-m","app.main"]

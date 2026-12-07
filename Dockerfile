# The API image (M10). The same image also runs the Streamlit page and one-off jobs (db setup, ingest).
# Build context is the repo root; .dockerignore keeps .env, data/ and node_modules out, so no secret is baked in.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Dependencies first, so a code change doesn't reinstall them
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[ui]"

COPY config ./config
COPY scripts ./scripts
COPY eval/golden.yaml ./eval/golden.yaml

# Run as a normal user, not root. data/ and eval/results are mounted from the server at runtime.
RUN useradd --create-home --uid 1000 app && mkdir -p data eval/results && chown -R app /app
USER app

EXPOSE 8000
CMD ["uvicorn", "org_intel.api.app:app", "--host", "0.0.0.0", "--port", "8000"]

# Built in GitHub Actions or with `az acr build`; see docs/DELIVERY.md. Base images by digest.
FROM ghcr.io/astral-sh/uv:0.11.19@sha256:b46b03ddfcfbf8f547af7e9eaefdf8a39c8cebcba7c98858d3162bd28cf536f6 AS uv

# python:3.12-slim-trixie
FROM python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1 \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never
# The project itself is not installed, so its build backend, which no lockfile pins, is not needed.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra serve --extra openai --no-install-project
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/src \
    REGCITE_CACHE=/app/cache
COPY src src
# Fails the build, not the first generated request, if a provider's extra is missing from the image.
RUN python -c "import langchain_openai; print('provider import ok')"
COPY scripts/fetch_corpus.py scripts/fetch_model.py scripts/
# The committed records the page shows: extractive, the agent, and generated mode (E13, and Azure);
# and maritime-wide's two, which the image records but does not index (the app serves maritime).
COPY corpus/manifest.yaml corpus/eval-baseline.json corpus/agent-eval-baseline.json \
     corpus/eval-generated-baseline.json corpus/eval-generated-azure.json \
     corpus/eval-baseline-wide.json corpus/agent-eval-baseline-wide.json corpus/
# Fetched by digest and checked; a source that changed fails the build.
RUN python scripts/fetch_corpus.py && python scripts/fetch_model.py
# Embeds every passage, so that the container starts with its vectors and without network.
RUN python -m regcite.cli search "monitoring plan" --limit 1

# The same base: the virtual environment points at its interpreter.
FROM python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN python -m pip uninstall --yes --root-user-action=ignore pip \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin regcite
WORKDIR /app
# Owned by root: the running user can read it and change nothing.
COPY --from=build /app /app
# The commit this image is built from; the deploy workflow passes it (the build has no .git).
# Shown as X-RegCite-Commit and in /healthz, so the live app can be tied to a commit.
ARG REGCITE_COMMIT=unknown
ENV REGCITE_COMMIT=$REGCITE_COMMIT \
    PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    REGCITE_CACHE=/app/cache \
    PORT=8501
USER 10001
EXPOSE 8501
# Loading precedes listening, so no answer means no index. Container Apps ignores HEALTHCHECK:
# point its startup and readiness probes at /healthz.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as u; u.urlopen('http://127.0.0.1:' + (os.environ.get('PORT') or '8501') + '/healthz', timeout=4)"]
# The HTTP API and its page, one process; --port is taken from $PORT.
CMD ["python", "-m", "regcite.cli", "serve", "--host", "0.0.0.0"]

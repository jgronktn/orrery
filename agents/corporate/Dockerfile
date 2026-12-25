# Executive-assistant (corporate) agent container. Python 3.12 slim + PydanticAI.
# Build context is ./agents (the monorepo agents/ dir) so the shared
# library can be installed alongside the agent.
#
# Packages first, code last. A code change then redoes only the copies at the end;
# the big downloads rerun only when a pyproject.toml changes. Both packages are
# installed EDITABLE from an empty stand-in, which the real code replaces.
#
# Keep everything above "This agent" the same in all three agent Dockerfiles, so
# they share those layers instead of each building its own.

FROM python:3.12-slim

WORKDIR /app

# git: the agent versions document writes by committing to the file store.
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# Shared library's packages (the [agent] extra pulls the heavy ones: pydantic-ai,
# qdrant, fastembed, google-api, python-docx).
COPY lib/pyproject.toml ./lib/
RUN mkdir -p lib/src/orrery_lib && touch lib/src/orrery_lib/__init__.py \
    && pip install --no-cache-dir -e "./lib[agent]"

# Prefetch the embedding model into a world-readable, world-writable path
# (not /root/.cache) so the container works when run as a non-root UID.
ENV ORRERY_FASTEMBED_CACHE=/opt/fastembed
RUN mkdir -p /opt/fastembed && chmod 777 /opt/fastembed \
    && python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/opt/fastembed')"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp

# This agent's packages.
COPY corporate/pyproject.toml ./corporate/
RUN mkdir -p corporate/src/orrery_corporate && touch corporate/src/orrery_corporate/__init__.py \
    && pip install --no-cache-dir -e ./corporate

# The code.
COPY lib/src ./lib/src
COPY corporate/src ./corporate/src

ENTRYPOINT ["python", "-m", "orrery_corporate"]

# Orrery web backend. Build context is the repo root so the shared
# orrery-lib (schema) can be installed alongside the backend.
#
# Packages first, code last. A code change then redoes only the copies at the end;
# the big downloads rerun only when a pyproject.toml changes. Both packages are
# installed EDITABLE from an empty stand-in, which the real code replaces.

FROM python:3.12-slim

WORKDIR /app

# git: the backend commits project-folder/research-log writes to the file store.
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# The shared library's packages (core/light, no agent deps), then the backend's.
# Two steps on purpose: installed together, pip picks other versions.
COPY agents/lib/pyproject.toml ./lib/
RUN mkdir -p lib/src/orrery_lib && touch lib/src/orrery_lib/__init__.py \
    && pip install --no-cache-dir -e ./lib
COPY web/backend/pyproject.toml ./backend/
RUN mkdir -p backend/src/orrery_backend && touch backend/src/orrery_backend/__init__.py \
    && pip install --no-cache-dir -e ./backend

# Prefetch the embedding model into a world-readable, world-writable path
# (not /root/.cache) so the container works when run as a non-root UID.
ENV ORRERY_FASTEMBED_CACHE=/opt/fastembed
RUN mkdir -p /opt/fastembed && chmod 777 /opt/fastembed \
    && python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/opt/fastembed')"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# The code.
COPY agents/lib/src ./lib/src
COPY web/backend/alembic.ini ./backend/
COPY web/backend/alembic ./backend/alembic
COPY web/backend/src ./backend/src

WORKDIR /app/backend
# alembic.ini's prepend_sys_path=src makes the package importable to env.py.
CMD ["sh", "-c", "alembic upgrade head && uvicorn orrery_backend.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir /app/backend/src"]

# Image for the bushchorus review web app. ffmpeg cuts the clips from the source audio.
# sqlite3 is the CLI a backup job runs through `docker exec`.
#
# Build from the bushchorus/ directory:
#   docker build -f webapp/Dockerfile -t bushchorus .
#
# The base image is pinned by its index digest, which amd64 and arm64 hosts both resolve.
# To refresh it, put the top-level Digest printed by
#   docker buildx imagetools inspect python:3.11-slim-trixie
# after @sha256: on the FROM line.
FROM python:3.11-slim-trixie@sha256:9534e5a8e315485d4061ed659af0fd78a284c015f9b73661b41d6bab25604534

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg sqlite3 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app/bushchorus

# Deps first for layer caching.
COPY webapp/requirements.txt webapp/requirements.txt
RUN pip install --no-cache-dir -r webapp/requirements.txt

# The web app and the pipeline modules it imports from outside webapp/.
# A new import from outside webapp/ needs a COPY line here.
COPY config.py deployments.example.toml ./
COPY references.py references.py
COPY scripts/metrics.py scripts/am_meta.py scripts/
# The curated species tables the app reads from models/perch/; .dockerignore names which
# files of the folder reach the build context.
COPY models/perch/ models/perch/
COPY webapp/ webapp/
# This installation's own files the app reads (BUSHCHORUS_LOCAL_DIR): the registry, the
# site-built species tables and the known-traps page, as .dockerignore lists them. The
# folder always holds README.md, so the COPY succeeds in a checkout with none of them; the
# app then starts on the example registry and classes every Perch species as "other".
COPY local/ local/

# `import config` creates these directories, and the app user (PUID) cannot create them
# in root-owned /app/bushchorus. entrypoint.sh chowns them at run time.
RUN mkdir -p local/results local/clips local/reports local/models/perch models

# Container values for the BUSHCHORUS_* settings in webapp/settings.py, whose defaults
# suit a local development server. The app runs as PUID:PGID.
ENV BUSHCHORUS_LOCAL_DIR=/app/bushchorus/local \
    BUSHCHORUS_REVIEW_DIR=/data \
    BUSHCHORUS_NAS_AUDIO=/audio \
    BUSHCHORUS_FFMPEG=ffmpeg \
    BUSHCHORUS_HOST=0.0.0.0 \
    BUSHCHORUS_PORT=8000 \
    PYTHONUNBUFFERED=1 \
    PUID=1000 \
    PGID=1000

# /data holds reviews.sqlite and the clip cache (BUSHCHORUS_REVIEW_DIR). The compose file
# bind-mounts the recordings at /audio (read-only) and the pipeline's results/, reports/
# and clips/ under local/.
VOLUME ["/data"]
EXPOSE 8000

# /healthz opens the reviews store, so an unmounted /data reports unhealthy.
# Shell form expands $BUSHCHORUS_PORT. The slim base image has no curl, so it uses urllib.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+os.environ['BUSHCHORUS_PORT']+'/healthz', timeout=4).status == 200 else 1)"

# entrypoint.sh starts as root, chowns the writable directories and execs uvicorn as PUID:PGID.
# The image has no USER line, so `docker exec … sqlite3` for the backup runs as root.
# make_bundle.py stores the script without its exec bit, so it runs as an argument to sh.
ENTRYPOINT ["sh", "/app/bushchorus/webapp/entrypoint.sh"]

#!/bin/sh
# Container entrypoint: starts as root, sets ownership, then runs uvicorn as PUID:PGID
# (the linuxserver.io convention: the ids of the user that owns the bind mounts).
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

# Account `app` at PUID:PGID, for setpriv --init-groups. -o allows an id that a
# base-image account already has.
if ! getent group app >/dev/null 2>&1; then
  groupadd -o -g "$PGID" app 2>/dev/null || true
fi
if ! getent passwd app >/dev/null 2>&1; then
  useradd -o -u "$PUID" -g app -M -s /usr/sbin/nologin app 2>/dev/null || true
fi

# Give /data (reviews.sqlite and the clip cache) to PUID:PGID when its owner differs.
# The recursive chown is for /data only. The other mounts belong to the host.
if [ -d /data ] && [ "$(stat -c %u /data)" != "$PUID" ]; then
  echo "entrypoint: /data is owned by uid $(stat -c %u /data), handing it to $PUID:$PGID (one-off; may take a moment)"
  chown -R "$PUID:$PGID" /data
fi

# `import config` creates these directories, so PUID:PGID must own them. The chown
# leaves their contents alone, and a read-only bind mount's refusal is ignored.
for d in local/results local/clips local/reports local/models local/models/perch models; do
  [ -d "/app/bushchorus/$d" ] && chown "$PUID:$PGID" "/app/bushchorus/$d" 2>/dev/null || true
done

# Check each mount is readable as PUID:PGID before dropping privileges. An unreadable
# mount starts the app as root with a warning, since uvicorn would exit at startup as PUID.
as_app() { setpriv --reuid="$PUID" --regid="$PGID" --init-groups "$@"; }
unreadable=""
for d in /app/bushchorus/local/results /app/bushchorus/local/clips \
         /app/bushchorus/local/reports /audio; do
  if [ -d "$d" ] && ! as_app sh -c "ls '$d' >/dev/null 2>&1"; then
    unreadable="$unreadable $d"
  fi
done
if [ -n "$unreadable" ]; then
  echo "entrypoint: WARNING — uid $PUID cannot read:$unreadable" >&2
  echo "entrypoint: WARNING — starting as ROOT instead. Set PUID/PGID in the stack to the" \
       "user that owns those folders (ls -ln inside the container shows the ids)." >&2
  # Root's writes to /data are root-owned. Handing /data to root makes the owner check
  # above re-chown all of it on the next start as PUID.
  [ -d /data ] && chown -R 0:0 /data
  exec uvicorn webapp.app:app --host "$BUSHCHORUS_HOST" --port "$BUSHCHORUS_PORT"
fi

# Run uvicorn as PUID:PGID. `exec as_app` would fail (exec needs a program), so the
# setpriv call is written out.
exec setpriv --reuid="$PUID" --regid="$PGID" --init-groups \
  uvicorn webapp.app:app --host "$BUSHCHORUS_HOST" --port "$BUSHCHORUS_PORT"

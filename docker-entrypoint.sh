#!/bin/sh
# Starts Steward as a regular (non-root) user.
#
# Started as root (plain `docker run`, Unraid, docker compose without `user:`): hands the data
# folder to PUID:PGID (default 568:568), including files an older root-only image created,
# then drops root and runs Steward as that user. PUID=0 keeps the old run-as-root behaviour.
#
# Started as a non-root user (TrueNAS Apps, `user: 568:568`, `docker run --user`): runs as is.
# The data folder must already belong to that user.
set -e

DATA="${STEWARD_DATA_DIR:-/app/data}"

if [ "$(id -u)" = "0" ]; then
    PUID="${PUID:-568}"
    PGID="${PGID:-568}"
    if [ "$PUID" = "0" ]; then
        echo "steward: PUID=0, running as root"
        exec "$@"
    fi
    mkdir -p "$DATA"
    # Only touches files that aren't already owned correctly, so restarts stay fast
    find "$DATA" \( ! -user "$PUID" -o ! -group "$PGID" \) -exec chown -h "$PUID:$PGID" {} + 2>/dev/null || true
    if ! setpriv --reuid="$PUID" --regid="$PGID" --clear-groups test -w "$DATA"; then
        echo "steward: user $PUID:$PGID can't write to $DATA (read-only or network share?)." >&2
        echo "steward: fix the folder's permissions, or set PUID/PGID to its owner." >&2
        exit 1
    fi
    export HOME=/home/steward
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"
fi

if ! [ -w "$DATA" ]; then
    echo "steward: running as user $(id -u):$(id -g), which can't write to $DATA." >&2
    echo "steward: give that folder to this user (chown -R $(id -u):$(id -g)), or start the container as root" >&2
    echo "steward: with PUID/PGID set, and Steward will fix ownership itself." >&2
    exit 1
fi
exec "$@"

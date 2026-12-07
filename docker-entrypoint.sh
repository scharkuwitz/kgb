#!/bin/sh
# Run the command as the owner of the mounted data folder, so SQLite can write the index (and its -wal/-shm
# files next to it) and uploads can write work folders, whoever unpacked the data on the host:
#   - data owned by a normal user (uid 1001, ...): the command runs as that uid:gid
#   - data owned by root (unpacked with sudo, or rootless Docker, where the host user is root in here): as root
#   - KGB_UID / KGB_GID (in .env) override the detected owner
# Then every path under the data folder must be writable, or it stops with the fix instead of a SQLite traceback.
set -eu

data="${KGB_DATA:-/app/data}"

if [ "$(id -u)" = 0 ]; then
    uid="${KGB_UID:-$(stat -c %u "$data")}"
    gid="${KGB_GID:-$(stat -c %g "$data")}"
    if [ "$uid" != 0 ]; then
        export HOME=/tmp
        exec setpriv --reuid="$uid" --regid="$gid" --clear-groups -- "$0" "$@"
    fi
fi

blocked="$(find "$data" ! -writable -print 2>/dev/null | head -n 3)"
if [ -n "$blocked" ]; then
    echo "kgb: the data folder is not writable by uid $(id -u) gid $(id -g) (owner of $data: $(stat -c %u:%g "$data"))." >&2
    echo "kgb: first paths it cannot write:" >&2
    echo "$blocked" | sed 's/^/kgb:   /' >&2
    echo "kgb: fix on the host: sudo chown -R \"\$(id -u):\$(id -g)\" data   (or set KGB_UID/KGB_GID in .env to the owner)" >&2
    exit 1
fi

echo "kgb: running as uid $(id -u) gid $(id -g); data folder $data" >&2
exec "$@"

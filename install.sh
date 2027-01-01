#!/bin/sh
# Install or upgrade JohnnyGrep inside a FreeBSD host/jail.
set -eu
umask 022

[ "$(id -u)" -eq 0 ] && [ "$(uname -s)" = FreeBSD ] || {
    echo "Run this script as root on FreeBSD." >&2
    exit 1
}
case "${1:-}" in
    "") updating=no ;;
    --update) updating=yes ;;
    *) echo "Usage: $0 [--update]" >&2; exit 1 ;;
esac

repo=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
app=/usr/local/libexec/johnnygrep
config=/usr/local/etc/johnnygrep
data=/var/db/johnnygrep
backups=/var/backups/johnnygrep
rcdir=/usr/local/etc/rc.d

if [ "$updating" = no ] && [ -L "$app/current" ]; then
    echo "Already installed; use ./update.sh." >&2
    exit 1
fi
if [ "$updating" = yes ] && [ ! -L "$app/current" ]; then
    echo "JohnnyGrep is not installed; use ./install.sh." >&2
    exit 1
fi

pkg install -y python312 py312-pip py312-sqlite3
pw groupshow johnnygrep >/dev/null 2>&1 || pw groupadd johnnygrep
pw usershow johnnygrep >/dev/null 2>&1 ||
    pw useradd johnnygrep -g johnnygrep -d /nonexistent -s /usr/sbin/nologin -w no

install -d -m 755 "$app/releases" "$rcdir"
install -d -o root -g johnnygrep -m 750 "$config"
install -d -o johnnygrep -g johnnygrep -m 750 "$data"
install -d -o root -g wheel -m 700 "$backups"

if [ ! -f "$config/config.toml" ]; then
    sed 's|^database = .*|database = "/var/db/johnnygrep/production.sqlite"|' \
        "$repo/config.example.toml" > "$config/config.toml.new"
    install -o root -g johnnygrep -m 640 "$config/config.toml.new" "$config/config.toml"
    rm "$config/config.toml.new"
fi
if [ ! -f "$config/irc-password" ]; then
    install -o root -g johnnygrep -m 640 /dev/null "$config/irc-password"
fi

# Use an absolute, permanent path: venv console scripts embed it in shebangs.
release=$(mktemp -d "$app/releases/release.XXXXXX")
activated=no
bot_running=no
web_running=no
cleanup() {
    status=$?
    trap - EXIT
    if [ "$activated" = no ]; then
        rm -rf "$release"
        [ "$web_running" != yes ] || service johnnygrep_web onestart || :
        [ "$bot_running" != yes ] || service johnnygrep_bot onestart || :
    fi
    if [ "$status" -ne 0 ]; then
        echo "Deployment failed. Check service status and /var/log/messages." >&2
    fi
    exit "$status"
}
trap cleanup EXIT
chmod 755 "$release"

python3.12 -m venv --without-pip "$release/venv"
python3.12 -m pip --python "$release/venv/bin/python" install --no-cache-dir "$repo" 'gunicorn>=22,<26'
python3.12 -m pip \
    --python "$release/venv/bin/python" \
    install --no-cache-dir \
    -c "$repo/deploy/freebsd/constraints.txt" \
    "$repo" 'gunicorn>=22,<26'
install -m 644 "$repo/deploy/freebsd/run.py" "$release/run.py"
git -C "$repo" rev-parse HEAD > "$release/commit" 2>/dev/null || :

if [ "$updating" = yes ]; then
    if service johnnygrep_bot onestatus >/dev/null 2>&1; then
        service johnnygrep_bot onestop
        bot_running=yes
    fi
    if service johnnygrep_web onestatus >/dev/null 2>&1; then
        service johnnygrep_web onestop
        web_running=yes
    fi
    # SQLite's backup API includes committed WAL data.
    "$release/venv/bin/python" - "$config/config.toml" "$backups" <<'PY'
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from bugbusting.cli import load_config

source = Path(load_config(sys.argv[1], required=True)["database"]).resolve()
if source.exists():
    fd, destination = tempfile.mkstemp(prefix="production-", suffix=".sqlite", dir=sys.argv[2])
    os.close(fd)
    try:
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src:
            with sqlite3.connect(destination) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("SQLite backup integrity check failed")
    except BaseException:
        os.unlink(destination)
        raise
    print("Database backup:", destination)
PY
fi

install -m 555 "$repo/deploy/freebsd/johnnygrep_bot" "$rcdir/johnnygrep_bot"
install -m 555 "$repo/deploy/freebsd/johnnygrep_web" "$rcdir/johnnygrep_web"
ln -sfn "$release" "$app/current"
activated=yes

# Only restart processes which were running before the upgrade.
[ "$web_running" != yes ] || service johnnygrep_web onestart
[ "$bot_running" != yes ] || service johnnygrep_bot onestart

echo "Installed release: $release"
echo "Configuration: $config/config.toml"
echo "IRC password file: $config/irc-password"
echo "Enable and start johnnygrep_bot and johnnygrep_web after configuring them."

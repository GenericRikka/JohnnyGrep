#!/bin/sh
set -eu

# Parse the complete function before git can replace this script.
update() {
    [ "$(id -u)" -eq 0 ] || { echo "Run as root." >&2; exit 1; }
    cd -- "$(dirname -- "$0")"
    [ -z "$(git status --porcelain --untracked-files=no)" ] || {
        echo "Commit or stash local changes before updating." >&2
        exit 1
    }
    git pull --ff-only
    exec /bin/sh ./install.sh --update
}
update

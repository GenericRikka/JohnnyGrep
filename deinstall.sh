#!/bin/sh
set -eu

[ "$(id -u)" -eq 0 ] && [ "$(uname -s)" = FreeBSD ] || {
    echo "Run as root on FreeBSD." >&2
    exit 1
}
for name in johnnygrep_bot johnnygrep_web; do
    if [ -f "/usr/local/etc/rc.d/$name" ]; then
        if service "$name" onestatus >/dev/null 2>&1; then
            service "$name" onestop
        fi
        sysrc -x "${name}_enable" >/dev/null 2>&1 || :
        rm "/usr/local/etc/rc.d/$name"
    fi
done
rm -rf /usr/local/libexec/johnnygrep
echo "Removed services and installed releases."
echo "Preserved configuration, account, database, backups, packages and checkout."

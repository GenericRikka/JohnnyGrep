"""Foreground entry point invoked by FreeBSD daemon(8)."""

import os
import sys
from pathlib import Path

from bugbusting.cli import load_config, validate_irc

CONFIG = Path("/usr/local/etc/johnnygrep/config.toml")
PASSWORD = CONFIG.with_name("irc-password")


def main():
    config = load_config(CONFIG, required=True)
    if sys.argv[1:] == ["bot"]:
        validate_irc(config)
        password = PASSWORD.read_text(encoding="utf-8").rstrip("\r\n")
        if not password or "\n" in password or "\r" in password:
            raise SystemExit("Set the IRC password in " + str(PASSWORD))
        os.environ[config["irc"]["password_env"]] = password
        args = ["-m", "bugbusting.cli", "--config", str(CONFIG), "bot"]
    elif sys.argv[1:] == ["web"]:
        os.environ["BUGBUSTING_CONFIG"] = str(CONFIG)
        host = config["web"]["host"]
        if ":" in host:
            host = f"[{host}]"
        bind = f'{host}:{config["web"]["port"]}'
        args = [
            "-m", "gunicorn", "--bind", bind, "--workers", "1",
            "--threads", "2", "bugbusting.web:wsgi_app()",
        ]
    else:
        raise SystemExit("Expected bot or web")
    os.execv(sys.executable, [sys.executable, *args])


if __name__ == "__main__":
    main()

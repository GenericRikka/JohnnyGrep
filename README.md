# BugBusting

An IRC-first coordination tool for recurring FreeBSD triage sessions. The
session database is not a replacement for Bugzilla: there are no Bugzilla
writes, and **processed does not mean resolved**.

## Local setup

Python 3.11 or newer is required. On FreeBSD, install Python and pip using
your preferred package manager, then run as an unprivileged service user:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest -q
cp config.example.toml config.toml
chmod 600 config.toml
bugbusting import worklists/example.json
bugbusting web
```

Open http://127.0.0.1:8080/ to view the **fictional** example. Don't import
that file into a real session database; use a separate test database. You can
specify `--database /path/to/test.sqlite` before the subcommand. No live IRC
connection is needed for the automated tests.

## Start the IRC bot

Register a dedicated Libera.Chat account and arrange channel access with its
operators. Adjust `config.toml` (especially the bot account and coordinator
account names). Set the secret in the environment from a protected service
configuration; never put it in a repository or command-line argument.

```sh
# Set BUGBUSTING_IRC_PASSWORD securely in the service environment first.
bugbusting bot
```

The service connects over certificate-verified TLS, authenticates with SASL
and requests IRCv3 account-tag. It refuses to participate if authentication
or the capability is unavailable. Use a disposable channel and test profile
for the first live protocol test. No production connection was performed
during development.

## Commands

| Command | Purpose |
| --- | --- |
| `!help` | List commands |
| `!worklist` | Show webpage URL |
| `!pr ID` | Show PR, objective and Bugzilla link |
| `!next` | Suggest an available PR (easy first) |
| `!claim ID` | Claim an active-session PR |
| `!release ID` | Release your claim |
| `!mine` | Show your claims |
| `!block ID reason` | Record a blocker while retaining the claim |
| `!done ID summary` | Record results and mark PR processed |
| `!stats` | Show session counts |
| `!open SESSION_ID` | Coordinator: open imported session |
| `!close` | Coordinator: close active session and expire claims |
| `!force-release ID` | Coordinator: release another user's claim |

Read-only queries are sent as private replies. Successful state changes are
announced briefly in the configured channel. Claim ownership is keyed by
authenticated IRC account, not by nickname. The dashboard displays the nick
used when claiming (falling back to the account for older claims); a nick may
change later. One session is active at a time.
Session items are manually curated and imported using the JSON structure in
`worklists/example.json`. Scheduled starts open automatically when the bot is connected and joined.
Times must include a UTC offset; storage is normalized to UTC. For an existing
planned session, set or change the schedule with:

```sh
bugbusting schedule 1 --start 2027-01-16T19:00:00+01:00 --end 2027-01-16T22:00:00+01:00
```

Omit `--end` if no end time is specified. The end time prevents a missed
session from automatically opening after its window; it does not automatically
close the session. A coordinator still closes it with `!close` and may open a
planned session manually with `!open`. If another session is active, automatic
opening waits until the active session closes (unless the planned window has
already ended). If the bot is offline at the scheduled time, it opens a still
eligible session on reconnect. Unscheduled sessions require manual opening. Blockers/outcomes and account names are
public; avoid entering private information. The audit export preserves all
state transitions, including released and expired claims.

## Deployment

Run the bot and web process separately under your service manager, with the
same database and config paths. Both processes should be unprivileged.
Use a filesystem local to the host (SQLite WAL is not intended for shared
network filesystems); make regular SQLite online backups.

The built-in Flask web server is for local development. For public access,
install a production WSGI server such as Gunicorn and run:

```sh
pip install gunicorn
export BUGBUSTING_CONFIG=/absolute/path/config.toml
gunicorn --bind 127.0.0.1:8080 'bugbusting.web:wsgi_app()'
```

Reverse proxy through Apache or nginx with HTTPS. Do not expose the database,
config, or secret directory. Public HTTP is read-only. The page checks for updates every five seconds, including while planned,
and shows a one-second countdown before a scheduled start. The page reloads
only when the public snapshot changes. The API remains read-only. Set the public URL appropriately in config.

## Reporting

```sh
bugbusting list
bugbusting export 1 > session-1.json
```

The export includes participant/account counts, unique PRs claimed, current
statuses and the complete session event log. A claim is counted as a PR
investigated for coordination statistics, not proof of completed technical
work. Actual outcomes should be reflected in Bugzilla by participants through
their usual workflow. Review findings before publication.

BSD-2-Clause; confirm attribution before releasing publicly.

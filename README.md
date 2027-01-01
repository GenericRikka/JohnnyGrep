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
operators. Adjust `config.toml` (especially the bot account and authenticated
operator account names). For example:

```toml
[irc]
operators = ["GenericRikka", "OtherRegisteredAccount"]
```

The legacy `coordinators` list remains supported; both lists are combined.
Remove an account from both lists to revoke access, and restart the bot after
changing configuration. JohnnyGrep operators are application roles, not IRC
channel operators or Libera.Chat network operators. Set the secret in the environment from a protected service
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
| `!help operator` | Operator commands |
| `!help worklist` | Operator worklist editing help |
| `!worklist` | Show webpage URL |
| `!pr ID` | Show PR, objective and Bugzilla link |
| `!who ID` | Show current claim owner and status |
| `!next` | Suggest an available PR (easy first) |
| `!claim ID` | Claim an active-session PR |
| `!release ID` | Release your claim |
| `!mine` | Show your claims |
| `!block ID reason` | Record a blocker while retaining the claim |
| `!unblock ID` | Owner/operator: return blocked PR to claimed |
| `!done ID summary` | Record results and mark PR processed |
| `!stats` | Show session counts |
| `!open SESSION_ID` | Coordinator: open imported session |
| `!close` | Coordinator: close active session and expire claims |
| `!force-release ID` | Operator: release another participant's claim |
| `!reopen ID reason` | Operator: return processed PR to available |
| `!assign ID ACCOUNT [NICK]` | Operator: claim for an IRC account |
| `!reassign ID ACCOUNT [NICK]` | Operator: transfer a claim to an IRC account |
| `!assign-name ID NAME` | Operator: claim for an offline participant |
| `!reassign-name ID NAME` | Operator: transfer a claim to an offline participant |
| `!force-block ID reason` | Operator: record a blocker on behalf of the claim owner |
| `!force-done ID summary` | Operator: record outcome on behalf of the claim owner |
| `!add ID summary \| objective` | Operator: add a worklist entry |
| `!edit ID FIELD value` | Operator: edit worklist metadata |
| `!remove ID reason` | Operator: remove an available entry |

Read-only queries are sent as private replies. Successful state changes are
announced briefly in the configured channel. Claim ownership is keyed by
authenticated IRC account, not by nickname. The dashboard displays the nick
used when claiming (falling back to the account for older claims); a nick may
change later. One session is active at a time.

### Operator assignments and recovery

For IRC assignments, specify the registered account, optionally followed by
its current nickname. For people not on IRC use `!assign-name 123 Example Person`;
multiword names are supported. Offline names are public display labels, not
login identities: only an operator can mutate an offline claim. Use a public
handle with the participant's agreement and distinct labels for different
people sharing a name. The same offline label (case-insensitive) counts as
one participant; an IRC account with identical spelling remains a separate
identity. Offline participants can later be transferred to an IRC account via
`!reassign`. Operators can record outcomes on their behalf with `!force-done`.
Recovery actions retain the prior findings in the local audit log. Reopening
returns the PR to available without modifying Bugzilla. Reassigning a blocked
PR makes it claimed under the new owner; the blocker remains in event history.

### Worklist curation

Operators can curate a planned or active session without shell/database access:

```text
!add 123 Example summary | Reproduce on a supported FreeBSD release
!edit 123 component bin
!edit 123 difficulty easy
!edit 123 patch_status Attachment checked
!edit 123 prerequisites FreeBSD VM
!edit 123 objective Revised investigation objective
!remove 123 Fixed upstream
```

New entries require a summary and objective; component, difficulty, patch
status and prerequisites have defaults until explicitly edited. Metadata
fields are allowlisted. `description` is an alias for `objective` and `title`
for `summary`. Without a session prefix, these commands edit the active
session or the sole planned session. When multiple planned sessions exist
(or to edit a specific planned session), use `SESSION:PR`, such as
`!edit 2:123 objective Verify against main`.

Removal requires an available PR and a reason; release or reopen it first if
needed. The complete removed entry and all field changes are retained in the
local audit log. Closed sessions cannot be edited. These commands do not
write to Bugzilla.

### Scheduling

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

### Native FreeBSD service installation

Run as root inside a FreeBSD host or jail. The checkout and installed code
should be root-owned. The scripts use Python 3.12 from pkg and install the
application and Gunicorn in an isolated virtual environment.

```sh
pkg install git-lite
mkdir -p /usr/local/src
git clone https://github.com/GenericRikka/JohnnyGrep.git /usr/local/src/JohnnyGrep
cd /usr/local/src/JohnnyGrep
sh install.sh
```

Edit `/usr/local/etc/johnnygrep/config.toml` and place the IRC account's
password alone in `/usr/local/etc/johnnygrep/irc-password` (mode 0640,
root:johnnygrep). The default database is
`/var/db/johnnygrep/production.sqlite`. Restore an existing SQLite backup
while both services are stopped, and give the file ownership
`johnnygrep:johnnygrep` and mode 0600. The services share this database.
Do not import the fictional example into production.

Set the web host to the private jail IP (or 127.0.0.1 for a proxy running
in the same jail), and set the public URL to the HTTPS reverse proxy URL.
The web service uses one Gunicorn worker with two threads. The bot and
web service run as the unprivileged johnnygrep user, supervised by
FreeBSD daemon(8). They log to syslog.

```sh
sysrc johnnygrep_web_enable=YES johnnygrep_bot_enable=YES
service johnnygrep_web start
service johnnygrep_bot start
service johnnygrep_web status
service johnnygrep_bot status
```

On minimal pkgbase jails without sysrc, use the jail host's
`sysrc -f /path/to/jail/etc/rc.conf` instead, or set both variables in
the jail's `/etc/rc.conf`. Start the services after configuring the
account, password and database. Stop any previous instance of the same
IRC bot before starting the new one.

Run administrative commands as the service account to preserve database
ownership, for example on the host inside the jail:

```sh
su -m johnnygrep -c '/usr/local/libexec/johnnygrep/current/venv/bin/bugbusting --config /usr/local/etc/johnnygrep/config.toml list'
```

On FreeBSD, root can use `su -m` with the calling shell even though the
service account has a nologin shell.

To update:

```sh
cd /usr/local/src/JohnnyGrep
sh update.sh
```

The update fast-forwards the current Git branch, builds and checks a
fresh environment, stops running services, takes an SQLite backup under
`/var/backups/johnnygrep`, and restarts the services that were running.
Configuration, passwords and database files live outside Git. The
previous installed release is retained under
`/usr/local/libexec/johnnygrep/releases/`; older releases can be removed
manually after verification. If a new release fails after activation,
stop both services and inspect syslog before restarting or rolling back.
A rollback across a database schema change may require the saved database
backup. Avoid restoring an old database over newly recorded session work.

To remove the services and installed Python environments:

```sh
cd /usr/local/src/JohnnyGrep
sh deinstall.sh
```

This preserves the checkout, configuration, secret, database, backups,
service account and system packages. On minimal jails without sysrc,
remove the two enable variables from the jail's rc.conf manually.

## Reporting

```sh
bugbusting list
bugbusting export 1 > session-1.json
```

The export includes unique participants (IRC accounts and offline labels),
unique PRs ever claimed or assigned, current statuses and the complete session
event log. Operators assigning work are not counted as participants unless
they also receive a claim. Historical investigation counts may include entries
later removed from the current worklist; completed_outcomes counts currently
processed PRs, avoiding double counting reopened work. A claim is counted as
an investigation for coordination statistics, not proof of technical work. Actual outcomes should be reflected in Bugzilla by participants through
their usual workflow. Review findings before publication.

BSD-2-Clause; confirm attribution before releasing publicly.

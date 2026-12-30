# BugBusting MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a deployable IRC-first session coordinator and read-only live worklist for FreeBSD BugBusting.

**Architecture:** A SQLite-backed service owns transitions and history; the IRC adapter and Flask worklist consume it. A CLI imports curated JSON and exports session results independently of IRC.

**Tech Stack:** Python 3.11+, SQLite, Flask, maintained IRC library, pytest.

**Spec:** docs/superpowers/specs/2026-12-26-bugbusting-design.md

## Global Constraints
- One active session at a time; JSON import of curated PR metadata. No Bugzilla writes.
- Authenticate commands using server-provided IRCv3 account-tag, never sender's nickname.
- Public read-only worklist; no web account system.
- States: available, claimed, blocked, processed.
- Python 3.11+; SQLite; Flask read-only web view; BSD-2-Clause license.

## Review Focus
- Concurrent claims must have exactly one winner (Task 1).
- Closing and reopening another session must not alter historical data (Task 1).
- Nickname spoofing and missing account-tag must never authorize mutations (Task 2).
- User-controlled titles/outcomes must be escaped in HTML and sanitized in IRC (Tasks 2–3).
- Restart and failed imports must not lose state or partially import a session (Tasks 1 and 3).

---

### Task 1: Persistent session domain and import/export
**Files:** pyproject.toml, bugbusting/__init__.py, bugbusting/database.py, bugbusting/sessions.py, bugbusting/worklist.py, bugbusting/reporting.py, tests/test_sessions.py.
**Interfaces:** `Store(path)`; `import_session(session: dict) -> int`; `open(session_id: int, actor: str)`; `close(actor: str)`; `claim(pr_id: int, account: str)`; `release(pr_id: int, account: str, force: bool=False)`; `block(pr_id: int, account: str, reason: str)`; `done(pr_id: int, account: str, summary: str)`; `snapshot(session_id: int | None=None) -> dict`; `history() -> list[dict]`. All rejected mutations raise a typed domain error; each mutation and event is atomic. The caller authorizes coordinator operations.
- [ ] Write tests: `test_concurrent_claim` (exactly one success), `test_owner_only` (second user's release/done/block fail), `test_block_and_finish` (owner retained and final outcome recorded), `test_close_freezes_history` (outstanding owners cleared, processed retained, later sessions independent), `test_import_atomic` (duplicate PR rejects entire import), `test_restart` (reopened Store yields identical snapshot).
- [ ] Run `pytest -q tests/test_sessions.py`; verify failure due to missing implementation.
- [ ] Implement schema, transactions, validated imports, lifecycle and audit events. Store account names in normalized case, not nicknames. JSON schema: session title, scope, optional scheduled UTC start/end, items each with integer PR ID, summary, component, objective, patch status, prerequisites and difficulty.
- [ ] Run the same tests; all pass. Commit domain implementation.

### Task 2: IRC commands and connection adapter
**Files:** bugbusting/commands.py, bugbusting/bot.py, tests/test_commands.py, tests/test_irc.py, config.example.toml.
**Interfaces:** `CommandHandler(store, coordinators, worklist_url).handle(text: str, account: str | None) -> str`; adapter passes only trusted server account-tag values and routes safe replies; configuration sets IRC host/port, channel, nick, coordinator accounts, URL and secret environment variable.
- [ ] Write tests: `test_unauthenticated_read_only` (help works, mutations fail), `test_nick_spoofing` (same nickname different account denied), `test_coordinator_permissions` (unauthorized open/close/force-release fail), `test_command_validation` (invalid ID, missing outcome, unknown command safely rejected), `test_account_tag_missing` (missing or wildcard account not authenticated), `test_irc_reply_safety` (CR/LF cannot inject commands; UTF-8 output within line limit), `test_capability_required` (missing account-tag disables mutations).
- [ ] Run `pytest -q tests/test_commands.py tests/test_irc.py`; confirm red.
- [ ] Implement exact command list in spec; use TLS certificate verification, SASL, account-tag negotiation, reconnect/backoff and private replies for read-only queries. Verify chosen IRC library's current capability support; do not silently substitute nick authentication. Keep public claim updates short.
- [ ] Run tests against a simulated server/adapter; all pass. Commit IRC implementation.

### Task 3: Read-only web app, operational CLI, deployment
**Files:** bugbusting/web.py, bugbusting/cli.py, bugbusting/templates/worklist.html, bugbusting/static/style.css, worklists/example.json, tests/test_web.py, tests/test_cli.py, README.md, LICENSE.
**Interfaces:** `create_app(store) -> Flask`; `GET /` current/latest session, `GET /sessions/<id>` archive, `GET /api/worklist` snapshot; no mutation endpoints. CLI `bugbusting import FILE`, `bugbusting export SESSION_ID`, `bugbusting bot`, `bugbusting web`.
- [ ] Write tests: `test_worklist` (items/status/owner/objective visible), `test_html_escaping` (script markup rendered harmlessly), `test_post_rejected` (no HTTP mutation), `test_archived_session` (closed session accessible), `test_cli_import_export` (round-trip curated sample and persisted result).
- [ ] Run `pytest -q tests/test_web.py tests/test_cli.py`; confirm red.
- [ ] Implement read-only pages/API with status filters, auto-refresh, Bugzilla links, claim command hints and counts; CLI and local deployment documentation. Clearly label sample data as fictional; production session list starts empty.
- [ ] Run full suite `pytest -q`; compile all modules and smoke-test local import, claim, close, web and export. Commit UI/CLI/docs.

## Subsequent work
Verify real open src PRs with patches against Bugzilla and patchQA metadata; curate
20–30 tasks with prerequisites and explicit investigation objectives. Confirm date,
channel arrangements and mailing-list announcement with Bugmeister before publishing.

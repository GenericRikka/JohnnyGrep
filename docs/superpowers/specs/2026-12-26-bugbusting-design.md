# BugBusting pilot design

## Intent
Enable FreeBSD volunteers to coordinate short, regular triage sessions. The
first pilot focuses on src PRs with patches, preparing actionable evidence
for committers rather than maximizing closures.

## Approaches
- Existing IRC bot framework: quick bootstrap, but couples domain logic to a framework.
- Standalone Python service using an IRC library: selected for testable domain
  logic, independent operation, and a lightweight deployment.
- ZNC module: rejected because the service should not depend on a personal bouncer.

## MVP
- Python 3.11+; SQLite; Flask read-only web view; BSD-2-Clause license.
- Libera.Chat TLS and SASL; authenticate commands using server-provided IRCv3
  account-tag, never the sender's nickname. Fail closed if capability missing.
- Public read-only worklist with session scope, status, claimants, objectives,
  summaries, difficulty, prerequisites and links. No web account system.
- One active session at a time; JSON import of curated PR metadata. No Bugzilla writes.
- Claims are transactional and persist through restart. Authenticated owners
  can release, block, or finish their claims; coordinators can override.
- States: available, claimed, blocked, processed. Blocking retains ownership;
  releasing clears ownership; processed retains attribution and outcome.
  Closing a session expires outstanding claims and freezes historical results.
- Commands: !help, !worklist, !pr ID, !next, !claim ID, !release ID, !mine,
  !block ID reason, !done ID summary, !stats; coordinator !open ID, !close,
  !force-release ID. The bot accepts private and configured-channel commands,
  with read-only queries replied to privately where appropriate.
- Event log records transitions; JSON export preserves session history and
  separate counts for participants, PRs investigated and outcomes.
- Configuration outside tracked credentials; deployment instructions for
  FreeBSD and generic POSIX systems, local demo and deterministic tests.

## Non-goals
Automatic Bugzilla comments or modifications, user registration, AI-based triage,
production hosting or sending announcements before coordination with Bugmeister.
Actual curated PR selection follows the bot implementation and must verify current
Bugzilla state before publication.

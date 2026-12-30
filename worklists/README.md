# Session 001: src / bin patch triage (draft)

The draft contains 20 actual FreeBSD Bugzilla Base System/bin PRs. The public
REST API was read on 2026-12-26: all 20 were Open at retrieval and had at least
one non-obsolete attachment explicitly marked as a patch. Attachment metadata
and last-change timestamps are stored in session-001-evidence.json, and the
worklist includes actionable objectives based on report descriptions and
relevant comments.

Patch applicability and correctness have not been tested; that is the work
for the session. A non-obsolete attachment is not necessarily ready to commit.
Before publication, refresh status and attachment metadata and remove any
closed, superseded or actively pursued PRs. No date has been set.

To import into a fresh session database:

```sh
bugbusting import worklists/session-001.json
```

The example.json file is fictitious; do not import it into a real live database.

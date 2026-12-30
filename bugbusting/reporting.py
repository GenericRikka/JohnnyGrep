"""Derive counts from the immutable session audit trail."""
def counts(items, events):
    result = {status: sum(i["status"] == status for i in items)
              for status in ("available", "claimed", "blocked", "processed")}
    claims = [e for e in events if e["action"] in ("claim", "assign", "reassign")]
    # Historical claim events do not have a subject; their actor was the owner.
    participants = {(e.get("subject_kind") or "irc", e.get("subject") or e["actor"])
                    for e in claims}
    result.update(total=len(items), participants=len(participants),
                  investigated=len({e["pr_id"] for e in claims}),
                  completed_outcomes=result["processed"])
    return result

"""Derive counts from the immutable session audit trail."""
def counts(items, events):
    result = {status: sum(i["status"] == status for i in items)
              for status in ("available", "claimed", "blocked", "processed")}
    claims = [e for e in events if e["action"] == "claim"]
    result.update(total=len(items), participants=len({e["actor"] for e in claims}),
                  investigated=len({e["pr_id"] for e in claims}),
                  completed_outcomes=sum(e["action"]=="done" for e in events))
    return result

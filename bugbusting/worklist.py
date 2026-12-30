"""Validate curator-supplied worklists before importing them."""
from datetime import datetime

class DomainError(ValueError):
    """An invalid operation or user-supplied value."""

ITEM_FIELDS = ("summary", "component", "objective", "patch_status", "prerequisites", "difficulty")

def clean_text(value, field, limit=500):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise DomainError(f"{field} must contain 1–{limit} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise DomainError(f"{field} contains control characters")
    return value.strip()

def parse_time(value, field):
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.utcoffset() is None:
            raise ValueError
        from datetime import timezone
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError):
        raise DomainError(f"{field} must be an ISO 8601 timestamp with timezone") from None

def validate(data):
    if not isinstance(data, dict):
        raise DomainError("worklist must be a JSON object")
    out = {k: clean_text(data.get(k), k, 120) for k in ("title", "scope")}
    out["starts_at"] = parse_time(data.get("starts_at"), "starts_at")
    out["ends_at"] = parse_time(data.get("ends_at"), "ends_at")
    if out["starts_at"] and out["ends_at"] and out["starts_at"] >= out["ends_at"]:
        raise DomainError("ends_at must be after starts_at")
    rows = data.get("items")
    if not isinstance(rows, list) or not rows or len(rows) > 1000:
        raise DomainError("items must contain 1–1000 PRs")
    seen = set()
    out["items"] = []
    for row in rows:
        if not isinstance(row, dict):
            raise DomainError("each item must be an object")
        pr = row.get("pr_id")
        if type(pr) is not int or not 1 <= pr <= 2147483647 or pr in seen:
            raise DomainError("PR IDs must be unique positive integers")
        seen.add(pr)
        item = {"pr_id":pr, **{k:clean_text(row.get(k), k) for k in ITEM_FIELDS}}
        if item["difficulty"] not in ("easy","medium","hard"):
            raise DomainError("difficulty must be easy, medium or hard")
        out["items"].append(item)
    return out

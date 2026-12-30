from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

from bugbusting.cli import main
from bugbusting.commands import CommandHandler
from bugbusting.database import Store, DomainError, SCHEMA
from bugbusting.web import create_app
from test_sessions import data


START = "2027-01-16T18:00:00+00:00"
END = "2027-01-16T21:00:00+00:00"


def test_schedule_and_atomic_open(tmp_path):
    store = Store(tmp_path / "db")
    sid = store.import_session(data())
    store.schedule(sid, "2027-01-16T19:00:00+01:00", END)
    assert store.snapshot()["starts_at"] == START
    assert store.open_due("2027-01-16T17:59:59+00:00") is None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: store.open_due(START), range(2)))
    assert results.count(sid) == 1
    assert store.snapshot()["state"] == "active"
    assert store.snapshot()["events"][0]["actor"] == "scheduler"
    store.close("admin")
    assert store.open_due(START) is None
    with pytest.raises(DomainError):
        store.schedule(sid, START)


def test_schedule_respects_existing_session_and_expired_window(tmp_path):
    store = Store(tmp_path / "db")
    active = store.import_session(data())
    store.open(active, "admin")
    next_id = store.import_session(data("Next"))
    store.schedule(next_id, START, END)
    assert store.open_due(START) is None
    store.close("admin")
    assert store.open_due(END) is None
    assert store.snapshot(next_id)["state"] == "planned"


def test_schedule_cli_and_time_validation(tmp_path):
    db = tmp_path / "db"
    store = Store(db)
    sid = store.import_session(data())
    assert main(["--database", str(db), "schedule", str(sid), "--start", START,
                 "--end", END]) == 0
    assert store.snapshot(sid)["ends_at"] == END
    for start, end in (("2027-01-16T18:00:00", None), (START, START)):
        with pytest.raises(DomainError):
            store.schedule(sid, start, end)


def test_web_revisions_follow_irc_state_and_nickname(tmp_path):
    db = tmp_path / "db"
    bot_store = Store(db)
    sid = bot_store.import_session(data())
    bot_store.schedule(sid, START, END)
    client = create_app(Store(db)).test_client()
    handler = CommandHandler(bot_store, ["admin"], "https://example.test/")

    def snapshot():
        return client.get("/api/worklist").json

    planned = snapshot()
    page = client.get("/")
    assert b'data-start="' in page.data
    assert b'worklist.js' in page.data
    assert "script-src 'self'" in page.headers["Content-Security-Policy"]
    assert client.get("/static/worklist.js").status_code == 200
    assert bot_store.open_due(START) == sid
    active = snapshot()
    assert active["state"] == "active"
    assert active["revision"] != planned["revision"]
    assert b">open</span>" in client.get("/").data

    handler.handle("!claim 123", "alice", "AliceLaptop")
    claimed = snapshot()
    assert claimed["revision"] != active["revision"]
    assert claimed["items"][0]["owner_nick"] == "AliceLaptop"
    assert claimed["items"][0]["owner"] == "alice"
    assert claimed["stats"]["claimed"] == 1
    assert b"AliceLaptop" in client.get("/?status=claimed").data
    assert "owner" in handler.handle("!release 123", "bob", "AliceLaptop")
    assert "released" in handler.handle("!release 123", "alice", "DifferentNick")
    assert snapshot()["items"][0]["owner_nick"] is None
    assert "events" not in snapshot()


def test_database_migration_preserves_existing_claims(tmp_path):
    db = tmp_path / "old.sqlite"
    with sqlite3.connect(db) as conn:
        conn.executescript(SCHEMA.replace(", owner_nick TEXT", ""))
        conn.execute("INSERT INTO sessions(id,title,scope,state) VALUES(1,'Old','src','active')")
        conn.execute(
            """INSERT INTO items(session_id,pr_id,summary,component,objective,
                patch_status,prerequisites,difficulty,status,owner)
                VALUES(1,123,'PR','bin','Inspect','unchecked','None','easy','claimed','alice')"""
        )
    store = Store(db)
    item = store.snapshot()["items"][0]
    assert item["owner"] == "alice" and item["owner_nick"] is None
    store.release(123, "alice")
    store.claim(123, "alice", "Alice")
    assert Store(db).snapshot()["items"][0]["owner_nick"] == "Alice"

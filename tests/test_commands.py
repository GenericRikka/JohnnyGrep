import pytest
from bugbusting.database import Store
from bugbusting.commands import CommandHandler
from test_sessions import data

@pytest.fixture
def handler(tmp_path):
    store=Store(tmp_path/"db")
    store.open(store.import_session(data()),"admin")
    return CommandHandler(store,["admin"],"https://example.test/worklist")

def test_unauthenticated_read_only(handler):
    assert "!claim" in handler.handle("!help",None)
    assert "authenticated" in handler.handle("!claim 123",None)
    assert handler.store.snapshot()["items"][0]["status"]=="available"

def test_nick_spoofing(handler):
    assert "claimed" in handler.handle("!claim 123","alice")
    assert "owner" in handler.handle("!done 123 reviewed","bob")
    assert "processed" in handler.handle("!done 123 reviewed","ALICE")

def test_coordinator_permissions(handler):
    for text in ("!open 2","!close","!force-release 123"):
        assert "coordinator" in handler.handle(text,"alice")
    handler.handle("!claim 123","alice")
    assert "released" in handler.handle("!force-release 123","ADMIN")
    assert "closed" in handler.handle("!close","admin")

def test_command_validation(handler):
    for command in ("!claim abc","!claim 0","!claim 123 extra","!done 123","!block 123","!unknown"):
        assert handler.handle(command,"alice").startswith("Error:")
    assert "123" in handler.handle("!next",None)
    assert "Inspect patch" in handler.handle("!pr 123",None)
    assert "available=2" in handler.handle("!stats",None)
    assert handler.handle("!worklist",None)=="https://example.test/worklist"
    handler.handle("!claim 123","alice")
    assert "123" in handler.handle("!mine","alice")

def test_database_failure_is_not_success(handler,monkeypatch):
    import sqlite3
    def fail(*args): raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(handler.store,"claim",fail)
    assert handler.handle("!claim 123","alice").startswith("Error:")
    assert handler.store.snapshot()["items"][0]["status"]=="available"

import json
import sqlite3

import pytest

from bugbusting.commands import CommandHandler, operator_accounts
from bugbusting.database import Store, DomainError, SCHEMA
from bugbusting.cli import validate_irc
from bugbusting.web import create_app
from test_sessions import data
from test_irc import event
from bugbusting.bot import AccountGate, route_command


@pytest.fixture
def handler(tmp_path):
    store = Store(tmp_path / "db")
    store.open(store.import_session(data()), "admin")
    return CommandHandler(store, ["admin", "rafael"], "https://example.test/")


def test_operator_config_and_legacy_compatibility():
    assert operator_accounts({"operators":["Admin"],"coordinators":["Rafael"]}) == {"admin","rafael"}
    assert operator_accounts({"operators":["Admin"]}) == {"admin"}
    assert operator_accounts({"coordinators":["Admin"]}) == {"admin"}
    for invalid in ({}, {"operators":"Admin"}, {"operators":["*"]}, {"operators":[42]}):
        with pytest.raises(DomainError):
            operator_accounts(invalid)
    config={"irc":{"host":"irc.example.test","port":6697,"nick":"bot","account":"bot",
                   "channel":"#test","password_env":"PASSWORD","operators":["Admin"]},
            "web":{"public_url":"https://example.test/"}}
    validate_irc(config)


def test_operator_commands_require_authenticated_account(handler):
    gate=AccountGate()
    gate.update("ACK","account-tag")
    for command in ("!assign 123 alice","!assign-name 123 Offline Person",
                    "!reassign 123 alice","!reassign-name 123 Offline Person",
                    "!reopen 123 correction","!force-block 123 blocked",
                    "!force-done 123 reviewed","!force-release 123",
                    "!add 125 Summary | Objective","!edit 123 objective Revised",
                    "!remove 123 stale"):
        assert "coordinator" in handler.handle(command,"guest",nick="admin")
        assert "authenticated" in handler.handle(command,None,nick="admin")
        spoof=event([{"key":"account","value":"guest"}],text=command,nick="admin!u@host")
        target,reply=route_command(handler,gate,spoof,"#freebsd-bugbusting","bot")
        assert target=="admin" and reply.startswith("Error:")
    assert handler.store.snapshot()["stats"]["available"]==2
    assert "assigned" in handler.handle("!assign 123 alice","RAFAEL")
    assert "!assign" in handler.handle("!help operator","rafael")
    assert "!add" in handler.handle("!help worklist","rafael")


def test_unblock_reopen_preserve_history(handler):
    h=handler
    assert "claimed" in h.handle("!claim 123","alice","Alice")
    assert "blocked" in h.handle("!block 123 no VM","alice")
    assert "owner" in h.handle("!unblock 123","bob")
    assert "unblocked" in h.handle("!unblock 123","alice")
    item=h.store.snapshot()["items"][0]
    assert (item["status"],item["owner"],item["owner_nick"],item["outcome"])==("claimed","alice","Alice",None)
    assert h.handle("!unblock 123","alice").startswith("Error:")
    h.handle("!block 123 second blocker","alice")
    assert "unblocked" in h.handle("!unblock 123","rafael")
    h.handle("!done 123 prior finding","alice")
    assert "coordinator" in h.handle("!reopen 123 mistake","alice")
    assert "reopened" in h.handle("!reopen 123 wrong conclusion","rafael")
    reopened=h.store.snapshot()
    assert reopened["items"][0]["status"]=="available"
    assert reopened["stats"]["completed_outcomes"]==0
    event=reopened["events"][-1]
    assert event["actor"]=="rafael" and event["subject"]=="alice"
    assert json.loads(event["detail"])["previous"]["outcome"]=="prior finding"
    h.handle("!claim 123","bob")
    h.handle("!done 123 corrected finding","bob")
    assert h.store.snapshot()["stats"]["completed_outcomes"]==1


def test_offline_identity_cannot_impersonate_irc_owner(handler):
    h=handler
    assert "assigned" in h.handle("!assign-name 123 Alice","admin")
    i=h.store.snapshot()["items"][0]
    assert (i["owner_kind"],i["owner_nick"])==("name","Alice")
    assert "offline" in h.handle("!who 123",None)
    assert h.handle("!mine","alice")=="Your claims: none"
    for cmd in ("!release 123","!done 123 forged","!block 123 forged","!unblock 123"):
        assert "owner" in h.handle(cmd,"alice")
    assert "blocked" in h.handle("!force-block 123 waiting for VM","rafael")
    assert "unblocked" in h.handle("!unblock 123","admin")
    assert "processed" in h.handle("!force-done 123 offline result","rafael")
    snap=h.store.snapshot()
    assert snap["items"][0]["owner_nick"]=="Alice"
    assert snap["events"][-1]["subject_kind"]=="name"
    assert snap["events"][-1]["actor"]=="rafael"
    assert snap["stats"]["participants"]==1
    assert snap["stats"]["completed_outcomes"]==1


def test_irc_assignment_and_reassignment_metrics(handler):
    h=handler
    assert "assigned" in h.handle("!assign 123 Alice AliceLaptop","admin")
    assert "123" in h.handle("!mine","alice")
    assert "AliceLaptop" in h.handle("!who 123",None)
    h.handle("!block 123 old obstacle","alice")
    assert "assigned" in h.handle("!reassign-name 123 Offline Person","rafael")
    assert h.store.snapshot()["items"][0]["outcome"] is None
    assert "owner" in h.handle("!release 123","alice")
    assert h.handle("!reassign-name 123 OFFLINE PERSON","admin").startswith("Error:")
    assert "released" in h.handle("!force-release 123","admin")
    assert "assigned" in h.handle("!assign 124 bob","rafael")
    assert "assigned" in h.handle("!reassign 124 charlie","admin")
    assert "processed" in h.handle("!done 124 reviewed","charlie")
    snapshot=h.store.snapshot()
    assert snapshot["stats"]["participants"]==4
    assert snapshot["stats"]["investigated"]==2
    assert snapshot["stats"]["completed_outcomes"]==1
    assert {e["actor"] for e in snapshot["events"] if e["action"]=="assign"}=={"admin","rafael"}


def test_worklist_edit_add_remove_and_audit(tmp_path):
    store=Store(tmp_path/"db")
    sid=store.import_session(data())
    h=CommandHandler(store,["admin"],"https://example.test/")
    assert "added" in h.handle("!add 125 New title | Reproduce on stable","admin")
    assert "updated" in h.handle("!edit 125 description Verify after reboot","admin")
    assert "updated" in h.handle("!edit 125 difficulty hard","admin")
    assert h.handle("!edit 125 owner guest","admin").startswith("Error:")
    assert h.handle("!edit 125 difficulty impossible","admin").startswith("Error:")
    assert h.handle("!add 125 Duplicate | Test","admin").startswith("Error:")
    assert h.handle("!add 126 No objective","admin").startswith("Error:")
    client=create_app(Store(store.path)).test_client()
    before=client.get("/api/worklist").json
    assert before["stats"]["total"]==3
    assert b"Verify after reboot" in client.get("/").data
    assert "removed" in h.handle("!remove 125 superseded","admin")
    after=client.get("/api/worklist").json
    assert after["revision"]!=before["revision"]
    assert after["stats"]["total"]==2
    assert json.loads(store.snapshot()["events"][-1]["detail"])["previous"]["objective"]=="Verify after reboot"
    store.open(sid,"admin")
    h.handle("!claim 123","alice")
    assert "available" in h.handle("!remove 123 accidental","admin")
    h.handle("!force-release 123","admin")
    assert "removed" in h.handle("!remove 123 fixed upstream","admin")
    store.close("admin")
    archived=store.snapshot(sid)
    assert h.handle(f"!edit {sid}:124 summary Changed","admin").startswith("Error:")
    assert h.handle(f"!add {sid}:125 A | B","admin").startswith("Error:")
    assert h.handle(f"!remove {sid}:124 no","admin").startswith("Error:")
    assert store.snapshot(sid)==archived


def test_curation_explicit_session_and_ambiguous_defaults(tmp_path):
    store=Store(tmp_path/"db")
    first=store.import_session(data("First"))
    second=store.import_session(data("Second"))
    h=CommandHandler(store,["admin"],"https://example.test/")
    assert "Specify SESSION:PR" in h.handle("!edit 123 title uncertain","admin")
    assert "updated" in h.handle(f"!edit {second}:123 title Selected","admin")
    assert store.snapshot(first)["items"][0]["summary"]=="Example 123"
    assert store.snapshot(second)["items"][0]["summary"]=="Selected"
    store.open(first,"admin")
    assert "updated" in h.handle("!edit 123 title Active","admin")
    assert store.snapshot(first)["items"][0]["summary"]=="Active"


def test_web_offline_label_without_irc_contact_hint(handler):
    handler.handle("!assign-name 123 <script>Example Person</script>","admin")
    client=create_app(handler.store).test_client()
    page=client.get("/").data
    assert b"offline participant" in page
    assert b"Contact a coordinator" in page
    assert b"Contact via IRC to coordinate" not in page
    assert b"&lt;script&gt;Example Person&lt;/script&gt;" in page
    assert b"<script>Example Person</script>" not in page
    assert "events" not in client.get("/api/worklist").json


def test_migration_from_scheduling_database(tmp_path):
    db=tmp_path/"old.sqlite"
    schema=SCHEMA.replace(",\n owner_kind TEXT CHECK(owner_kind IN ('irc','name'))","")
    # Keep the trailing comma before the primary key, as in the previous schema.
    schema=schema.replace(",\n subject TEXT, subject_kind TEXT","")
    with sqlite3.connect(db) as conn:
        conn.executescript(schema)
        conn.execute("INSERT INTO sessions(id,title,scope,state) VALUES(1,'Old','src','active')")
        conn.execute("""INSERT INTO items(session_id,pr_id,summary,component,objective,patch_status,
                     prerequisites,difficulty,status,owner,owner_nick)
                     VALUES(1,123,'PR','bin','Inspect','unchecked','None','easy','claimed','alice','Alice')""")
        conn.execute("INSERT INTO events(session_id,pr_id,actor,action,at) VALUES(1,123,'alice','claim','2026-01-01')")
    store=Store(db)
    snapshot=store.snapshot()
    assert snapshot["items"][0]["owner_kind"]=="irc"
    assert snapshot["stats"]["participants"]==1
    h=CommandHandler(store,["admin"],"https://example.test/")
    assert "processed" in h.handle("!done 123 finished","alice")
    assert Store(db).snapshot()["stats"]["completed_outcomes"]==1

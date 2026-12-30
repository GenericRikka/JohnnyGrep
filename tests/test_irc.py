from irc.client import Event
from bugbusting.bot import AccountGate, safe_reply, route_command
from bugbusting.commands import CommandHandler
from bugbusting.database import Store
from test_sessions import data

def event(tags=None, text="!claim 123", target="#freebsd-bugbusting", nick="same!u@host"):
    from irc.client import NickMask
    return Event("pubmsg",NickMask(nick),target,[text],tags or [])

def test_account_tag_missing():
    gate=AccountGate(); gate.update("ACK","account-tag")
    assert gate.account(event()) is None
    assert gate.account(event([{"key":"account","value":"*"}])) is None
    assert gate.account(event([{"key":"+account","value":"admin"}])) is None
    assert gate.account(event([{"key":"account","value":"alice"}]))=="alice"

def test_capability_required(tmp_path):
    gate=AccountGate()
    store=Store(tmp_path/"db")
    store.open(store.import_session(data()),"admin")
    handler=CommandHandler(store,["admin"],"https://example.test")
    e=event([{"key":"account","value":"alice"}])
    assert "authenticated" in route_command(handler,gate,e,"#freebsd-bugbusting","bot")[1]
    gate.update("ACK","account-tag")
    assert "claimed" in route_command(handler,gate,e,"#freebsd-bugbusting","bot")[1]
    gate.update("DEL","account-tag")
    assert gate.account(e) is None

def test_irc_reply_safety():
    result=safe_reply("hello\r\nOPER admin"+"💜"*400,"#freebsd-bugbusting")
    assert "\r" not in result and "\n" not in result
    assert len(("PRIVMSG #freebsd-bugbusting :"+result+"\r\n").encode())<=512
    assert result.endswith("…")

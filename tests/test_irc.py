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

def test_real_parser_join_and_kick(tmp_path,monkeypatch):
    """Exercise python-irc over a socketpair; TLS is stubbed only for this local test."""
    import socket,threading
    from bugbusting import bot
    class FakeTLS:
        def wrap_socket(self,raw,server_hostname): return raw
    a,b=socket.socketpair()
    b.settimeout(4)
    monkeypatch.setattr(bot.ssl,"create_default_context",lambda:FakeTLS())
    monkeypatch.setattr(bot.socket,"create_connection",lambda address,timeout:a)
    store=Store(tmp_path/"db")
    store.open(store.import_session(data()),"admin")
    cfg={"host":"example.test","port":6697,"nick":"BugBuster","account":"BugBuster","channel":"#test"}
    worker=bot.IRCBot(cfg,CommandHandler(store,["admin"],"https://example.test/"))
    t=threading.Thread(target=worker._connect,args=("notreal",),daemon=True)
    t.start()
    f=b.makefile("rb")
    def recv(expect): assert f.readline().startswith(expect)
    def send(line): b.sendall(line+b"\r\n")
    try:
        recv(b"CAP LS"); recv(b"NICK BugBuster"); recv(b"USER BugBuster")
        send(b":server CAP * LS :sasl account-tag"); recv(b"CAP REQ sasl")
        send(b":server CAP BugBuster ACK :sasl"); recv(b"AUTHENTICATE PLAIN")
        send(b"AUTHENTICATE +"); recv(b"AUTHENTICATE ")
        send(b":server 903 BugBuster :SASL authentication successful"); recv(b"CAP END")
        send(b":server 001 BugBuster :Welcome")
        recv(b"MODE BugBuster +B")
        recv(b"CAP REQ account-tag")
        send(b":server CAP BugBuster ACK :account-tag"); recv(b"JOIN #test")
        send(b"@account=Alice :x!u@host PRIVMSG BugBuster :!claim 124")
        send(b"PING :barrier"); recv(b"PONG barrier")
        assert store.snapshot()["items"][1]["owner"] is None
        send(b":BugBuster!u@host JOIN #test")
        send(b"@account=Bob :y!u@host PRIVMSG #test :!claim 123")
        recv(b"PRIVMSG #test :PR 123 claimed by bob.")
        assert store.snapshot()["items"][0]["owner"]=="bob"
        send(b":operator!u@host KICK #test BugBuster :testing")
        recv(b"QUIT")
        t.join(3)
        assert not t.is_alive()
    finally:
        try: b.shutdown(socket.SHUT_RDWR)
        except OSError: pass
        f.close(); b.close(); t.join(4)

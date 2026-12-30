"""IRC transport using python-irc, verified TLS, SASL and account-tag."""
import logging
import os
import random
import socket
import sqlite3
import ssl
import time
from collections import deque
from irc.client import Reactor, ServerConnectionError
from .database import DomainError, normalize_account
from .commands import MUTATIONS, CommandHandler, operator_accounts

log=logging.getLogger(__name__)

class AccountGate:
    def __init__(self):
        self.enabled=False
    def update(self,subcommand,capabilities):
        caps=capabilities.split()
        if subcommand=="ACK" and "account-tag" in caps: self.enabled=True
        if (subcommand in ("DEL","NAK") and "account-tag" in caps) or "-account-tag" in caps:
            self.enabled=False
    def account(self,event):
        if not self.enabled: return None
        values=[tag.get("value") for tag in event.tags if tag.get("key")=="account"]
        if len(values)!=1: return None
        try: return normalize_account(values[0])
        except DomainError: return None

def safe_reply(text,target):
    safe="".join(c if ord(c)>=32 and ord(c)!=127 else " " for c in text)
    limit=510-len(f"PRIVMSG {target} :".encode())
    raw=safe.encode()
    if len(raw)<=limit: return safe
    return raw[:max(0,limit-3)].decode("utf-8",errors="ignore")+"…"

def route_command(handler,gate,event,channel,botnick):
    if event.type not in ("pubmsg","privmsg") or not event.arguments or not event.source:
        return None
    if event.type=="pubmsg" and event.target.lower()!=channel.lower(): return None
    if event.type=="privmsg" and event.target.lower()!=botnick.lower(): return None
    text=event.arguments[0]
    if not text.startswith("!"): return None
    reply=handler.handle(text,gate.account(event),event.source.nick)
    cmd=text.split(maxsplit=1)[0].lower()
    target=channel if cmd in MUTATIONS and not reply.startswith("Error:") else event.source.nick
    return target,safe_reply(reply,target)

class IRCBot:
    def __init__(self,config,handler):
        self.config=config
        self.handler=handler

    def run(self):
        # python-irc debug output contains SASL payloads. Do not enable it.
        logging.getLogger("irc").setLevel(logging.CRITICAL)
        password=os.environ.get(self.config["password_env"])
        if not password: raise DomainError(f"Set {self.config['password_env']} before starting the bot")
        if len(("\0"+self.config["account"]+"\0"+password).encode())>297:
            raise DomainError("SASL credentials exceed the supported PLAIN payload size")
        delay=2
        while True:
            try:
                duration=self._connect(password)
                if duration>60: delay=2
            except (OSError,ServerConnectionError) as exc:
                log.warning("IRC connection failed: %s",type(exc).__name__)
            except KeyboardInterrupt:
                return
            time.sleep(delay+random.random())
            delay=min(delay*2,120)

    def _connect(self,password):
        c=self.config
        gate=AccountGate()
        tls=ssl.create_default_context()
        def factory(address):
            raw=socket.create_connection(address,timeout=20)
            try:
                wrapped=tls.wrap_socket(raw,server_hostname=c["host"])
                wrapped.settimeout(20)
                return wrapped
            except BaseException:
                raw.close()
                raise
        reactor=Reactor()
        conn=reactor.server()
        start=time.monotonic()
        authenticated=False
        joined=False
        join_requested=False
        last_activity=start
        ping_time=None
        outgoing=deque(maxlen=50)
        next_send=0.0
        next_schedule=0.0
        recent={}
        def activity(connection,event):
            nonlocal last_activity,ping_time
            last_activity=time.monotonic()
            ping_time=None
        def success(connection,event):
            nonlocal authenticated
            authenticated=True
        def failure(connection,event):
            log.warning("IRC registration/authentication failed")
            connection.disconnect("Unable to authenticate")
        def welcome(connection,event):
            if not authenticated:
                connection.disconnect("SASL required"); return
            connection.send_raw(f"MODE {connection.get_nickname()} +B")
            connection.cap("REQ","account-tag")
        def capabilities(connection,event):
            nonlocal join_requested
            if len(event.arguments)<2: return
            gate.update(event.arguments[0],event.arguments[-1])
            if authenticated and gate.enabled and not join_requested:
                connection.join(c["channel"]); join_requested=True
            if joined and not gate.enabled:
                connection.disconnect("Required account-tag capability lost")
            elif event.arguments[0]=="NAK" and "account-tag" in event.arguments[-1].split():
                connection.disconnect("Required account-tag capability refused")
        def membership(connection,event):
            nonlocal joined
            if not event.target or event.target.lower()!=c["channel"].lower(): return
            self_nick=connection.get_nickname().lower()
            if event.type=="join" and event.source and event.source.nick.lower()==self_nick:
                joined=True
            elif (event.type=="part" and event.source and event.source.nick.lower()==self_nick) or (event.type=="kick" and event.arguments and event.arguments[0].lower()==self_nick):
                joined=False
                connection.disconnect("Lost configured channel")
        def message(connection,event):
            if not joined or not gate.enabled or not event.arguments or not event.arguments[0].startswith("!"):
                return
            t=time.monotonic()
            identity=gate.account(event) or str(event.source)
            if t-recent.get(identity,-10)<1 or len(outgoing)>=40: return
            recent[identity]=t
            if len(recent)>500:
                for key in list(recent):
                    if t-recent[key]>60: del recent[key]
                if len(recent)>500: recent.clear()
            result=route_command(self.handler,gate,event,c["channel"],connection.get_nickname())
            if result: outgoing.append(result)
        for name,callback in (("all_raw_messages",activity),("saslsuccess",success),("login_failed",failure),("nicknameinuse",failure),("welcome",welcome),("cap",capabilities),("join",membership),("part",membership),("kick",membership),("pubmsg",message),("privmsg",message)):
            conn.add_global_handler(name,callback)
        try:
            conn.connect(c["host"],c["port"],c["nick"],password=password,
                         sasl_login=c["account"],username=c["nick"],ircname="FreeBSD BugBusting bot; operator: GenericRikka",connect_factory=factory)
            while conn.is_connected():
                reactor.process_once(timeout=0.25)
                t=time.monotonic()
                if not joined and t-start>45:
                    conn.disconnect("Registration timed out"); break
                if ping_time is not None and t-ping_time>60:
                    conn.disconnect("Ping timed out"); break
                if ping_time is None and t-last_activity>120:
                    conn.send_raw("PING :bugbusting"); ping_time=t
                if joined and gate.enabled and t >= next_schedule:
                    next_schedule = t + 2
                    try:
                        sid = self.handler.store.open_due()
                    except sqlite3.Error:
                        log.exception("Unable to check scheduled session")
                    else:
                        if sid is not None:
                            outgoing.append((c["channel"], f"Session {sid} opened automatically. Claims are now available!"))
                if outgoing and t>=next_send:
                    target,reply=outgoing.popleft()
                    conn.privmsg(target,reply); next_send=t+2.1
        finally:
            if conn.is_connected(): conn.disconnect("Stopping")
        return time.monotonic()-start

def run_bot(config,store):
    IRCBot(config["irc"],CommandHandler(store,operator_accounts(config["irc"]),config["web"]["public_url"])).run()

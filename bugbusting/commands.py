"""Shared command parser: authenticated identities only, never nicknames."""
import logging
import sqlite3
from .database import DomainError, normalize_account

HELP = "!help | !worklist | !pr ID | !next | !claim ID | !release ID | !mine | !block ID reason | !done ID summary | !stats"
MUTATIONS={"!claim","!release","!block","!done","!open","!close","!force-release"}
COORDINATOR={"!open","!close","!force-release"}
NO_ARGS={"!help","!worklist","!next","!mine","!stats","!close"}

class CommandHandler:
    def __init__(self,store,coordinators,worklist_url):
        self.store=store
        self.coordinators={normalize_account(a) for a in coordinators}
        self.worklist_url=worklist_url

    def handle(self,text,account,nick=None):
        try:
            return self._handle(text,account,nick)
        except DomainError as exc:
            return f"Error: {exc}"
        except sqlite3.Error:
            logging.getLogger(__name__).exception("Database operation failed")
            return "Error: database temporarily unavailable; please retry."

    def _handle(self,text,account,nick=None):
        if not isinstance(text,str) or len(text)>1200:
            raise DomainError("Command too long")
        words=text.strip().split(maxsplit=2)
        if not words: raise DomainError("Empty command")
        cmd=words[0].lower()
        if cmd in MUTATIONS or cmd=="!mine":
            account=normalize_account(account)
        if cmd in COORDINATOR and account not in self.coordinators:
            raise DomainError("Only a coordinator can use that command")
        if cmd in NO_ARGS and len(words)!=1: raise DomainError(f"Usage: {cmd}")
        if cmd=="!help":
            return HELP+(" | !open SESSION | !close | !force-release ID" if account in self.coordinators else "")
        if cmd=="!worklist": return self.worklist_url
        if cmd=="!close":
            self.store.close(account); return "Session closed; outstanding claims expired."
        if cmd in ("!pr","!claim","!release","!open","!force-release","!block","!done"):
            n=3 if cmd in ("!block","!done") else 2
            if len(words)!=n or not words[1].isascii() or not words[1].isdigit() or len(words[1])>10:
                raise DomainError(f"Usage: {cmd} ID"+(" summary" if n==3 else ""))
            pr=int(words[1])
            if not 1<=pr<=2147483647: raise DomainError("Invalid ID")
            if cmd=="!open":
                self.store.open(pr,account); return f"Session {pr} opened."
            if cmd=="!claim":
                self.store.claim(pr,account,nick); return f"PR {pr} claimed by {account}."
            if cmd in ("!release","!force-release"):
                self.store.release(pr,account,force=cmd=="!force-release"); return f"PR {pr} released by {account}."
            if cmd=="!block":
                self.store.block(pr,account,words[2]); return f"PR {pr} blocked by {account}; reason recorded."
            if cmd=="!done":
                self.store.done(pr,account,words[2]); return f"PR {pr} processed by {account}; outcome recorded."
            snapshot=self.store.snapshot()
            item=next((i for i in snapshot["items"] if i["pr_id"]==pr),None)
            if item is None: raise DomainError("PR not in the worklist")
            return f"PR {pr} [{item['status']}] {item['summary']} | Objective: {item['objective']} | https://bugs.freebsd.org/bugzilla/show_bug.cgi?id={pr}"
        if cmd not in ("!next","!mine","!stats"):
            raise DomainError("Unknown command; use !help")
        snap=self.store.snapshot()
        if cmd=="!stats":
            return f"Session {snap['id']} ({snap['state']}): "+", ".join(f"{k}={v}" for k,v in snap["stats"].items())
        if cmd=="!mine":
            claims=[str(i["pr_id"]) for i in snap["items"] if i["owner"]==account and i["status"] in ("claimed","blocked")]
            return "Your claims: "+(", ".join(claims) if claims else "none")
        if snap["state"]!="active": return "No active session; see !worklist for planned sessions."
        items=[i for i in snap["items"] if i["status"]=="available"]
        if not items: return "No available PRs."
        item=min(items,key=lambda i:({"easy":0,"medium":1,"hard":2}[i["difficulty"]],i["pr_id"]))
        return f"PR {item['pr_id']}: {item['summary']} | Objective: {item['objective']} | !claim {item['pr_id']}"

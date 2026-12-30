"""Shared command parser: authenticated identities only, never nicknames."""
import logging
import sqlite3
from .database import DomainError, normalize_account

HELP = "!help | !worklist | !pr ID | !who ID | !next | !claim ID | !release ID | !mine | !block ID reason | !unblock ID | !done ID summary | !stats"
OPERATOR_HELP = ("!open SESSION | !close | !force-release ID | !unblock ID | !reopen ID reason | "
                 "!assign ID ACCOUNT [NICK] | !reassign ID ACCOUNT [NICK] | "
                 "!assign-name ID NAME | !reassign-name ID NAME | !force-block ID reason | !force-done ID summary | !help worklist")
WORKLIST_HELP = ("!add ID summary | objective ; !edit ID FIELD value ; !remove ID reason. "
                 "Use SESSION:ID to choose a planned/active session explicitly. "
                 "Fields: summary, objective, component, difficulty, patch_status, prerequisites.")
CURATION={"!add","!edit","!remove"}
COORDINATOR={"!open","!close","!force-release","!reopen","!assign","!reassign",
             "!assign-name","!reassign-name","!force-block","!force-done"} | CURATION
MUTATIONS=COORDINATOR | {"!claim","!release","!block","!done","!unblock"}
NO_ARGS={"!worklist","!next","!mine","!stats","!close"}
WITH_DETAIL={"!block","!done","!reopen","!assign","!reassign","!assign-name",
             "!reassign-name","!force-block","!force-done"} | CURATION


def operator_accounts(config):
    """Both the new operators list and the legacy coordinators list grant privileges."""
    accounts=set()
    for key in ("operators","coordinators"):
        values=config.get(key,[])
        if not isinstance(values,list):
            raise DomainError(f"IRC {key} must be a list of authenticated accounts")
        accounts.update(normalize_account(value) for value in values)
    if not accounts:
        raise DomainError("At least one coordinator/operator is required")
    return accounts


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
            raise DomainError("Only a coordinator/operator can use that command")
        if cmd in NO_ARGS and len(words)!=1: raise DomainError(f"Usage: {cmd}")
        if cmd=="!help":
            try:
                is_operator=normalize_account(account) in self.coordinators
            except DomainError:
                is_operator=False
            if len(words)==1:
                return HELP+(" | !help operator" if is_operator else "")
            if len(words)==2 and words[1] in ("operator","admin","worklist"):
                if not is_operator:
                    raise DomainError("Only a coordinator/operator can use that command")
                return WORKLIST_HELP if words[1]=="worklist" else OPERATOR_HELP
            raise DomainError("Usage: !help [operator|worklist]")
        if cmd=="!worklist": return self.worklist_url
        if cmd=="!close":
            self.store.close(account); return "Session closed; outstanding claims expired."
        if cmd in (MUTATIONS | {"!pr","!who"}):
            n=3 if cmd in WITH_DETAIL else 2
            if len(words)!=n:
                raise DomainError(f"Usage: {cmd} ID"+(" details" if n==3 else ""))
            ids=words[1].split(":") if cmd in CURATION else [words[1]]
            if len(ids)>2 or any(not x.isascii() or not x.isdigit() or len(x)>10 or not 1<=int(x)<=2147483647 for x in ids):
                raise DomainError("Invalid ID")
            pr=int(ids[-1])
            sid=int(ids[0]) if len(ids)==2 else None
            if cmd=="!add":
                summary,sep,objective=words[2].partition("|")
                if not sep:
                    raise DomainError("Usage: !add ID summary | objective")
                sid=self.store.add_item(pr,account,summary,objective,sid)
                return f"PR {pr} added to session {sid} by {account}."
            if cmd=="!edit":
                parts=words[2].split(maxsplit=1)
                if len(parts)!=2:
                    raise DomainError("Usage: !edit ID FIELD value")
                sid=self.store.edit_item(pr,account,parts[0],parts[1],sid)
                return f"PR {pr} updated in session {sid} by {account}."
            if cmd=="!remove":
                sid=self.store.remove_item(pr,account,words[2],sid)
                return f"PR {pr} removed from session {sid} by {account}."
            if cmd=="!open":
                self.store.open(pr,account); return f"Session {pr} opened."
            if cmd=="!claim":
                self.store.claim(pr,account,nick); return f"PR {pr} claimed by {account}."
            if cmd in ("!release","!force-release"):
                self.store.release(pr,account,force=cmd=="!force-release"); return f"PR {pr} released by {account}."
            if cmd=="!unblock":
                self.store.unblock(pr,account,force=account in self.coordinators)
                return f"PR {pr} unblocked by {account}; claim retained."
            if cmd=="!reopen":
                self.store.reopen(pr,account,words[2])
                return f"PR {pr} reopened by {account}; available for a new claim."
            if cmd in ("!assign","!reassign","!assign-name","!reassign-name"):
                reassign=cmd.startswith("!reassign")
                if cmd.endswith("-name"):
                    target=words[2]
                    self.store.assign(pr,account,target,kind="name",reassign=reassign)
                    label=f"{target.strip()} (offline)"
                else:
                    parts=words[2].split()
                    if not 1<=len(parts)<=2:
                        raise DomainError(f"Usage: {cmd} ID ACCOUNT [NICK]")
                    target=parts[0]
                    self.store.assign(pr,account,target,nick=parts[1] if len(parts)==2 else None,
                                      reassign=reassign)
                    label=parts[1] if len(parts)==2 else target
                return f"PR {pr} assigned to {label} by {account}."
            if cmd in ("!block","!force-block"):
                self.store.block(pr,account,words[2],force=cmd=="!force-block")
                return f"PR {pr} blocked by {account}; reason recorded."
            if cmd in ("!done","!force-done"):
                self.store.done(pr,account,words[2],force=cmd=="!force-done")
                return f"PR {pr} processed by {account}; outcome recorded."
            snapshot=self.store.snapshot()
            item=next((i for i in snapshot["items"] if i["pr_id"]==pr),None)
            if item is None: raise DomainError("PR not in the worklist")
            if cmd=="!who":
                if item["owner"] is None:
                    return f"PR {pr} [{item['status']}]: no claim owner."
                label=item["owner_nick"] or item["owner"]
                if item["owner_kind"]=="name":
                    label+=" (offline; contact a coordinator)"
                else:
                    label+=f" (IRC account: {item['owner']})"
                return f"PR {pr} [{item['status']}]: {label}."
            return f"PR {pr} [{item['status']}] {item['summary']} | Objective: {item['objective']} | https://bugs.freebsd.org/bugzilla/show_bug.cgi?id={pr}"
        if cmd not in ("!next","!mine","!stats"):
            raise DomainError("Unknown command; use !help")
        snap=self.store.snapshot()
        if cmd=="!stats":
            return f"Session {snap['id']} ({snap['state']}): "+", ".join(f"{k}={v}" for k,v in snap["stats"].items())
        if cmd=="!mine":
            claims=[str(i["pr_id"]) for i in snap["items"] if i["owner_kind"]=="irc" and i["owner"]==account and i["status"] in ("claimed","blocked")]
            return "Your claims: "+(", ".join(claims) if claims else "none")
        if snap["state"]!="active": return "No active session; see !worklist for planned sessions."
        items=[i for i in snap["items"] if i["status"]=="available"]
        if not items: return "No available PRs."
        item=min(items,key=lambda i:({"easy":0,"medium":1,"hard":2}[i["difficulty"]],i["pr_id"]))
        return f"PR {item['pr_id']}: {item['summary']} | Objective: {item['objective']} | !claim {item['pr_id']}"

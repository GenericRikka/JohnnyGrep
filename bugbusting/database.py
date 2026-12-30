"""SQLite session domain. Each transition and audit event is transactional."""
import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from .worklist import DomainError, validate, clean_text, ITEM_FIELDS, parse_time
from .reporting import counts

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
 id INTEGER PRIMARY KEY, title TEXT NOT NULL, scope TEXT NOT NULL,
 starts_at TEXT, ends_at TEXT, opened_at TEXT, closed_at TEXT,
 state TEXT NOT NULL DEFAULT 'planned' CHECK(state IN ('planned','active','closed'))
);
CREATE UNIQUE INDEX IF NOT EXISTS single_active ON sessions(state) WHERE state='active';
CREATE TABLE IF NOT EXISTS items (
 session_id INTEGER NOT NULL REFERENCES sessions(id), pr_id INTEGER NOT NULL,
 summary TEXT NOT NULL, component TEXT NOT NULL, objective TEXT NOT NULL,
 patch_status TEXT NOT NULL, prerequisites TEXT NOT NULL, difficulty TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','claimed','blocked','processed')),
 owner TEXT, outcome TEXT, owner_nick TEXT,
 owner_kind TEXT CHECK(owner_kind IN ('irc','name')),
 PRIMARY KEY(session_id, pr_id),
 CHECK ((status='available' AND owner IS NULL) OR (status!='available' AND owner IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(id),
 pr_id INTEGER, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT, at TEXT NOT NULL,
 subject TEXT, subject_kind TEXT
);
"""

def now():
    return datetime.now(timezone.utc).isoformat()

def normalize_account(account):
    if not isinstance(account,str) or not account or account == "*" or not account.isascii() or any(c.isspace() or ord(c)<33 or ord(c)==127 for c in account) or len(account)>64:
        raise DomainError("An authenticated IRC account is required")
    # IRC services account names use IRC case mapping; bracket equivalents
    # are handled consistently rather than treating the display nick as identity.
    return account.lower().translate(str.maketrans("[]\\^","{}|~"))

class Store:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
        # Existing SQLite databases can be upgraded without reimporting sessions.
        with self.connection(True) as conn:
            if "owner_nick" not in {row["name"] for row in conn.execute("PRAGMA table_info(items)")}:
                conn.execute("ALTER TABLE items ADD COLUMN owner_nick TEXT")
            if "owner_kind" not in {row["name"] for row in conn.execute("PRAGMA table_info(items)")}:
                conn.execute("ALTER TABLE items ADD COLUMN owner_kind TEXT CHECK(owner_kind IN ('irc','name'))")
            conn.execute("UPDATE items SET owner_kind='irc' WHERE owner IS NOT NULL AND owner_kind IS NULL")
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(events)")}
            for column in ("subject", "subject_kind"):
                if column not in columns:
                    conn.execute(f"ALTER TABLE events ADD COLUMN {column} TEXT")

    @contextmanager
    def connection(self, write=False):
        conn=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        conn.row_factory=sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            if write: conn.execute("BEGIN IMMEDIATE")
            yield conn
            if conn.in_transaction: conn.commit()
        except BaseException:
            if conn.in_transaction: conn.rollback()
            raise
        finally:
            conn.close()

    def import_session(self,session):
        d=validate(session)
        with self.connection(True) as conn:
            sid=conn.execute("INSERT INTO sessions(title,scope,starts_at,ends_at) VALUES(?,?,?,?)",
                tuple(d[k] for k in ("title","scope","starts_at","ends_at"))).lastrowid
            fields=("pr_id",)+ITEM_FIELDS
            conn.executemany("INSERT INTO items(session_id,"+",".join(fields)+") VALUES("+",".join("?" for _ in range(len(fields)+1))+")",
                [(sid,*(item[k] for k in fields)) for item in d["items"]])
            return sid

    def schedule(self, session_id, starts_at, ends_at=None):
        start = parse_time(starts_at, "starts_at")
        end = parse_time(ends_at, "ends_at")
        if start is None or (end and end <= start):
            raise DomainError("A start time is required; end must be after start")
        with self.connection(True) as conn:
            if conn.execute(
                "UPDATE sessions SET starts_at=?,ends_at=? WHERE id=? AND state='planned'",
                (start, end, session_id)
            ).rowcount != 1:
                raise DomainError("Session does not exist or is not planned")

    def open_due(self, at=None):
        """Open at most one due session, atomically; never reopen a closed one."""
        at = parse_time(at, "at") if at is not None else now()
        with self.connection(True) as conn:
            if conn.execute("SELECT 1 FROM sessions WHERE state='active'").fetchone():
                return None
            row = conn.execute(
                """SELECT id FROM sessions WHERE state='planned'
                   AND starts_at IS NOT NULL AND starts_at <= ?
                   AND (ends_at IS NULL OR ends_at > ?)
                   ORDER BY starts_at,id LIMIT 1""", (at, at)
            ).fetchone()
            if row is None:
                return None
            sid = row["id"]
            conn.execute("UPDATE sessions SET state='active',opened_at=? WHERE id=?", (at, sid))
            self._event(conn, sid, "scheduler", "open", detail="Scheduled start")
            return sid

    def _active(self,conn):
        row=conn.execute("SELECT id FROM sessions WHERE state='active'").fetchone()
        if row is None: raise DomainError("No active session")
        return row[0]

    def _event(self,conn,sid,actor,action,pr_id=None,detail=None,subject=None,subject_kind=None):
        conn.execute(
            "INSERT INTO events(session_id,pr_id,actor,action,detail,at,subject,subject_kind) VALUES(?,?,?,?,?,?,?,?)",
            (sid,pr_id,actor,action,detail,now(),subject,subject_kind)
        )

    def open(self,session_id,actor):
        actor=normalize_account(actor)
        with self.connection(True) as conn:
            if conn.execute("SELECT 1 FROM sessions WHERE state='active'").fetchone():
                raise DomainError("A session is already active")
            if conn.execute("UPDATE sessions SET state='active',opened_at=? WHERE id=? AND state='planned'",(now(),session_id)).rowcount!=1:
                raise DomainError("Session does not exist or is not planned")
            self._event(conn,session_id,actor,"open")

    def close(self,actor):
        actor=normalize_account(actor)
        with self.connection(True) as conn:
            sid=self._active(conn)
            for row in conn.execute("SELECT pr_id,owner,owner_kind FROM items WHERE session_id=? AND status IN ('claimed','blocked')",(sid,)):
                self._event(conn,sid,actor,"expire",row["pr_id"],row["owner"],row["owner"],row["owner_kind"])
            conn.execute("UPDATE items SET status='available',owner=NULL,owner_nick=NULL,owner_kind=NULL,outcome=NULL WHERE session_id=? AND status IN ('claimed','blocked')",(sid,))
            conn.execute("UPDATE sessions SET state='closed',closed_at=? WHERE id=?",(now(),sid))
            self._event(conn,sid,actor,"close")

    def _transition(self,pr_id,account,action,detail=None,force=False,nick=None,
                    assignee=None,assignee_kind="irc"):
        actor=normalize_account(account)
        with self.connection(True) as conn:
            sid=self._active(conn)
            item=conn.execute("SELECT * FROM items WHERE session_id=? AND pr_id=?",(sid,pr_id)).fetchone()
            if item is None:
                raise DomainError("PR is not in the active worklist")
            owner, kind, owner_nick = item["owner"], item["owner_kind"], item["owner_nick"]
            previous = {"owner": owner, "kind": kind, "display": owner_nick,
                        "status": item["status"], "outcome": item["outcome"]}
            subject, subject_kind = owner, kind
            audit_action = action
            if action in ("claim", "assign", "reassign"):
                if action != "reassign" and item["status"] != "available":
                    raise DomainError("PR is not available")
                if action == "reassign" and item["status"] not in ("claimed","blocked"):
                    raise DomainError("PR is not claimed or blocked")
                if action == "claim":
                    owner, kind = actor, "irc"
                    owner_nick = clean_text(nick,"IRC nickname",64) if nick else actor
                elif assignee_kind == "irc":
                    owner, kind = normalize_account(assignee), "irc"
                    owner_nick = clean_text(nick,"IRC nickname",64) if nick else clean_text(assignee,"IRC account",64)
                    if any(c.isspace() for c in owner_nick):
                        raise DomainError("IRC nickname cannot contain whitespace")
                elif assignee_kind == "name":
                    owner_nick = clean_text(assignee,"participant name",80)
                    owner, kind = owner_nick.casefold(), "name"
                else:
                    raise DomainError("Unknown participant type")
                if action == "reassign" and (owner,kind) == (previous["owner"],previous["kind"]):
                    raise DomainError("PR is already assigned to that participant")
                status,outcome = "claimed",None
                subject,subject_kind = owner,kind
                if action != "claim":
                    detail = json.dumps({"previous":previous,"display":owner_nick},ensure_ascii=False)
            elif action == "reopen":
                if item["status"] != "processed":
                    raise DomainError("PR is not processed")
                reason=clean_text(detail,"reason")
                detail=json.dumps({"reason":reason,"previous":previous},ensure_ascii=False)
                status,owner,kind,owner_nick,outcome="available",None,None,None,None
            else:
                if item["status"] not in ("claimed","blocked"):
                    raise DomainError("PR is not claimed or blocked")
                if (kind != "irc" or owner != actor) and not force:
                    raise DomainError("Only the claim owner may change this PR")
                if action == "release":
                    status,owner,kind,owner_nick,outcome="available",None,None,None,None
                    if force:
                        detail=f"Previous owner: {previous['owner']}"
                elif action == "unblock":
                    if item["status"] != "blocked":
                        raise DomainError("PR is not blocked")
                    status,outcome="claimed",None
                    detail=json.dumps({"previous":previous},ensure_ascii=False)
                elif action in ("block","done"):
                    status="blocked" if action=="block" else "processed"
                    outcome=clean_text(detail,"summary" if action=="done" else "reason")
                else:
                    raise DomainError("Invalid transition")
                if force and action in ("release","block","done","unblock"):
                    audit_action="force-"+action
            conn.execute(
                "UPDATE items SET status=?,owner=?,outcome=?,owner_nick=?,owner_kind=? WHERE session_id=? AND pr_id=?",
                (status,owner,outcome,owner_nick,kind,sid,pr_id)
            )
            self._event(conn,sid,actor,audit_action,pr_id,detail,subject,subject_kind)

    def claim(self,pr_id,account,nick=None):
        self._transition(pr_id,account,"claim",nick=nick)

    def release(self,pr_id,account,force=False):
        self._transition(pr_id,account,"release",force=force)

    def block(self,pr_id,account,reason,force=False):
        self._transition(pr_id,account,"block",reason,force=force)

    def done(self,pr_id,account,summary,force=False):
        self._transition(pr_id,account,"done",summary,force=force)

    def unblock(self,pr_id,account,force=False):
        self._transition(pr_id,account,"unblock",force=force)

    def reopen(self,pr_id,account,reason):
        self._transition(pr_id,account,"reopen",reason)

    def assign(self,pr_id,account,assignee,kind="irc",nick=None,reassign=False):
        self._transition(pr_id,account,"reassign" if reassign else "assign",
                         nick=nick,assignee=assignee,assignee_kind=kind)

    def _editable_session(self,conn,session_id=None):
        if session_id is not None:
            row=conn.execute("SELECT id FROM sessions WHERE id=? AND state IN ('planned','active')",
                             (session_id,)).fetchone()
            if row is None:
                raise DomainError("Session does not exist or is closed")
            return row[0]
        row=conn.execute("SELECT id FROM sessions WHERE state='active'").fetchone()
        if row is not None:
            return row[0]
        rows=conn.execute("SELECT id FROM sessions WHERE state='planned'").fetchall()
        if len(rows)!=1:
            raise DomainError("Specify SESSION:PR when there is not exactly one planned session")
        return rows[0][0]

    def add_item(self,pr_id,account,summary,objective,session_id=None):
        actor=normalize_account(account)
        # Reuse import validation for exactly the same item constraints.
        item=validate({"title":"Worklist update","scope":"src","items":[{
            "pr_id":pr_id,"summary":summary,"objective":objective,"component":"unclassified",
            "difficulty":"medium","patch_status":"Unverified","prerequisites":"Not specified"
        }]})["items"][0]
        with self.connection(True) as conn:
            sid=self._editable_session(conn,session_id)
            if conn.execute("SELECT 1 FROM items WHERE session_id=? AND pr_id=?",(sid,pr_id)).fetchone():
                raise DomainError("PR already exists in this worklist")
            if conn.execute("SELECT count(*) FROM items WHERE session_id=?",(sid,)).fetchone()[0]>=1000:
                raise DomainError("Worklist already contains 1000 PRs")
            fields=("pr_id",)+ITEM_FIELDS
            conn.execute("INSERT INTO items(session_id,"+",".join(fields)+") VALUES("+",".join("?" for _ in range(len(fields)+1))+")",
                         (sid,*(item[k] for k in fields)))
            self._event(conn,sid,actor,"add-item",pr_id,json.dumps(item,ensure_ascii=False))
            return sid

    def edit_item(self,pr_id,account,field,value,session_id=None):
        actor=normalize_account(account)
        field={"description":"objective","title":"summary"}.get(field,field)
        if field not in ITEM_FIELDS:
            raise DomainError("Invalid field; use "+", ".join(ITEM_FIELDS))
        value=clean_text(value,field)
        if field=="difficulty" and value not in ("easy","medium","hard"):
            raise DomainError("Difficulty must be easy, medium or hard")
        with self.connection(True) as conn:
            sid=self._editable_session(conn,session_id)
            row=conn.execute("SELECT * FROM items WHERE session_id=? AND pr_id=?",(sid,pr_id)).fetchone()
            if row is None:
                raise DomainError("PR not in the worklist")
            # The column name is from the fixed ITEM_FIELDS allowlist above.
            conn.execute(f"UPDATE items SET {field}=? WHERE session_id=? AND pr_id=?",(value,sid,pr_id))
            self._event(conn,sid,actor,"edit-item",pr_id,json.dumps(
                {"field":field,"previous":row[field],"value":value},ensure_ascii=False))
            return sid

    def remove_item(self,pr_id,account,reason,session_id=None):
        actor=normalize_account(account)
        reason=clean_text(reason,"reason")
        with self.connection(True) as conn:
            sid=self._editable_session(conn,session_id)
            row=conn.execute("SELECT * FROM items WHERE session_id=? AND pr_id=?",(sid,pr_id)).fetchone()
            if row is None:
                raise DomainError("PR not in the worklist")
            if row["status"]!="available":
                raise DomainError("PR must be available before removal; release or reopen it first")
            self._event(conn,sid,actor,"remove-item",pr_id,json.dumps(
                {"reason":reason,"previous":dict(row)},ensure_ascii=False))
            conn.execute("DELETE FROM items WHERE session_id=? AND pr_id=?",(sid,pr_id))
            return sid

    def snapshot(self,session_id=None):
        with self.connection() as conn:
            conn.execute("BEGIN")
            row=conn.execute("SELECT * FROM sessions WHERE id=?",(session_id,)).fetchone() if session_id is not None else conn.execute(
                "SELECT * FROM sessions ORDER BY CASE state WHEN 'active' THEN 0 WHEN 'planned' THEN 1 ELSE 2 END,id DESC LIMIT 1").fetchone()
            if row is None: raise DomainError("Session not found")
            result=dict(row); sid=result["id"]
            result["items"]=[dict(i) for i in conn.execute("SELECT * FROM items WHERE session_id=? ORDER BY pr_id",(sid,))]
            result["events"]=[dict(i) for i in conn.execute("SELECT * FROM events WHERE session_id=? ORDER BY id",(sid,))]
            result["stats"]=counts(result["items"],result["events"])
            return result

    def history(self):
        with self.connection() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM sessions ORDER BY id DESC")]

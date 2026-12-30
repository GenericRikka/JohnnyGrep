"""SQLite session domain. Each transition and audit event is transactional."""
import sqlite3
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
 PRIMARY KEY(session_id, pr_id),
 CHECK ((status='available' AND owner IS NULL) OR (status!='available' AND owner IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(id),
 pr_id INTEGER, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT, at TEXT NOT NULL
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

    def _event(self,conn,sid,actor,action,pr_id=None,detail=None):
        conn.execute("INSERT INTO events(session_id,pr_id,actor,action,detail,at) VALUES(?,?,?,?,?,?)",
            (sid,pr_id,actor,action,detail,now()))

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
            for row in conn.execute("SELECT pr_id,owner FROM items WHERE session_id=? AND status IN ('claimed','blocked')",(sid,)):
                self._event(conn,sid,actor,"expire",row["pr_id"],row["owner"])
            conn.execute("UPDATE items SET status='available',owner=NULL,owner_nick=NULL,outcome=NULL WHERE session_id=? AND status IN ('claimed','blocked')",(sid,))
            conn.execute("UPDATE sessions SET state='closed',closed_at=? WHERE id=?",(now(),sid))
            self._event(conn,sid,actor,"close")

    def _transition(self,pr_id,account,action,detail=None,force=False,nick=None):
        actor=normalize_account(account)
        with self.connection(True) as conn:
            sid=self._active(conn)
            item=conn.execute("SELECT * FROM items WHERE session_id=? AND pr_id=?",(sid,pr_id)).fetchone()
            if item is None: raise DomainError("PR is not in the active worklist")
            if action=="claim":
                if item["status"]!="available": raise DomainError("PR is not available")
                status,owner,outcome="claimed",actor,None
                owner_nick = clean_text(nick, "IRC nickname", 64) if nick else actor
            else:
                owner_nick = item["owner_nick"]
                if item["status"] not in ("claimed","blocked"):
                    raise DomainError("PR is not claimed or blocked")
                if item["owner"]!=actor and not force: raise DomainError("Only the claim owner may change this PR")
                if action=="release":
                    status,owner,outcome="available",None,None
                    owner_nick = None
                    if force: detail=f"Previous owner: {item['owner']}"
                else:
                    status,owner,outcome=("blocked" if action=="block" else "processed"),item["owner"],clean_text(detail,"summary" if action=="done" else "reason")
            conn.execute("UPDATE items SET status=?,owner=?,outcome=?,owner_nick=? WHERE session_id=? AND pr_id=?",(status,owner,outcome,owner_nick,sid,pr_id))
            self._event(conn,sid,actor,"force-release" if force else action,pr_id,detail)

    def claim(self,pr_id,account,nick=None): self._transition(pr_id,account,"claim",nick=nick)
    def release(self,pr_id,account,force=False): self._transition(pr_id,account,"release",force=force)
    def block(self,pr_id,account,reason): self._transition(pr_id,account,"block",reason)
    def done(self,pr_id,account,summary): self._transition(pr_id,account,"done",summary)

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

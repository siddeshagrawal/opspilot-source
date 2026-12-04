import json
from contextlib import closing
import logging
import sqlite3
import threading

from opspilot.schemas import ActivityEvent, ExecutionResult, ApprovalDecision, authorization_context_hash, now

logger = logging.getLogger("opspilot")


class Store:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS projections (workflow_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, failure TEXT, retries INTEGER NOT NULL DEFAULT 0, reason TEXT, submission_key TEXT UNIQUE);
        CREATE UNIQUE INDEX IF NOT EXISTS one_active_job ON jobs(workflow_id) WHERE status IN ('queued','running');
        CREATE TABLE IF NOT EXISTS workflows (
          id TEXT PRIMARY KEY, mode TEXT NOT NULL, created_at TEXT NOT NULL, failed INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY, workflow_id TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS executions (
          action_id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL UNIQUE,
          action_hash TEXT NOT NULL, action TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS execution_authorizations (
          workflow_id TEXT PRIMARY KEY, action_hash TEXT NOT NULL, context_hash TEXT NOT NULL,
          approval TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS execution_attempts (
          id INTEGER PRIMARY KEY, action_id TEXT NOT NULL, workflow_id TEXT NOT NULL,
          operation TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
          duration_ms REAL, http_status INTEGER, failure_category TEXT, retry_after REAL);
        CREATE TABLE IF NOT EXISTS github_cooldowns (destination TEXT PRIMARY KEY, until_epoch REAL NOT NULL);
        """)
        self.conn.execute("CREATE INDEX IF NOT EXISTS events_workflow_cursor ON events(workflow_id,id)")
        columns = {r[1] for r in self.conn.execute("PRAGMA table_info(executions)")}
        with self.conn:
            for name, definition in {"status": "TEXT NOT NULL DEFAULT 'legacy'", "mode": "TEXT NOT NULL DEFAULT 'dry_run'",
                                     "updated_at": "TEXT"}.items():
                if name not in columns:
                    self.conn.execute(f"ALTER TABLE executions ADD COLUMN {name} {definition}")

    def create(self, workflow_id, mode):
        with self.lock, self.conn:
            self.conn.execute("INSERT INTO workflows(id,mode,created_at) VALUES(?,?,?)", (workflow_id, mode, now()))

    def rows(self):
        with self.lock:
            return [dict(r) for r in self.conn.execute("SELECT * FROM workflows ORDER BY created_at DESC")]

    def row(self, workflow_id):
        with self.lock:
            row = self.conn.execute("SELECT * FROM workflows WHERE id=?", (workflow_id,)).fetchone()
            return dict(row) if row else None

    def mark_failed(self, workflow_id, failed=True):
        with self.lock, self.conn:
            self.conn.execute("UPDATE workflows SET failed=? WHERE id=?", (int(failed), workflow_id))

    def event(self, event: ActivityEvent):
        payload = event.model_dump_json()
        with self.lock, self.conn:
            self.conn.execute("INSERT INTO events(workflow_id,payload) VALUES(?,?)", (event.workflow_id, payload))
        logger.info(payload)

    def events(self, workflow_id):
        with self.lock:
            return [ActivityEvent.model_validate(dict(json.loads(r[0]), event_id=r[1])) for r in self.conn.execute(
                "SELECT payload,id FROM events WHERE workflow_id=? ORDER BY id", (workflow_id,))]

    def executions(self, workflow_id):
        with self.lock:
            return [dict(r) for r in self.conn.execute("SELECT * FROM executions WHERE workflow_id=?", (workflow_id,))]

    def record_execution(self, workflow_id, payload_hash, action):
        action_id = f"{workflow_id}:{payload_hash}"
        result = ExecutionResult(action_id=action_id)
        with self.lock, self.conn:
            self.conn.execute("INSERT OR IGNORE INTO executions(action_id,workflow_id,action_hash,action,result,created_at) VALUES(?,?,?,?,?,?)",
                              (action_id, workflow_id, payload_hash, json.dumps(action), result.model_dump_json(), now()))
            row = self.conn.execute("SELECT * FROM executions WHERE workflow_id=?", (workflow_id,)).fetchone()
            if row["action_hash"] != payload_hash:
                raise ValueError("Workflow already executed a different action")
            return ExecutionResult.model_validate_json(row["result"])

    def close(self):
        self.conn.close()

    def authorize_execution(self, state, decision):
        context_hash = authorization_context_hash(state)
        with self.lock, self.conn:
            self.conn.execute("INSERT OR IGNORE INTO execution_authorizations VALUES(?,?,?,?,?)",
                (state["workflow_id"], state["action_hash"], context_hash, json.dumps(decision.model_dump(exclude_none=True), sort_keys=True), now()))
            row = self.conn.execute("SELECT * FROM execution_authorizations WHERE workflow_id=?", (state["workflow_id"],)).fetchone()
            if row["context_hash"] != context_hash or row["action_hash"] != state["action_hash"] or ApprovalDecision.model_validate_json(row["approval"]).model_dump(exclude_none=True) != decision.model_dump(exclude_none=True):
                raise ValueError("Execution authorization already bound to a different approval")

    def verify_authorization(self, state):
        with self.lock:
            row = self.conn.execute("SELECT * FROM execution_authorizations WHERE workflow_id=?", (state["workflow_id"],)).fetchone()
            if row is None or row["action_hash"] != state["action_hash"] or row["context_hash"] != authorization_context_hash(state) or ApprovalDecision.model_validate_json(row["approval"]).model_dump(exclude_none=True) != ApprovalDecision.model_validate(state["approval"]).model_dump(exclude_none=True):
                raise ValueError("No matching durable human execution authorization")

    def execution(self, workflow_id):
        with self.lock:
            row = self.conn.execute("SELECT * FROM executions WHERE workflow_id=?", (workflow_id,)).fetchone()
            return dict(row) if row else None

    def prepare_execution(self, action, digest):
        result = ExecutionResult(action_id=action.action_id, mode=action.execution_mode, status="prepared",
                                 message="Approved execution intent persisted; not yet sent.")
        with self.lock, self.conn:
            self.conn.execute("""INSERT OR IGNORE INTO executions
                (action_id,workflow_id,action_hash,action,result,created_at,status,mode,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (action.action_id, action.workflow_id, digest, action.model_dump_json(), result.model_dump_json(), now(), "prepared", action.execution_mode, now()))
            row = self.execution(action.workflow_id)
            if not row or row["action_hash"] != digest or row["action_id"] != action.action_id or row["mode"] != action.execution_mode:
                raise ValueError("Existing execution intent differs from approved action")
            return row

    def finish_execution(self, workflow_id, result):
        with self.lock, self.conn:
            self.conn.execute("UPDATE executions SET status=?,result=?,updated_at=? WHERE workflow_id=?",
                              (result.status, result.model_dump_json(), now(), workflow_id))

    def start_attempt(self, action, operation):
        with self.lock, self.conn:
            cursor = self.conn.execute("INSERT INTO execution_attempts(action_id,workflow_id,operation,started_at) VALUES(?,?,?,?)",
                                       (action.action_id, action.workflow_id, operation, now()))
            return cursor.lastrowid

    def finish_attempt(self, attempt_id, duration, status=None, failure=None):
        with self.lock, self.conn:
            self.conn.execute("""UPDATE execution_attempts SET finished_at=?,duration_ms=?,http_status=?,failure_category=?,retry_after=? WHERE id=?""",
                (now(), duration, status, failure.category if failure else None, failure.retry_after if failure else None, attempt_id))

    def attempts(self, workflow_id):
        with self.lock:
            return [dict(row) for row in self.conn.execute("SELECT * FROM execution_attempts WHERE workflow_id=? ORDER BY id", (workflow_id,))]

    def cooldown(self, destination):
        with self.lock:
            row = self.conn.execute("SELECT until_epoch FROM github_cooldowns WHERE destination=?", (destination,)).fetchone()
            return row[0] if row else 0.0

    def set_cooldown(self, destination, until_epoch):
        with self.lock, self.conn:
            self.conn.execute("INSERT INTO github_cooldowns VALUES(?,?) ON CONFLICT(destination) DO UPDATE SET until_epoch=max(until_epoch,excluded.until_epoch)",
                              (destination, until_epoch))

    def projection(self, workflow_id):
        # Independent WAL reader; never waits for graph/checkpointer ownership.
        with closing(sqlite3.connect(self.path, timeout=2)) as conn:
            row = conn.execute("SELECT payload FROM projections WHERE workflow_id=?", (workflow_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def patch_projection(self, workflow_id, update):
        with self.lock, self.conn:
            row = self.conn.execute("SELECT payload FROM projections WHERE workflow_id=?", (workflow_id,)).fetchone()
            state = json.loads(row[0]) if row else {}
            state.update(update)
            self.conn.execute("INSERT INTO projections VALUES(?,?) ON CONFLICT(workflow_id) DO UPDATE SET payload=excluded.payload", (workflow_id, json.dumps(state)))

    def job(self, workflow_id):
        with self.lock:
            row = self.conn.execute("SELECT * FROM jobs WHERE workflow_id=? ORDER BY rowid DESC LIMIT 1", (workflow_id,)).fetchone()
            return dict(row) if row else None

    def enqueue(self, workflow_id, kind, payload, reason=None, submission_key=None, initial=None, mode=None):
        from uuid import uuid4
        with self.lock, self.conn:
            if submission_key:
                old = self.conn.execute("SELECT * FROM jobs WHERE submission_key=?", (submission_key,)).fetchone()
                if old:
                    if old['payload'] != json.dumps(payload, sort_keys=True):
                        raise ValueError("Submission key already used for a different incident")
                    return dict(old)
            if initial is not None:
                self.conn.execute("INSERT INTO workflows(id,mode,created_at) VALUES(?,?,?)", (workflow_id, mode, now()))
                self.conn.execute("INSERT INTO projections VALUES(?,?)", (workflow_id, json.dumps(initial)))
            retries = self.conn.execute("SELECT count(*) FROM jobs WHERE workflow_id=? AND kind='retry'", (workflow_id,)).fetchone()[0]
            identifier = str(uuid4())
            self.conn.execute("INSERT INTO jobs(id,workflow_id,kind,status,payload,created_at,updated_at,retries,reason,submission_key) VALUES(?,?,?,'queued',?,?,?,?,?,?)", (identifier, workflow_id, kind, json.dumps(payload, sort_keys=True), now(), now(), retries + int(kind=='retry'), reason, submission_key))
            return dict(self.conn.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone())

    def claim(self):
        with self.lock, self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
            if row:
                self.conn.execute("UPDATE jobs SET status='running',updated_at=? WHERE id=? AND status='queued'", (now(),row['id']))
                return dict(row)

    def set_job(self, identifier, status, failure=None):
        with self.lock, self.conn:
            self.conn.execute("UPDATE jobs SET status=?,failure=?,updated_at=? WHERE id=?", (status, failure, now(), identifier))

    def interrupted_jobs(self):
        with self.lock:
            return [dict(r) for r in self.conn.execute("SELECT * FROM jobs WHERE status='running'")]

    def progress_events(self, workflow_id, after=0, limit=200):
        with closing(sqlite3.connect(self.path, timeout=2)) as conn:
            rows=conn.execute("SELECT id,payload FROM events WHERE workflow_id=? AND id>? ORDER BY id LIMIT ?", (workflow_id,after,limit)).fetchall()
        return [dict(json.loads(payload),event_id=identifier) for identifier,payload in rows]

    def revoke_pending_authorization(self,workflow_id):
        with self.lock,self.conn:
            if self.execution(workflow_id):raise ValueError('Cannot revise an existing execution')
            self.conn.execute('DELETE FROM execution_authorizations WHERE workflow_id=?',(workflow_id,))

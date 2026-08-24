from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryValidationError(ValueError):
    """Raised when memory record validation fails."""


VALID_SCOPES = {"user", "project", "session"}
VALID_SOURCES = {"user", "agent", "system", "workspace", "import"}


def validate_memory_record(
    key: str,
    value: str,
    category: str = "general",
    source: str = "user",
    importance: float = 0.5,
    confidence: float = 1.0,
    scope: str = "user",
) -> dict[str, Any]:
    from .events import contains_secret, sanitize_secret_content

    clean_key = (key or "").strip().lower()
    if not clean_key:
        raise MemoryValidationError("Memory key cannot be empty")
    if len(clean_key) > 120:
        raise MemoryValidationError("Memory key exceeds maximum length (120 chars)")

    clean_val = (value or "").strip()
    if not clean_val:
        raise MemoryValidationError("Memory content/value cannot be empty")
    if len(clean_val) > 4000:
        raise MemoryValidationError("Memory content exceeds maximum length (4000 chars)")

    # Secret prevention invariant
    if contains_secret(clean_key) or contains_secret(clean_val):
        raise MemoryValidationError("Cannot persist memory containing sensitive secrets, credentials, or API keys")

    clean_val = sanitize_secret_content(clean_val)
    clean_cat = (category or "general").strip().lower() or "general"
    clean_source = (source or "user").strip().lower() or "user"
    if clean_source not in VALID_SOURCES:
        clean_source = "user"

    clean_scope = (scope or "user").strip().lower() or "user"
    if clean_scope not in VALID_SCOPES:
        raise MemoryValidationError(f"Invalid scope '{clean_scope}'. Must be one of: {', '.join(sorted(VALID_SCOPES))}")

    try:
        imp = float(importance)
        imp = max(0.0, min(1.0, imp))
    except (TypeError, ValueError):
        imp = 0.5

    try:
        conf = float(confidence)
        conf = max(0.0, min(1.0, conf))
    except (TypeError, ValueError):
        conf = 1.0

    return {
        "key": clean_key,
        "value": clean_val,
        "category": clean_cat,
        "source": clean_source,
        "importance": round(imp, 2),
        "confidence": round(conf, 2),
        "scope": clean_scope,
    }


class MemoryStore:
    """SQLite-backed conversation history and long-term facts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    meta TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id)
                );
                CREATE TABLE IF NOT EXISTS facts (
                    id TEXT PRIMARY KEY,
                    key TEXT NOT NULL UNIQUE,
                    value TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activity (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS executions (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    intent TEXT NOT NULL,
                    plan TEXT NOT NULL,
                    steps TEXT NOT NULL,
                    pending TEXT,
                    resume TEXT,
                    reply TEXT NOT NULL,
                    run_state TEXT NOT NULL DEFAULT 'queued',
                    run_seq INTEGER,
                    operator_state TEXT NOT NULL DEFAULT 'IDLE',
                    operator_meta TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            fact_cols = {row[1] for row in conn.execute("PRAGMA table_info(facts)")}
            if "category" not in fact_cols:
                conn.execute("ALTER TABLE facts ADD COLUMN category TEXT NOT NULL DEFAULT 'general'")
            if "source" not in fact_cols:
                conn.execute("ALTER TABLE facts ADD COLUMN source TEXT NOT NULL DEFAULT 'user'")
            if "importance" not in fact_cols:
                conn.execute("ALTER TABLE facts ADD COLUMN importance REAL NOT NULL DEFAULT 0.5")
            if "confidence" not in fact_cols:
                conn.execute("ALTER TABLE facts ADD COLUMN confidence REAL NOT NULL DEFAULT 1.0")
            if "scope" not in fact_cols:
                conn.execute("ALTER TABLE facts ADD COLUMN scope TEXT NOT NULL DEFAULT 'user'")
            task_cols = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
            if "priority" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN priority TEXT NOT NULL DEFAULT 'normal'")
            exec_cols = {row[1] for row in conn.execute("PRAGMA table_info(executions)")}
            if "run_state" not in exec_cols:
                conn.execute("ALTER TABLE executions ADD COLUMN run_state TEXT NOT NULL DEFAULT 'queued'")
            if "run_seq" not in exec_cols:
                conn.execute("ALTER TABLE executions ADD COLUMN run_seq INTEGER")
            if "operator_state" not in exec_cols:
                conn.execute("ALTER TABLE executions ADD COLUMN operator_state TEXT NOT NULL DEFAULT 'IDLE'")
            if "operator_meta" not in exec_cols:
                conn.execute("ALTER TABLE executions ADD COLUMN operator_meta TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS execution_events (
                    event_id TEXT PRIMARY KEY,
                    execution_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    ts REAL NOT NULL,
                    event_type TEXT NOT NULL,
                    run_state TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE (execution_id, seq)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_execution_events_execution_seq "
                "ON execution_events(execution_id, seq)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_execution_events_ts ON execution_events(ts)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_execution_events_execution_ts "
                "ON execution_events(execution_id, ts)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    status TEXT NOT NULL,
                    session_id TEXT,
                    execution_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def create_session(self, title: str = "New session", session_id: str | None = None) -> dict[str, Any]:
        session_id = session_id or str(uuid.uuid4())
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (session_id, title, now, now),
            )
            conn.commit()
        return {"id": session_id, "title": title, "created_at": now, "updated_at": now}

    def rename_session(self, session_id: str, title: str) -> dict[str, Any] | None:
        clean = (title or "").strip()[:72]
        if not clean:
            return None
        now = _utc_now()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not row:
                return None
            conn.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", (clean, now, session_id))
            conn.commit()
        return self.get_session(session_id)

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.id, s.title, s.created_at, s.updated_at
                FROM sessions s
                WHERE EXISTS (
                    SELECT 1 FROM messages m WHERE m.session_id = s.id
                )
                ORDER BY s.updated_at DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_or_create_session(self, session_id: str | None) -> dict[str, Any]:
        if not session_id:
            return self.create_session()
        existing = self.get_session(session_id)
        if existing:
            return existing
        return self.create_session(session_id=session_id)

    def delete_session(self, session_id: str) -> bool:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.commit()
            return cursor.rowcount > 0

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        message_id = str(uuid.uuid4())
        now = _utc_now()
        payload = json.dumps(meta or {})
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (id, session_id, role, content, meta, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (message_id, session_id, role, content, payload, now),
            )
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
            if role == "user":
                title = content.strip().splitlines()[0][:72] or "New session"
                conn.execute(
                    "UPDATE sessions SET title = ? WHERE id = ? AND (title = 'New session' OR title = '')",
                    (title, session_id),
                )
            conn.commit()
        return {
            "id": message_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "meta": meta or {},
            "created_at": now,
        }

    def get_messages(self, session_id: str, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, role, content, meta, created_at
                FROM (
                    SELECT id, session_id, role, content, meta, created_at
                    FROM messages
                    WHERE session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                )
                ORDER BY created_at ASC
                """,
                (session_id, limit),
            ).fetchall()
        messages = []
        for row in rows:
            item = dict(row)
            try:
                item["meta"] = json.loads(item["meta"] or "{}")
            except json.JSONDecodeError:
                item["meta"] = {}
            messages.append(item)
        return messages

    def remember(
        self,
        key: str,
        value: str,
        category: str = "general",
        source: str = "user",
        importance: float = 0.5,
        confidence: float = 1.0,
        scope: str = "user",
    ) -> dict[str, Any]:
        valid = validate_memory_record(
            key=key,
            value=value,
            category=category,
            source=source,
            importance=importance,
            confidence=confidence,
            scope=scope,
        )
        key = valid["key"]
        value = valid["value"]
        category = valid["category"]
        source = valid["source"]
        importance = valid["importance"]
        confidence = valid["confidence"]
        scope = valid["scope"]

        now = _utc_now()
        fact_id = str(uuid.uuid4())
        created_at = now
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT id, created_at FROM facts WHERE key = ?", (key,)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE facts SET
                        value = ?, category = ?, source = ?, importance = ?, confidence = ?, scope = ?, updated_at = ?
                    WHERE key = ?
                    """,
                    (value, category, source, importance, confidence, scope, now, key),
                )
                fact_id = existing["id"]
                created_at = existing["created_at"]
            else:
                conn.execute(
                    """
                    INSERT INTO facts (id, key, value, category, source, importance, confidence, scope, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (fact_id, key, value, category, source, importance, confidence, scope, now, now),
                )
            conn.commit()
        return {
            "id": fact_id,
            "key": key,
            "value": value,
            "category": category,
            "source": source,
            "importance": importance,
            "confidence": confidence,
            "scope": scope,
            "created_at": created_at,
            "updated_at": now,
        }

    def recall(self, key: str) -> dict[str, Any] | None:
        key = key.strip().lower()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, key, value,
                       COALESCE(category, 'general') AS category,
                       COALESCE(source, 'user') AS source,
                       COALESCE(importance, 0.5) AS importance,
                       COALESCE(confidence, 1.0) AS confidence,
                       COALESCE(scope, 'user') AS scope,
                       created_at, updated_at
                FROM facts WHERE key = ?
                """,
                (key,),
            ).fetchone()
        return dict(row) if row else None

    def search_facts(
        self,
        query: str = "",
        scope: str | None = None,
        category: str | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        query = query.strip().lower()
        like = f"%{query}%"
        conditions: list[str] = []
        params: list[Any] = []

        if query:
            conditions.append("(key LIKE ? OR value LIKE ? OR COALESCE(category, 'general') LIKE ?)")
            params.extend([like, like, like])
        if scope:
            conditions.append("COALESCE(scope, 'user') = ?")
            params.append(scope.strip().lower())
        if category:
            conditions.append("COALESCE(category, 'general') = ?")
            params.append(category.strip().lower())

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT id, key, value,
                   COALESCE(category, 'general') AS category,
                   COALESCE(source, 'user') AS source,
                   COALESCE(importance, 0.5) AS importance,
                   COALESCE(confidence, 1.0) AS confidence,
                   COALESCE(scope, 'user') AS scope,
                   created_at, updated_at
            FROM facts
            {where_clause}
            ORDER BY updated_at DESC
            LIMIT ?
        """
        params.append(limit)

        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def delete_fact(self, key: str) -> bool:
        key = key.strip().lower()
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM facts WHERE key = ?", (key,))
            conn.commit()
            return cursor.rowcount > 0

    def clear_facts(self) -> int:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM facts")
            conn.commit()
            return cursor.rowcount

    def add_task(self, title: str, notes: str = "", status: str = "open", priority: str = "normal") -> dict[str, Any]:
        task_id = str(uuid.uuid4())
        now = _utc_now()
        priority = (priority or "normal").strip().lower() or "normal"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (id, title, status, notes, priority, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, title.strip(), status, notes.strip(), priority, now, now),
            )
            conn.commit()
        return {
            "id": task_id,
            "title": title.strip(),
            "status": status,
            "notes": notes.strip(),
            "priority": priority,
            "created_at": now,
            "updated_at": now,
        }

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, status, notes, COALESCE(priority, 'normal') AS priority, created_at, updated_at
                FROM tasks ORDER BY updated_at DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def update_task(
        self,
        task_id: str,
        status: str | None = None,
        notes: str | None = None,
        priority: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, title, status, notes, COALESCE(priority, 'normal') AS priority, created_at, updated_at
                FROM tasks WHERE id = ?
                """,
                (task_id,),
            ).fetchone()
            if not row:
                return None
            current = dict(row)
            next_status = status or current["status"]
            next_notes = current["notes"] if notes is None else notes
            next_priority = priority or current.get("priority") or "normal"
            now = _utc_now()
            conn.execute(
                "UPDATE tasks SET status = ?, notes = ?, priority = ?, updated_at = ? WHERE id = ?",
                (next_status, next_notes, next_priority, now, task_id),
            )
            conn.commit()
            current["status"] = next_status
            current["notes"] = next_notes
            current["priority"] = next_priority
            current["updated_at"] = now
            return current

    def delete_task(self, task_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            conn.commit()
            return cursor.rowcount > 0

    def log_activity(self, kind: str, title: str, detail: str = "", ok: bool = True) -> dict[str, Any]:
        item_id = str(uuid.uuid4())
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO activity (id, kind, title, detail, ok, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (item_id, kind, title, detail, 1 if ok else 0, now),
            )
            rows = conn.execute("SELECT id FROM activity ORDER BY created_at DESC").fetchall()
            extra = [row["id"] for row in rows[200:]]
            for extra_id in extra:
                conn.execute("DELETE FROM activity WHERE id = ?", (extra_id,))
            conn.commit()
        return {"id": item_id, "kind": kind, "title": title, "detail": detail, "ok": ok, "created_at": now}

    def list_activity(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, kind, title, detail, ok, created_at FROM activity ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["ok"] = bool(item["ok"])
            items.append(item)
        return items

    def save_execution(self, payload: dict[str, Any]) -> dict[str, Any]:
        from .operator import operator_state_for
        from .runs import run_state_for

        now = _utc_now()
        status = payload.get("status") or "queued"
        operator_meta = payload.get("operator") or payload.get("operator_meta") or {}
        if isinstance(operator_meta, str):
            try:
                operator_meta = json.loads(operator_meta)
            except json.JSONDecodeError:
                operator_meta = {}
        item = {
            "id": payload.get("id") or str(uuid.uuid4()),
            "session_id": payload["session_id"],
            "status": status,
            "run_state": payload.get("run_state") or run_state_for(status),
            "operator_state": payload.get("operator_state") or operator_state_for(status),
            "operator": operator_meta,
            "intent": payload.get("intent") or "",
            "plan": payload.get("plan") or [],
            "steps": payload.get("steps") or [],
            "pending": payload.get("pending"),
            "resume": payload.get("resume"),
            "reply": payload.get("reply") or "",
            "created_at": payload.get("created_at") or now,
            "updated_at": now,
            "run_seq": payload.get("run_seq"),
        }
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT run_seq FROM executions WHERE id = ?", (item["id"],)).fetchone()
            if existing:
                item["run_seq"] = existing["run_seq"] if item["run_seq"] is None else item["run_seq"]
            else:
                row = conn.execute("SELECT COALESCE(MAX(run_seq), 1000) FROM executions").fetchone()
                item["run_seq"] = int(row[0] or 1000) + 1
            conn.execute(
                """
                INSERT INTO executions (id, session_id, status, intent, plan, steps, pending, resume, reply, run_state, run_seq, operator_state, operator_meta, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status, intent=excluded.intent, plan=excluded.plan, steps=excluded.steps,
                    pending=excluded.pending, resume=excluded.resume, reply=excluded.reply,
                    run_state=excluded.run_state, operator_state=excluded.operator_state,
                    operator_meta=excluded.operator_meta, updated_at=excluded.updated_at
                """,
                (
                    item["id"],
                    item["session_id"],
                    item["status"],
                    item["intent"],
                    json.dumps(item["plan"]),
                    json.dumps(item["steps"]),
                    json.dumps(item["pending"]) if item["pending"] is not None else None,
                    json.dumps(item["resume"]) if item["resume"] is not None else None,
                    item["reply"],
                    item["run_state"],
                    item["run_seq"],
                    item["operator_state"],
                    json.dumps(item["operator"]) if item["operator"] else None,
                    item["created_at"],
                    item["updated_at"],
                ),
            )
            conn.commit()
        return item

    def list_pending_approvals(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, status, operator_state, intent, pending, run_seq, created_at, updated_at
                FROM executions
                WHERE status = 'awaiting_approval'
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (max(1, min(limit, 100)),),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            pending = json.loads(item["pending"]) if item.get("pending") else None
            tool = (pending or {}).get("name")
            arguments = (pending or {}).get("arguments") or {}
            item["pending"] = {
                "name": tool,
                "path": arguments.get("path"),
            }
            item["tool"] = tool
            items.append(item)
        return items

    def operator_presence(self) -> dict[str, Any]:
        from .operator import operator_state_for
        from .runs import ACTIVE_STATUSES

        pending = self.list_pending_approvals(limit=1)
        chosen = None
        if pending:
            chosen = self.get_execution(pending[0]["id"])
        if not chosen:
            with self._lock, self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM executions
                    WHERE status IN ('queued', 'planning', 'executing', 'verifying', 'cancelling')
                    ORDER BY updated_at DESC LIMIT 1
                    """
                ).fetchone()
            if row:
                chosen = self._row_to_execution(row)
        if not chosen:
            with self._lock, self._connect() as conn:
                row = conn.execute("SELECT * FROM executions ORDER BY updated_at DESC LIMIT 1").fetchone()
            if row:
                chosen = self._row_to_execution(row)
        if not chosen:
            return {
                "operator_state": "IDLE",
                "execution_id": None,
                "intent": "",
                "goal": "",
                "risk_level": "",
                "approval_required": False,
                "pending_approvals": 0,
                "active": False,
            }
        operator = chosen.get("operator") or {}
        pending_count = len(self.list_pending_approvals(limit=100))
        return {
            "operator_state": chosen.get("operator_state") or operator_state_for(chosen.get("status") or "queued"),
            "execution_id": chosen.get("id"),
            "run_seq": chosen.get("run_seq"),
            "intent": chosen.get("intent") or "",
            "goal": operator.get("goal") or chosen.get("intent") or "",
            "risk_level": operator.get("risk_level") or "",
            "approval_required": chosen.get("status") == "awaiting_approval" or bool(operator.get("approval_required")),
            "pending_approvals": pending_count,
            "active": chosen.get("status") in ACTIVE_STATUSES,
            "status": chosen.get("status"),
        }

    def save_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = _utc_now()
        item = {
            "id": payload.get("id") or str(uuid.uuid4()),
            "kind": (payload.get("kind") or "remind").strip().lower(),
            "title": (payload.get("title") or "Job").strip()[:240],
            "notes": (payload.get("notes") or "").strip()[:2000],
            "status": payload.get("status") or "recorded",
            "session_id": payload.get("session_id"),
            "execution_id": payload.get("execution_id"),
            "created_at": payload.get("created_at") or now,
            "updated_at": now,
        }
        if item["kind"] not in {"watch", "remind", "continue"}:
            item["kind"] = "remind"
        if item["status"] not in {"recorded", "waiting", "linked", "cancelled"}:
            item["status"] = "recorded"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, kind, title, notes, status, session_id, execution_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    kind=excluded.kind, title=excluded.title, notes=excluded.notes,
                    status=excluded.status, session_id=excluded.session_id,
                    execution_id=excluded.execution_id, updated_at=excluded.updated_at
                """,
                (
                    item["id"],
                    item["kind"],
                    item["title"],
                    item["notes"],
                    item["status"],
                    item["session_id"],
                    item["execution_id"],
                    item["created_at"],
                    item["updated_at"],
                ),
            )
            conn.commit()
        return item

    def list_jobs(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def memory_layers(self, session_id: str | None = None, workspace_files: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        session_items = []
        if session_id:
            for item in self.get_messages(session_id, limit=6):
                session_items.append(
                    {
                        "role": item.get("role"),
                        "content": (item.get("content") or "")[:160],
                    }
                )
        facts = self.search_facts("", limit=10)
        runs = self.list_executions(limit=6)
        files = [item for item in (workspace_files or []) if item.get("kind") == "file"][:16]
        return {
            "session": {"label": "SESSION", "count": len(session_items), "items": session_items},
            "persistent": {
                "label": "PERSISTENT",
                "count": len(facts),
                "items": [
                    {
                        "id": f.get("id"),
                        "key": f.get("key"),
                        "value": (f.get("value") or "")[:120],
                        "category": f.get("category"),
                        "source": f.get("source"),
                        "importance": f.get("importance"),
                        "confidence": f.get("confidence"),
                        "scope": f.get("scope"),
                    }
                    for f in facts
                ],
            },
            "runs": {
                "label": "RUNS",
                "count": len(runs),
                "items": [
                    {
                        "id": item.get("id"),
                        "run_seq": item.get("run_seq"),
                        "operator_state": item.get("operator_state"),
                        "intent": item.get("intent"),
                    }
                    for item in runs
                ],
            },
            "workspace": {
                "label": "WORKSPACE",
                "count": len(files),
                "items": [{"path": item.get("path"), "size": item.get("size")} for item in files],
            },
        }

    def list_executions(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT e.id, e.session_id, e.status, e.run_state, e.operator_state, e.intent, e.reply, e.run_seq,
                       e.created_at, e.updated_at,
                       (SELECT COUNT(*) FROM execution_events ev WHERE ev.execution_id = e.id) AS event_count
                FROM executions e
                ORDER BY e.updated_at DESC
                LIMIT ?
                """,
                (max(1, min(limit, 200)),),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["reply"] = (item.get("reply") or "")[:180]
            items.append(item)
        return items

    def append_event(self, execution_id: str, event: dict[str, Any]) -> dict[str, Any]:
        from .events import redact

        now = _utc_now()
        clean = redact(dict(event))
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM execution_events WHERE execution_id = ?",
                (execution_id,),
            ).fetchone()
            seq = int(row[0] or 0) + 1
            event_id = str(uuid.uuid4())
            stored = {
                **clean,
                "event_id": event_id,
                "execution_id": execution_id,
                "seq": seq,
                "ts": float(clean.get("ts") or time.time()),
                "type": clean.get("type") or "unknown",
            }
            if "run_state" not in stored or stored.get("run_state") is None:
                exec_row = conn.execute("SELECT run_state FROM executions WHERE id = ?", (execution_id,)).fetchone()
                if exec_row:
                    stored["run_state"] = exec_row["run_state"]
            conn.execute(
                """
                INSERT INTO execution_events (event_id, execution_id, seq, ts, event_type, run_state, payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    execution_id,
                    seq,
                    stored["ts"],
                    stored["type"],
                    stored.get("run_state"),
                    json.dumps(stored, default=str),
                    now,
                ),
            )
            conn.commit()
        return stored

    def list_events(self, execution_id: str, after: int = 0, limit: int | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT payload FROM execution_events
            WHERE execution_id = ? AND seq > ?
            ORDER BY seq ASC
        """
        params: list[Any] = [execution_id, max(0, after)]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, min(int(limit), 2000)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        events = []
        for row in rows:
            try:
                events.append(json.loads(row["payload"]))
            except json.JSONDecodeError:
                continue
        return events

    def get_execution(self, execution_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM executions WHERE id = ?", (execution_id,)).fetchone()
        return self._row_to_execution(row) if row else None

    def latest_execution(self, session_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM executions WHERE session_id = ? ORDER BY updated_at DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        return self._row_to_execution(row) if row else None

    def _row_to_execution(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["plan"] = json.loads(item["plan"] or "[]")
        item["steps"] = json.loads(item["steps"] or "[]")
        item["pending"] = json.loads(item["pending"]) if item.get("pending") else None
        item["resume"] = json.loads(item["resume"]) if item.get("resume") else None
        raw_operator = item.pop("operator_meta", None)
        if isinstance(raw_operator, str) and raw_operator:
            try:
                item["operator"] = json.loads(raw_operator)
            except json.JSONDecodeError:
                item["operator"] = {}
        elif isinstance(raw_operator, dict):
            item["operator"] = raw_operator
        else:
            item["operator"] = item.get("operator") or {}
        if not item.get("run_state"):
            from .runs import run_state_for

            item["run_state"] = run_state_for(item.get("status") or "queued")
        if not item.get("operator_state"):
            from .operator import operator_state_for

            item["operator_state"] = operator_state_for(item.get("status") or "queued")
        return item

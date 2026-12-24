"""Persistent dry-run queue; never executes platform actions.

Pending payloads contain sensitive message text in SQLite. The application must
obtain an explicit retention decision before enabling this component and place
the database in the AstrBot plugin data directory. SQLite may retain deleted
bytes in its database or journal; clearing a payload is not secure erasure.
Recovery requires exclusive ownership of the queue and stopped old workers.
"""

import base64
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .prompts import PROMPTS
from .violation_store import count_cumulative_mute, initialize_violation_store, revoke_violation, utc_microseconds

SYSTEM_PLATFORM = "__rule_sentinel_system__"
OVERFLOW_GROUP = "__ingress_overflow__"
MAX_AUDIT_DETAIL_CHARS = 100000
MAX_NOTIFICATION_SUMMARY_CHARS = 1000
AUDIT_DETAIL_VERSION = 1


def _stamp_detail(detail):
    """Add the audit schema version to JSON object details, within the size cap."""
    if not isinstance(detail, str) or not detail.lstrip().startswith("{"):
        return detail
    try:
        value = json.loads(detail)
    except (ValueError, TypeError, RecursionError):
        return detail
    if not isinstance(value, dict) or value.get("detail_version") == AUDIT_DETAIL_VERSION:
        return detail
    value["detail_version"] = AUDIT_DETAIL_VERSION
    try:
        stamped = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return detail
    return stamped if len(stamped) <= MAX_AUDIT_DETAIL_CHARS else detail


def _mark_truncated(detail, marker):
    """Mark JSON details when an enrichment was omitted to stay within the limit."""
    try:
        value = json.loads(detail)
    except (ValueError, TypeError, RecursionError):
        return detail
    if not isinstance(value, dict):
        return detail
    value["detail_truncated"] = marker
    try:
        marked = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return detail
    return marked if len(marked) <= MAX_AUDIT_DETAIL_CHARS else detail

SUMMARY_LIMIT = 5000


@dataclass(frozen=True)
class WorkItem:
    platform_id: str
    group_id: str
    message_id: str
    payload: dict
    lease: str


class DryRunQueue:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.event_sink = None

    def _publish(self, key, event_id):
        if self.event_sink is not None:
            self.event_sink(*key, event_id)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def initialize(self):
        db = self._connect()
        try:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS dry_run_queue (
                    id INTEGER PRIMARY KEY,
                    platform_id TEXT NOT NULL, group_id TEXT NOT NULL,
                    message_id TEXT NOT NULL, payload TEXT,
                    state TEXT NOT NULL, lease TEXT, admitted_at_us INTEGER,
                    UNIQUE(platform_id, group_id, message_id)
                );
                CREATE INDEX IF NOT EXISTS dry_run_queue_group_state
                    ON dry_run_queue(platform_id, group_id, state, id);
                CREATE TABLE IF NOT EXISTS dry_run_events (
                    id INTEGER PRIMARY KEY,
                    platform_id TEXT NOT NULL, group_id TEXT NOT NULL,
                    message_id TEXT NOT NULL, status TEXT NOT NULL,
                    detail TEXT NOT NULL, attempt_id TEXT,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE INDEX IF NOT EXISTS dry_run_events_group_message_id
                    ON dry_run_events(platform_id, group_id, message_id, id);
                CREATE INDEX IF NOT EXISTS dry_run_events_created_at ON dry_run_events(created_at);
                CREATE TABLE IF NOT EXISTS execution_intents (
                    id INTEGER PRIMARY KEY, source_event_id INTEGER NOT NULL UNIQUE,
                    source_attempt_id TEXT NOT NULL, platform_id TEXT NOT NULL, group_id TEXT NOT NULL,
                    message_id TEXT NOT NULL, rule_id TEXT NOT NULL, rule_version INTEGER NOT NULL,
                    action TEXT NOT NULL, target_sender_id TEXT NOT NULL, mode TEXT NOT NULL,
                    duration_seconds INTEGER, expires_at TEXT, status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0, platform_code TEXT, trace_id TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS execution_attempts (
                    id INTEGER PRIMARY KEY, intent_id INTEGER NOT NULL, attempt INTEGER NOT NULL,
                    status TEXT NOT NULL, expires_at TEXT NOT NULL, platform_code TEXT, trace_id TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    UNIQUE(intent_id, attempt)
                );
                CREATE TABLE IF NOT EXISTS protected_target_notices (
                    intent_id INTEGER PRIMARY KEY, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    template TEXT NOT NULL, quote INTEGER NOT NULL,
                    sent_quoted INTEGER, sent_passive INTEGER, send_method TEXT, downgraded INTEGER NOT NULL DEFAULT 0, downgrade_reason TEXT,
                    platform_code TEXT, reason_code TEXT, trace_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS protected_target_notice_attempts (
                    intent_id INTEGER NOT NULL, attempt INTEGER NOT NULL, status TEXT NOT NULL,
                    sent_quoted INTEGER NOT NULL, sent_passive INTEGER NOT NULL, send_method TEXT NOT NULL, downgraded INTEGER NOT NULL DEFAULT 0, downgrade_reason TEXT,
                    platform_code TEXT, reason_code TEXT, trace_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(intent_id, attempt)
                );
                CREATE TABLE IF NOT EXISTS dashboard_ui_state (
                    username TEXT PRIMARY KEY, platform_id TEXT NOT NULL, group_id TEXT NOT NULL,
                    active_tab TEXT NOT NULL DEFAULT 'status'
                );
                CREATE TABLE IF NOT EXISTS review_closures (
                    id INTEGER PRIMARY KEY,
                    target TEXT NOT NULL CHECK(target IN ('intent', 'event')),
                    ref_id INTEGER NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('dismissed', 'checked', 'applied')),
                    closed_by TEXT NOT NULL, closed_at TEXT NOT NULL, rule_id TEXT,
                    UNIQUE(target, ref_id)
                );
                CREATE TABLE IF NOT EXISTS dashboard_overview_layout (
                    username TEXT PRIMARY KEY, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dashboard_quick_start (
                    id INTEGER PRIMARY KEY CHECK(id = 1)
                );
                CREATE TABLE IF NOT EXISTS dashboard_group_names (
                    platform_id TEXT NOT NULL, group_id TEXT NOT NULL,
                    alias TEXT NOT NULL DEFAULT '', platform_name TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(platform_id, group_id)
                );
                CREATE TABLE IF NOT EXISTS message_contents (
                    platform_id TEXT NOT NULL, group_id TEXT NOT NULL, message_id TEXT NOT NULL,
                    content TEXT NOT NULL, sender_display_name TEXT,
                    stored_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    PRIMARY KEY(platform_id, group_id, message_id)
                );
                CREATE INDEX IF NOT EXISTS message_contents_stored_at ON message_contents(stored_at);
                CREATE TABLE IF NOT EXISTS message_previews (
                    platform_id TEXT NOT NULL, group_id TEXT NOT NULL, message_id TEXT NOT NULL,
                    image_index INTEGER NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL,
                    stored_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    PRIMARY KEY(platform_id, group_id, message_id, image_index)
                );
                CREATE INDEX IF NOT EXISTS message_previews_stored_at ON message_previews(stored_at);
                CREATE TABLE IF NOT EXISTS notification_events (
                    id INTEGER PRIMARY KEY, code TEXT NOT NULL, status TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE INDEX IF NOT EXISTS notification_events_created_at ON notification_events(created_at);
            """)
            # Serialize schema migrations across processes.
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(message_contents)")}
            if "sender_display_name" not in columns:
                db.execute("ALTER TABLE message_contents ADD COLUMN sender_display_name TEXT")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(dry_run_queue)")}
            if "admitted_at_us" not in columns:
                # Do not assign new admission times to pre-upgrade messages.
                db.execute("ALTER TABLE dry_run_queue ADD COLUMN admitted_at_us INTEGER")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(dashboard_ui_state)")}
            if "active_tab" not in columns:
                db.execute("ALTER TABLE dashboard_ui_state ADD COLUMN active_tab TEXT NOT NULL DEFAULT 'status'")
            # The records group filter is stored apart from the rules page group; empty means all groups.
            for column in ("records_platform_id", "records_group_id"):
                if column not in columns:
                    db.execute(f"ALTER TABLE dashboard_ui_state ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(dry_run_events)")}
            if "attempt_id" not in columns:
                db.execute("ALTER TABLE dry_run_events ADD COLUMN attempt_id TEXT")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(notification_events)")}
            if "summary" not in columns:
                # Pre-upgrade rows have no rendered text and stay empty rather
                # than being given a fabricated description.
                db.execute("ALTER TABLE notification_events ADD COLUMN summary TEXT NOT NULL DEFAULT ''")
            for table in ("execution_intents", "execution_attempts"):
                columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                if "reason_code" not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN reason_code TEXT")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(execution_intents)")}
            if "message_time" not in columns:
                db.execute("ALTER TABLE execution_intents ADD COLUMN message_time TEXT")
            if "action_index" not in columns:
                db.execute("""CREATE TABLE execution_intents_plan (
                    id INTEGER PRIMARY KEY, source_event_id INTEGER NOT NULL,
                    source_attempt_id TEXT NOT NULL, platform_id TEXT NOT NULL, group_id TEXT NOT NULL,
                    message_id TEXT NOT NULL, rule_id TEXT NOT NULL, rule_version INTEGER NOT NULL,
                    action TEXT NOT NULL, target_sender_id TEXT NOT NULL, mode TEXT NOT NULL,
                    duration_seconds INTEGER, expires_at TEXT, status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0, platform_code TEXT, trace_id TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, reason_code TEXT, message_time TEXT,
                    plan_id TEXT NOT NULL, action_index INTEGER NOT NULL CHECK(action_index >= 0),
                    UNIQUE(source_event_id, action_index), UNIQUE(plan_id, action_index)
                )""")
                db.execute("""INSERT INTO execution_intents_plan
                    SELECT id, source_event_id, source_attempt_id, platform_id, group_id,
                    message_id, rule_id, rule_version, action, target_sender_id, mode,
                    duration_seconds, expires_at, status, attempts, platform_code, trace_id,
                    created_at, updated_at, reason_code, message_time,
                    'event:' || source_event_id, 0 FROM execution_intents""")
                db.execute("DROP TABLE execution_intents")
                db.execute("ALTER TABLE execution_intents_plan RENAME TO execution_intents")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(execution_intents)")}
            if "mode_reason" not in columns:
                db.execute("ALTER TABLE execution_intents ADD COLUMN mode_reason TEXT")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(review_closures)")}
            if "rule_id" not in columns:
                # Rebuild to widen the kind check for human rule applications
                # and to name the applied rule on the closure.
                db.execute("""CREATE TABLE review_closures_applied (
                    id INTEGER PRIMARY KEY,
                    target TEXT NOT NULL CHECK(target IN ('intent', 'event')),
                    ref_id INTEGER NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('dismissed', 'checked', 'applied')),
                    closed_by TEXT NOT NULL, closed_at TEXT NOT NULL, rule_id TEXT,
                    UNIQUE(target, ref_id)
                )""")
                db.execute("""INSERT INTO review_closures_applied
                    (id, target, ref_id, kind, closed_by, closed_at, rule_id)
                    SELECT id, target, ref_id, kind, closed_by, closed_at, NULL FROM review_closures""")
                db.execute("DROP TABLE review_closures")
                db.execute("ALTER TABLE review_closures_applied RENAME TO review_closures")
            db.execute("CREATE INDEX IF NOT EXISTS execution_intents_pending_group "
                       "ON execution_intents(status, action, platform_id, group_id, id)")
            db.execute("CREATE INDEX IF NOT EXISTS execution_intents_chat_scope "
                       "ON execution_intents(platform_id, group_id, updated_at DESC, id DESC)")
            # Older pending cumulative actions promised that confirmation would only count.
            db.execute("""UPDATE execution_intents SET status='inactive', reason_code='cumulative_mute_held',
                updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE status='pending_confirm' AND reason_code='cumulative_on_confirmation'""")
            initialize_violation_store(db)
            db.commit()
        finally:
            db.close()

    def enqueue(self, *, platform_id: str, group_id: str, message_id: str,
                payload: dict, capacity: int) -> str:
        if any(not isinstance(x, str) or not x.strip() for x in (platform_id, group_id, message_id)):
            raise ValueError("missing message identity")
        if type(capacity) is not int or capacity <= 0 or not isinstance(payload, dict):
            raise ValueError("invalid capacity or payload")
        queued_payload = {key: value for key, value in payload.items()
                          if key not in ("original_text", "sender_display_name")}
        encoded = json.dumps(queued_payload, ensure_ascii=False, allow_nan=False)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            key = (platform_id, group_id, message_id)
            if db.execute("SELECT 1 FROM dry_run_queue WHERE platform_id=? AND group_id=? AND message_id=?", key).fetchone():
                db.commit()
                return "duplicate"
            count = db.execute("SELECT COUNT(*) FROM dry_run_queue WHERE platform_id=? AND group_id=? AND state IN ('pending', 'processing')", key[:2]).fetchone()[0]
            if count >= capacity:
                event = db.execute("INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail) VALUES (?, ?, ?, 'skipped', 'queue_full')", key)
                db.commit()
                self._publish(key, event.lastrowid)
                return "queue_full"
            db.execute("""INSERT INTO dry_run_queue
                (platform_id, group_id, message_id, payload, state, admitted_at_us)
                VALUES (?, ?, ?, ?, 'pending', ?)""",
                (*key, encoded, utc_microseconds(datetime.now(timezone.utc))))
            from .message_retention import stored_retention_days
            days = stored_retention_days(db)
            text = payload.get("original_text", payload.get("text"))
            images = payload.get("image_urls")
            if isinstance(text, str) and not text.strip() and isinstance(images, list) and images:
                # Keep a readable placeholder in the retained message text; the
                # image itself and any description are never stored.
                text = f"[图片 x{len(images)}]"
            if days and isinstance(text, str) and len(text) <= 65536:
                display_name = payload.get("sender_display_name")
                db.execute("""INSERT INTO message_contents
                    (platform_id, group_id, message_id, content, sender_display_name) VALUES (?, ?, ?, ?, ?)""",
                    (*key, text, display_name))
            db.commit()
            return "queued"
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def claim(self, platform_id: str, group_id: str) -> WorkItem | None:
        db = self._connect()
        events = []
        try:
            db.execute("BEGIN IMMEDIATE")
            key = (platform_id, group_id)
            if db.execute("SELECT 1 FROM dry_run_queue WHERE platform_id=? AND group_id=? AND state='processing'", key).fetchone():
                db.commit()
                return None
            while True:
                row = db.execute("SELECT * FROM dry_run_queue WHERE platform_id=? AND group_id=? AND state='pending' ORDER BY id LIMIT 1", key).fetchone()
                if row is None:
                    db.commit()
                    for event_key, event_id in events:
                        self._publish(event_key, event_id)
                    return None
                try:
                    payload = json.loads(row["payload"])
                except (TypeError, ValueError, UnicodeDecodeError, RecursionError):
                    payload = None
                if not isinstance(payload, dict):
                    # Quarantine malformed data atomically with its audit entry.
                    # Never copy the invalid payload or decoder error to audit.
                    db.execute("UPDATE dry_run_queue SET state='done', payload=NULL, lease=NULL WHERE id=?", (row["id"],))
                    event = db.execute("INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail) VALUES (?, ?, ?, 'failed', 'invalid_queue_payload')",
                               (row["platform_id"], row["group_id"], row["message_id"]))
                    events.append(((row["platform_id"], row["group_id"], row["message_id"]), event.lastrowid))
                    continue
                lease = uuid.uuid4().hex
                db.execute("UPDATE dry_run_queue SET state='processing', lease=? WHERE id=?", (lease, row["id"]))
                db.commit()
                for event_key, event_id in events:
                    self._publish(event_key, event_id)
                return WorkItem(row["platform_id"], row["group_id"], row["message_id"], payload, lease)
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def record_evaluation_start(self, item: WorkItem, detail: str) -> None:
        """Persist the exact rule snapshot before calling a decision provider."""
        if not isinstance(detail, str) or not detail.strip() or len(detail) > MAX_AUDIT_DETAIL_CHARS:
            raise ValueError("invalid evaluation snapshot")
        detail = _stamp_detail(detail)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            key = (item.platform_id, item.group_id, item.message_id)
            row = db.execute(
                "SELECT 1 FROM dry_run_queue WHERE platform_id=? AND group_id=? AND message_id=? AND state='processing' AND lease=?",
                (*key, item.lease),
            ).fetchone()
            if row is None:
                raise RuntimeError("queue lease lost before audit")
            event = db.execute(
                "INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail, attempt_id) VALUES (?, ?, ?, 'started', ?, ?)",
                (*key, detail, item.lease),
            )
            db.commit()
            self._publish(key, event.lastrowid)
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def return_unstarted(self, item: WorkItem) -> bool:
        """Release a claimed item before model work begins, preserving its order."""
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            result = db.execute(
                """UPDATE dry_run_queue SET state='pending', lease=NULL
                   WHERE platform_id=? AND group_id=? AND message_id=?
                     AND state='processing' AND lease=?""",
                (item.platform_id, item.group_id, item.message_id, item.lease),
            )
            db.commit()
            return result.rowcount == 1
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def finish(self, item: WorkItem, *, status: str, detail: str,
               rule_versions: tuple[tuple[str, int], ...] | None = None,
               settings_fingerprint: str | None = None) -> bool:
        """Append an audit event and clear the payload in one transaction."""
        if status not in {"proposed", "no_action", "rejected", "failed", "timed_out", "skipped", "review"}:
            raise ValueError("invalid dry-run status")
        if not isinstance(detail, str) or not detail.strip() or len(detail) > MAX_AUDIT_DETAIL_CHARS:
            raise ValueError("invalid audit detail")
        if settings_fingerprint is not None and (not isinstance(settings_fingerprint, str)
                                                 or len(settings_fingerprint) != 64):
            raise ValueError("invalid settings fingerprint")
        if rule_versions is not None:
            if (status not in ("proposed", "no_action") or not isinstance(rule_versions, tuple)
                    or not rule_versions or any(not isinstance(entry, tuple) or len(entry) != 2
                        or not isinstance(entry[0], str) or not entry[0].strip()
                        or type(entry[1]) is not int or entry[1] <= 0 for entry in rule_versions)
                    or len({entry[0] for entry in rule_versions}) != len(rule_versions)):
                raise ValueError("invalid rule version snapshot")
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            key = (item.platform_id, item.group_id, item.message_id)
            if status in ("failed", "timed_out"):
                started = db.execute("""SELECT detail FROM dry_run_events
                    WHERE platform_id=? AND group_id=? AND message_id=? AND attempt_id=? AND status='started'
                    ORDER BY id DESC LIMIT 1""", (*key, item.lease)).fetchone()
                if started:
                    try:
                        start_detail = json.loads(started["detail"])
                    except (ValueError, TypeError, RecursionError):
                        start_detail = None
                    if isinstance(start_detail, dict) and start_detail.get("prompt_language") in PROMPTS:
                        try:
                            terminal = json.loads(detail)
                        except (ValueError, TypeError, RecursionError):
                            terminal = None
                        if not isinstance(terminal, dict):
                            terminal = {"reason": detail}
                        terminal["prompt_language"] = start_detail["prompt_language"]
                        if "chat_context" in start_detail:
                            terminal["chat_context"] = start_detail["chat_context"]
                        try:
                            updated = json.dumps(terminal, ensure_ascii=False, allow_nan=False)
                        except (TypeError, ValueError, RecursionError):
                            updated = ""
                        if updated and len(updated) <= MAX_AUDIT_DETAIL_CHARS:
                            detail = updated
                        else:
                            detail = _mark_truncated(detail, "started_snapshot_omitted: prompt_language, chat_context")
            if rule_versions is not None:
                rows = db.execute("""SELECT r.rule_id, r.version FROM rule_versions r
                    WHERE r.platform_id=? AND r.group_id=? AND r.enabled=1 AND r.version=(
                        SELECT MAX(v.version) FROM rule_versions v
                        WHERE v.platform_id=r.platform_id AND v.group_id=r.group_id AND v.rule_id=r.rule_id)""",
                    key[:2]).fetchall()
                current = {row["rule_id"]: row["version"] for row in rows}
                if current != dict(rule_versions):
                    try:
                        previous = json.loads(detail)
                    except (ValueError, TypeError, RecursionError):
                        previous = None
                    review = {"review_reason": "rule_snapshot_changed_at_commit", "original_status": status}
                    if isinstance(previous, dict):
                        review["decision"] = previous
                    try:
                        detail = json.dumps(review, ensure_ascii=False, allow_nan=False)
                    except (ValueError, TypeError, RecursionError):
                        detail = json.dumps({"review_reason": "rule_snapshot_changed_at_commit",
                                             "original_status": status})
                    if len(detail) > MAX_AUDIT_DETAIL_CHARS:
                        detail = json.dumps({"review_reason": "rule_snapshot_changed_at_commit",
                                             "original_status": status,
                                             "detail_truncated": "decision_snapshot_omitted: decision"})
                    status = "review"
            if settings_fingerprint is not None and status in ("proposed", "no_action"):
                from .group_settings import decision_fingerprint
                try:
                    row = db.execute("SELECT payload FROM dashboard_settings WHERE id=1").fetchone()
                    current_settings = json.loads(row["payload"]) if row else None
                    current_fingerprint = decision_fingerprint(current_settings, *key[:2])
                except (ValueError, TypeError, KeyError, sqlite3.Error):
                    current_fingerprint = None
                if current_fingerprint != settings_fingerprint:
                    try:
                        previous = json.loads(detail)
                    except (ValueError, TypeError, RecursionError):
                        previous = None
                    review = {"review_reason": "group_settings_changed_at_commit", "original_status": status}
                    if isinstance(previous, dict):
                        review["decision"] = previous
                    detail = json.dumps(review, ensure_ascii=False, allow_nan=False)
                    if len(detail) > MAX_AUDIT_DETAIL_CHARS:
                        detail = json.dumps({"review_reason": "group_settings_changed_at_commit",
                                             "original_status": status,
                                             "detail_truncated": "decision_snapshot_omitted: decision"})
                    status = "review"
            source = db.execute("SELECT payload FROM dry_run_queue WHERE platform_id=? AND group_id=? AND message_id=? AND state='processing' AND lease=?", (*key, item.lease)).fetchone()
            result = db.execute("UPDATE dry_run_queue SET state='done', payload=NULL, lease=NULL WHERE platform_id=? AND group_id=? AND message_id=? AND state='processing' AND lease=?", (*key, item.lease))
            if result.rowcount != 1:
                db.rollback()
                return False
            detail = _stamp_detail(detail)
            event = db.execute("INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail, attempt_id) VALUES (?, ?, ?, ?, ?, ?)", (*key, status, detail, item.lease))
            if status == "proposed" and rule_versions is not None:
                self._record_execution_intent(db, item, source["payload"], event.lastrowid, detail)
            db.commit()
            self._publish(key, event.lastrowid)
            return True
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _record_execution_intent(db, item, payload, event_id, detail, action_index=0):
        """Create intents atomically with their validated audit event.

        One audit event may select several rules; each selected rule expands to
        its configured actions in rule order, then action order. The executor
        rechecks durable settings, rule, permissions and intent state before acting.
        """
        from .rule_store import RuleStore

        try:
            snapshot = json.loads(payload)
            decoded = json.loads(detail)
            proposals = decoded.get("proposals")
            if proposals is None:
                proposals = [decoded["proposal"]]
            if not isinstance(proposals, list) or not proposals:
                raise ValueError("invalid proposals")
            peer_tie = decoded.get("peer_tie") is True
            sender = snapshot["sender_id"]
            if not isinstance(sender, str) or not sender.strip():
                raise ValueError("sender mismatch")
            seen = set()
            for proposal in proposals:
                if proposal["target_sender_id"] != sender:
                    raise ValueError("sender mismatch")
                rule_id, version = proposal["rule_id"], proposal["rule_version"]
                if (not isinstance(rule_id, str) or not rule_id.strip() or type(version) is not int
                        or version <= 0 or rule_id in seen):
                    raise ValueError("invalid rule identity")
                seen.add(rule_id)
                row = db.execute("SELECT * FROM rule_versions WHERE platform_id=? AND group_id=? AND rule_id=? ORDER BY version DESC LIMIT 1",
                                 (item.platform_id, item.group_id, rule_id)).fetchone()
                rule = RuleStore._decode(row) if row is not None else None
                if rule is None or rule.version != version or not rule.enabled:
                    raise ValueError("invalid action rule")
                if "action" not in proposal:
                    for entry in rule.actions:
                        action_proposal = {**proposal, "action": entry["type"]}
                        if entry["type"] != "mute":
                            action_proposal["duration_seconds"] = None
                        DryRunQueue._record_action_intent(db, item, snapshot, event_id, action_proposal, rule,
                                                          action_index, peer_tie)
                        action_index += 1
                else:
                    DryRunQueue._record_action_intent(db, item, snapshot, event_id, proposal, rule,
                                                      action_index, peer_tie)
                    action_index += 1
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError("invalid execution intent") from error

    @staticmethod
    def _record_action_intent(db, item, snapshot, event_id, proposal, rule, action_index, peer_tie,
                              manual=False):
        from .mute_validation import revalidate_mute
        from .recall_validation import revalidate_recall
        from .group_settings import execution_allowed, resolve_group_settings
        from .action_config import resolve_final_mode

        action, version, rule_id, sender = proposal["action"], rule.version, rule.rule_id, proposal["target_sender_id"]
        if action not in ("mute", "reply", "recall"):
            raise ValueError("invalid action rule")
        selected = next((entry for entry in rule.actions if entry["type"] == action), None)
        if selected is None:
            raise ValueError("action not allowed")
        has_settings = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dashboard_settings'").fetchone()
        stored_settings = db.execute("SELECT payload FROM dashboard_settings WHERE id=1").fetchone() if has_settings else None
        settings = json.loads(stored_settings["payload"]) if stored_settings else {}
        execution_enabled = execution_allowed(settings, item.platform_id, item.group_id)
        default_action_mode = settings.get("default_action_mode")
        if manual:
            # A human decision is its own confirmation; it is always the
            # stricter manual mode and never reviewed twice for a tie.
            actual_mode, mode_reason = "confirm", "review"
        else:
            actual_mode, mode_reason = resolve_final_mode(rule.execution_mode, default_action_mode, peer_tie=peer_tie)
        limit = settings.get("max_duration_seconds", 2592000)
        now = datetime.now(timezone.utc)
        duration = proposal.get("duration_seconds")
        message_time = None
        try:
            parsed_time = datetime.fromisoformat(snapshot["message_time"])
            if parsed_time.tzinfo is None or parsed_time > now:
                raise ValueError("invalid message timestamp")
            message_time = parsed_time.astimezone(timezone.utc).isoformat(timespec="milliseconds")
        except (KeyError, TypeError, ValueError, OverflowError):
            pass
        expires = None
        intent = {"platform_id": item.platform_id, "group_id": item.group_id, "message_id": item.message_id, "rule_id": rule_id,
                   "rule_version": version, "action": action, "target_sender_id": sender,
                   "duration_seconds": duration, "mode": actual_mode, "source_event_id": event_id}
        state = ("pending_auto" if actual_mode == "auto" else "pending_confirm") if execution_enabled else "inactive"
        reason = None
        if action == "mute" and selected["duration_mode"] == "cumulative":
            if duration is not None:
                raise ValueError("cumulative mute does not accept a proposed duration")
            if state == "pending_confirm":
                reason = "cumulative_mute_on_confirmation"
            else:
                group = resolve_group_settings(settings, item.platform_id, item.group_id)
                count = count_cumulative_mute(db, intent, rule, selected, group, now)
                if count is not None:
                    duration = count.duration_seconds
                if execution_enabled:
                    intent["duration_seconds"] = duration
                    if count is None:
                        state, reason = "review", "cumulative_not_counted"
                    else:
                        check = revalidate_mute(intent, rule=rule, max_duration_seconds=limit,
                                                default_action_mode=default_action_mode, cumulative_duration=count.duration_seconds)
                        if check.allowed:
                            expires = (now + timedelta(seconds=duration)).isoformat(timespec="milliseconds")
                        else:
                            state, reason = "review", check.reason
        elif action == "mute":
            if not revalidate_mute(intent, rule=rule, max_duration_seconds=limit, default_action_mode=default_action_mode).allowed:
                raise ValueError("invalid mute")
            expires = (now + timedelta(seconds=duration)).isoformat(timespec="seconds")
        elif action == "recall":
            if not revalidate_recall(intent, rule=rule, default_action_mode=default_action_mode).allowed:
                raise ValueError("invalid recall")
            duration = None
        else:
            duration = None
        timestamp = now.isoformat(timespec="milliseconds")
        db.execute("""INSERT INTO execution_intents
            (source_event_id, source_attempt_id, platform_id, group_id, message_id, rule_id, rule_version,
             action, target_sender_id, mode, duration_seconds, expires_at, status, created_at, updated_at, message_time, reason_code,
             plan_id, action_index, mode_reason)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (event_id, item.lease, item.platform_id, item.group_id, item.message_id, rule_id, version,
             action, sender, actual_mode, duration, expires,
             state, timestamp, timestamp, message_time, reason,
             f"event:{event_id}", action_index, mode_reason))

    def recover_after_exclusive_start(self) -> int:
        """Reset dry-run work after all previous workers have stopped."""
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            result = db.execute("UPDATE dry_run_queue SET state='pending', lease=NULL WHERE state='processing'")
            db.commit()
            return result.rowcount
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def record_skip(self, *, platform_id: str, group_id: str, message_id: str, reason: str) -> None:
        """Record a skip without storing message contents."""
        if any(not isinstance(x, str) or not x.strip() for x in (platform_id, group_id, message_id, reason)):
            raise ValueError("invalid skip metadata")
        if len(reason) > 200:
            raise ValueError("invalid skip reason")
        db = self._connect()
        try:
            event = db.execute("INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail) VALUES (?, ?, ?, 'skipped', ?)",
                       (platform_id, group_id, message_id, reason))
            db.commit()
            self._publish((platform_id, group_id, message_id), event.lastrowid)
        finally:
            db.close()

    def pending_auto_intent(self, item):
        db = self._connect()
        try:
            row = db.execute("""SELECT id FROM execution_intents WHERE platform_id=? AND group_id=?
                AND message_id=? AND source_attempt_id=? AND status='pending_auto' ORDER BY action_index LIMIT 1""",
                (item.platform_id, item.group_id, item.message_id, item.lease)).fetchone()
            return row["id"] if row else None
        finally:
            db.close()

    def publish_intent(self, intent_id):
        db = self._connect()
        try:
            row = db.execute("SELECT platform_id, group_id, message_id, source_event_id FROM execution_intents WHERE id=?", (intent_id,)).fetchone()
            if row:
                self._publish((row["platform_id"], row["group_id"], row["message_id"]), row["source_event_id"])
        finally:
            db.close()

    @staticmethod
    def _execution_details(db, row):
        result = dict(row)
        result["history"] = [dict(attempt) for attempt in db.execute("""SELECT attempt, status, expires_at,
            platform_code, reason_code, trace_id, created_at, updated_at FROM execution_attempts WHERE intent_id=? ORDER BY attempt""",
            (row["id"],)).fetchall()]
        notice = db.execute("""SELECT status, attempts, sent_quoted, sent_passive, send_method, downgraded, downgrade_reason, platform_code, reason_code, trace_id, updated_at
            FROM protected_target_notices WHERE intent_id=?""", (row["id"],)).fetchone()
        closure = db.execute("""SELECT kind, closed_by, closed_at, rule_id FROM review_closures
            WHERE target='intent' AND ref_id=?""", (row["id"],)).fetchone()
        result["closure"] = dict(closure) if closure else None
        result["notice"] = dict(notice) if notice else None
        if notice:
            result["notice"]["history"] = [dict(attempt) for attempt in db.execute("""SELECT attempt, status, sent_quoted, sent_passive, send_method, downgraded, downgrade_reason,
                platform_code, reason_code, trace_id, created_at, updated_at FROM protected_target_notice_attempts
                WHERE intent_id=? ORDER BY attempt""", (row["id"],)).fetchall()]
        return result

    @staticmethod
    def _event_closures(db, event_ids):
        """Map event id to the recorded human review closure, if any."""
        ids = [event_id for event_id in event_ids if type(event_id) is int]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        rows = db.execute(f"""SELECT ref_id, kind, closed_by, closed_at, rule_id FROM review_closures
            WHERE target='event' AND ref_id IN ({placeholders})""", ids).fetchall()
        return {row["ref_id"]: {"kind": row["kind"], "closed_by": row["closed_by"], "closed_at": row["closed_at"],
                                "rule_id": row["rule_id"]}
                for row in rows}

    @staticmethod
    def _executions_for_event(db, event_id):
        rows = db.execute("""SELECT id, plan_id, action_index, action, mode, mode_reason, rule_id, status, attempts,
            duration_seconds, expires_at, platform_code, reason_code, trace_id, updated_at FROM execution_intents
            WHERE source_event_id=? ORDER BY action_index""", (event_id,)).fetchall()
        return [DryRunQueue._execution_details(db, row) for row in rows]

    @staticmethod
    def _execution_for_event(db, event_id):
        executions = DryRunQueue._executions_for_event(db, event_id)
        return executions[0] if executions else None

    @staticmethod
    def _execution_summary(executions):
        states = [item["status"] for item in executions]
        if not states:
            return None
        if "pending_confirm" in states:
            return "pending_confirm"
        if all(state == "dismissed" for state in states):
            return "dismissed"
        if any(state in ("pending_auto", "pending_retry", "executing") for state in states):
            return "executing"
        if any(state in ("unknown", "review") for state in states):
            return "unknown"
        if all(state == "succeeded" for state in states):
            return "succeeded"
        if all(state == "failed" for state in states):
            return "failed"
        if all(state in ("succeeded", "dismissed") for state in states):
            return "partial_dismissed"
        if all(state in ("blocked", "permission_denied", "denied", "unsupported") for state in states):
            return "blocked"
        if all(state == "inactive" for state in states):
            return "inactive"
        return "partial_failed"

    def message_at_event(self, platform_id, group_id, message_id, event_id):
        db = self._connect()
        try:
            rows = db.execute("""SELECT id, status, detail, attempt_id, created_at FROM dry_run_events
                WHERE platform_id=? AND group_id=? AND message_id=? AND id<=? ORDER BY id""",
                (platform_id, group_id, message_id, event_id)).fetchall()
            if not rows or rows[-1]["id"] != event_id:
                return None
            latest = dict(rows[-1])
            closures = self._event_closures(db, [row["id"] for row in rows])
            latest.update(platform_id=platform_id, group_id=group_id, message_id=message_id, first_created_at=rows[0]["created_at"],
                          events=[{**{key: row[key] for key in ("id", "status", "created_at")},
                                   "closure": closures.get(row["id"])} for row in rows])
            latest["executions"] = self._executions_for_event(db, event_id)
            latest["execution"] = latest["executions"][0] if latest["executions"] else None
            latest["execution_summary"] = self._execution_summary(latest["executions"])
            self._attach_violations(db, latest, event_id)
            return latest
        finally:
            db.close()

    @staticmethod
    def _violations_for_event(db, event_id):
        rows = db.execute("""SELECT id, rule_id, owner, ordinal, duration_seconds, counted_at_us, revoked_at_us, revoked_by
            FROM violation_counts WHERE source_event_id=? ORDER BY id""", (event_id,)).fetchall()
        result = []
        for row in rows:
            unit = dict(row)
            try:
                unit["rule_ids"] = json.loads(unit.pop("owner"))
            except (TypeError, ValueError):
                unit["rule_ids"] = [unit["rule_id"]]
            result.append(unit)
        return result

    @staticmethod
    def _attach_violations(db, target, event_id):
        units = DryRunQueue._violations_for_event(db, event_id)
        if units:
            target["violation_counts"] = units
            target["violation_count"] = units[0]

    def revoke_violation_count(self, platform_id, group_id, message_id, actor, count_id=None):
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT id, source_event_id FROM violation_counts WHERE platform_id=? AND group_id=? AND message_id=? ORDER BY id",
                              (platform_id, group_id, message_id)).fetchall()
            if not rows or (count_id is not None and count_id not in [row["id"] for row in rows]):
                raise ValueError("no violation count")
            if count_id is None and len(rows) > 1:
                raise ValueError("violation count must be specified")
            changed = revoke_violation(db, platform_id=platform_id, group_id=group_id, message_id=message_id,
                                       revoked_at=datetime.now(timezone.utc), revoked_by=actor, count_id=count_id)
            event_id = next(row["source_event_id"] for row in rows if count_id is None or row["id"] == count_id)
            result = {"violation_counts": self._violations_for_event(db, event_id)}
            result["violation_count"] = result["violation_counts"][0]
            db.commit()
            if changed:
                self._publish((platform_id, group_id, message_id), event_id)
            return result
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def list_events(self, *, platform_id: str, group_id: str,
                    after_id: int = 0, limit: int = 50) -> list[dict]:
        """Read one group page. Authorization belongs to the calling API."""
        if any(not isinstance(x, str) or not x.strip() for x in (platform_id, group_id)):
            raise ValueError("invalid group identity")
        if type(after_id) is not int or after_id < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("invalid pagination")
        db = self._connect()
        try:
            rows = db.execute(
                """SELECT id, message_id, status, detail, attempt_id, created_at FROM dry_run_events
                   WHERE platform_id=? AND group_id=? AND id>?
                   ORDER BY id LIMIT ?""", (platform_id, group_id, after_id, limit)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            db.close()

    def message_content(self, *, platform_id: str, group_id: str, message_id: str):
        if any(not isinstance(value, str) or not value.strip() or len(value) > 512
               for value in (platform_id, group_id, message_id)):
            raise ValueError("invalid message identity")
        from .message_retention import stored_retention_days
        db = self._connect()
        try:
            db.execute("BEGIN")
            days = stored_retention_days(db)
            if not days:
                return None
            row = db.execute("""SELECT content FROM message_contents
                WHERE platform_id=? AND group_id=? AND message_id=?
                  AND stored_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)""",
                             (platform_id, group_id, message_id, f"-{days} days")).fetchone()
            return row["content"] if row else None
        finally:
            db.close()

    def record_previews(self, *, platform_id: str, group_id: str, message_id: str, previews):
        """Store bounded thumbnails; full images are never persisted."""
        if any(not isinstance(value, str) or not value.strip() or len(value) > 512
               for value in (platform_id, group_id, message_id)):
            raise ValueError("invalid message identity")
        if not isinstance(previews, (list, tuple)) or not previews:
            return 0
        from .message_retention import stored_retention_days
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            days = stored_retention_days(db)
            if not days:
                db.commit()
                return 0
            db.execute("DELETE FROM message_previews WHERE platform_id=? AND group_id=? AND message_id=?",
                       (platform_id, group_id, message_id))
            saved = 0
            total = 0
            for index, preview in enumerate(previews[:9]):
                if not isinstance(preview, (list, tuple)) or len(preview) != 2:
                    continue
                mime, data = preview
                if (mime not in ("image/jpeg", "image/png") or not isinstance(data, bytes)
                        or not data or len(data) > 131072 or total + len(data) > 1048576):
                    continue
                db.execute("INSERT OR REPLACE INTO message_previews "
                           "(platform_id, group_id, message_id, image_index, mime, data) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (platform_id, group_id, message_id, index, mime, data))
                saved += 1
                total += len(data)
            db.commit()
            return saved
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def message_images(self, *, platform_id: str, group_id: str, message_id: str):
        """Return retained thumbnails as data URLs, newest retention window only."""
        if any(not isinstance(value, str) or not value.strip() or len(value) > 512
               for value in (platform_id, group_id, message_id)):
            raise ValueError("invalid message identity")
        from .message_retention import stored_retention_days
        db = self._connect()
        try:
            db.execute("BEGIN")
            days = stored_retention_days(db)
            if not days:
                return []
            rows = db.execute("""SELECT mime, data FROM message_previews
                WHERE platform_id=? AND group_id=? AND message_id=?
                  AND stored_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)
                ORDER BY image_index LIMIT 9""",
                              (platform_id, group_id, message_id, f"-{days} days")).fetchall()
            return [f"data:{row['mime']};base64,{base64.b64encode(row['data']).decode('ascii')}"
                    for row in rows]
        finally:
            db.close()

    @staticmethod
    def _review_items_sql(scope_sql):
        """Open review items: confirmable actions, unresolved executions and latest judgments needing review."""
        return f"""
            SELECT 'action' AS kind, i.platform_id, i.group_id, i.message_id, i.source_event_id AS cursor,
                   i.created_at AS created_at
            FROM execution_intents i
            WHERE i.status='pending_confirm' AND {scope_sql.format(alias='i')}
            UNION ALL
            SELECT 'intent_check', i.platform_id, i.group_id, i.message_id, i.source_event_id, i.created_at
            FROM execution_intents i
            WHERE i.status IN ('unknown', 'review') AND {scope_sql.format(alias='i')}
              AND NOT EXISTS (SELECT 1 FROM review_closures c WHERE c.target='intent' AND c.ref_id=i.id)
            UNION ALL
            SELECT 'event_check', e.platform_id, e.group_id, e.message_id, e.id, e.created_at
            FROM dry_run_events e
            WHERE e.status='review' AND {scope_sql.format(alias='e')}
              AND e.id=(SELECT MAX(x.id) FROM dry_run_events x WHERE x.platform_id=e.platform_id
                        AND x.group_id=e.group_id AND x.message_id=e.message_id)
              AND NOT EXISTS (SELECT 1 FROM review_closures c WHERE c.target='event' AND c.ref_id=e.id)"""

    @staticmethod
    def _review_scope(platform_id, group_id, all_groups):
        if type(all_groups) is not bool or (all_groups and (platform_id is not None or group_id is not None)):
            raise ValueError("invalid group identity")
        if not all_groups and any(not isinstance(value, str) or not value.strip() or len(value) > 128
                                  for value in (platform_id, group_id)):
            raise ValueError("invalid group identity")
        if all_groups:
            return "{alias}.platform_id != ?", (SYSTEM_PLATFORM,)
        return "{alias}.platform_id=? AND {alias}.group_id=?", (platform_id, group_id)

    def pending_reviews(self, platform_id, group_id, before_id=None, limit=20, all_groups=False):
        """Read open review items, counted per message, from one consistent snapshot.

        A message stays listed until each of its confirmable actions and
        checks is acted on or closed.
        """
        scope_sql, scope = self._review_scope(platform_id, group_id, all_groups)
        if (before_id is not None and (type(before_id) is not int or not 1 <= before_id <= 9223372036854775807)
                or type(limit) is not int or not 1 <= limit <= 100):
            raise ValueError("invalid pagination")
        from .message_retention import stored_retention_days
        items = self._review_items_sql(scope_sql)
        item_scope = scope * 3
        db = self._connect()
        try:
            db.execute("BEGIN")
            totals = {"action": 0, "intent_check": 0, "event_check": 0}
            oldest = None
            for row in db.execute(f"SELECT kind, COUNT(*) AS n, MIN(created_at) AS oldest FROM ({items}) GROUP BY kind", item_scope):
                totals[row["kind"]] = row["n"]
                oldest = row["oldest"] if oldest is None or row["oldest"] < oldest else oldest
            total_messages = db.execute(
                f"SELECT COUNT(*) FROM (SELECT 1 FROM ({items}) GROUP BY platform_id, group_id, message_id)", item_scope).fetchone()[0]
            rows = db.execute(f"""SELECT platform_id, group_id, message_id, MAX(cursor) AS cursor FROM ({items})
                GROUP BY platform_id, group_id, message_id HAVING (? IS NULL OR MAX(cursor) < ?)
                ORDER BY cursor DESC LIMIT ?""", (*item_scope, before_id, before_id, limit + 1)).fetchall()
            has_more = len(rows) > limit
            rows = rows[:limit]
            try:
                days = stored_retention_days(db)
            except (TypeError, ValueError):
                days = None
            setting = db.execute("SELECT payload FROM dashboard_settings WHERE id=1").fetchone() \
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dashboard_settings'").fetchone() else None
            try:
                config = json.loads(setting["payload"]) if setting else None
            except (TypeError, ValueError):
                config = None
            from .group_settings import execution_allowed
            messages = []
            for row in rows:
                key = (row["platform_id"], row["group_id"], row["message_id"])
                actions = [dict(item) for item in db.execute("""SELECT i.id, i.action, i.mode, i.mode_reason, i.status,
                    i.rule_id, i.rule_version, i.duration_seconds, i.expires_at, i.message_time,
                    i.action_index, i.reason_code, e.detail, e.created_at FROM execution_intents i
                    JOIN dry_run_events e ON e.id=i.source_event_id
                    WHERE i.platform_id=? AND i.group_id=? AND i.message_id=? AND i.status='pending_confirm'
                    ORDER BY i.source_event_id DESC, i.action_index""", key).fetchall()]
                checks = [{"kind": "intent", **dict(item)} for item in db.execute("""SELECT i.id AS intent_id, i.action, i.status,
                    i.rule_id, i.reason_code, i.updated_at, i.source_event_id AS event_id FROM execution_intents i
                    WHERE i.platform_id=? AND i.group_id=? AND i.message_id=? AND i.status IN ('unknown', 'review')
                      AND NOT EXISTS (SELECT 1 FROM review_closures c WHERE c.target='intent' AND c.ref_id=i.id)
                    ORDER BY i.source_event_id DESC, i.action_index""", key).fetchall()]
                latest = db.execute("""SELECT id, status, detail, created_at FROM dry_run_events
                    WHERE platform_id=? AND group_id=? AND message_id=? ORDER BY id DESC LIMIT 1""", key).fetchone()
                if (latest is not None and latest["status"] == "review" and not db.execute(
                        "SELECT 1 FROM review_closures WHERE target='event' AND ref_id=?", (latest["id"],)).fetchone()):
                    reason = None
                    model_reason = None
                    try:
                        decoded = json.loads(latest["detail"])
                        if isinstance(decoded, dict):
                            reason = decoded.get("review_reason")
                            reason = reason if isinstance(reason, str) else None
                            value = decoded.get("reason")
                            if isinstance(value, str) and value.strip():
                                model_reason = value.strip()[:2000]
                    except (TypeError, ValueError, RecursionError):
                        reason = latest["detail"][:100] if isinstance(latest["detail"], str) else None
                    check = {"kind": "event", "event_id": latest["id"], "status": "review",
                             "review_reason": reason, "created_at": latest["created_at"]}
                    if model_reason:
                        check["reason"] = model_reason
                    checks.append(check)
                content = None
                if days:
                    content_row = db.execute("""SELECT content FROM message_contents
                        WHERE platform_id=? AND group_id=? AND message_id=?
                        AND stored_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)""",
                        (*key, f"-{days} days")).fetchone()
                    content = content_row["content"] if content_row else None
                try:
                    allowed = config is not None and execution_allowed(config, key[0], key[1])
                except (TypeError, ValueError, KeyError):
                    allowed = False
                messages.append({"platform_id": key[0], "group_id": key[1], "message_id": key[2],
                                 "content": content[:400] if content is not None else None,
                                 "content_truncated": content is not None and len(content) > 400,
                                 "cursor": row["cursor"], "execution_allowed": allowed,
                                 "actions": actions, "checks": checks})
            return {"messages": messages, "total_messages": total_messages,
                    "total_actions": totals["action"], "total_checks": totals["intent_check"] + totals["event_check"],
                    "oldest_at": oldest, "next_before_id": rows[-1]["cursor"] if has_more and rows else None}
        finally:
            db.close()

    def close_review_item(self, *, target, actor, intent_id=None, event_id=None):
        """Close one open review item without calling the platform.

        target is "action" (give up a confirmable action), "intent_check" or
        "event_check" (mark checked). The original records stay; only the
        operator and time are added. Closing twice reports the item as already closed.
        """
        if target not in ("action", "intent_check", "event_check") or not isinstance(actor, str) or not actor.strip():
            raise ValueError("invalid review item")
        ref = event_id if target == "event_check" else intent_id
        other = intent_id if target == "event_check" else event_id
        if type(ref) is not int or ref <= 0 or other is not None:
            raise ValueError("invalid review item")
        kind = "dismissed" if target == "action" else "checked"
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            closed = db.execute("SELECT closed_by, closed_at FROM review_closures WHERE target=? AND ref_id=?",
                                ("event" if target == "event_check" else "intent", ref)).fetchone()
            if target == "event_check":
                row = db.execute("SELECT id, platform_id, group_id, message_id, status FROM dry_run_events WHERE id=?", (ref,)).fetchone()
                if row is None or row["platform_id"] == SYSTEM_PLATFORM:
                    raise ValueError("unknown review item")
                key, publish_id = (row["platform_id"], row["group_id"], row["message_id"]), ref
                if closed is None:
                    newest = db.execute("""SELECT MAX(id) FROM dry_run_events WHERE platform_id=? AND group_id=? AND message_id=?""",
                                        key).fetchone()[0]
                    if row["status"] != "review" or newest != ref:
                        raise ValueError("review item is no longer open")
            else:
                row = db.execute("SELECT * FROM execution_intents WHERE id=?", (ref,)).fetchone()
                if row is None:
                    raise ValueError("unknown review item")
                key, publish_id = (row["platform_id"], row["group_id"], row["message_id"]), row["source_event_id"]
                if closed is None:
                    allowed = ("pending_confirm",) if target == "action" else ("unknown", "review")
                    if row["status"] not in allowed:
                        raise ValueError("review item is no longer open")
            if closed is not None:
                db.commit()
                return {"closed": False, "already_closed": True, "closed_by": closed["closed_by"], "closed_at": closed["closed_at"]}
            if target == "action":
                db.execute("UPDATE execution_intents SET status='dismissed', reason_code='dismissed', updated_at=? WHERE id=? AND status='pending_confirm'",
                           (now, ref))
            db.execute("INSERT INTO review_closures (target, ref_id, kind, closed_by, closed_at) VALUES (?, ?, ?, ?, ?)",
                       ("event" if target == "event_check" else "intent", ref, kind, actor, now))
            db.commit()
            self._publish(key, publish_id)
            return {"closed": True, "already_closed": False, "closed_by": actor, "closed_at": now}
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _review_message(*values):
        if any(not isinstance(value, str) or not value.strip() or len(value) > 512 for value in values):
            raise ValueError("invalid message identity")
        return values

    def pending_rule_actions(self, *, platform_id, group_id, message_id, rule_id):
        """List one rule's pending confirmable actions for a message, in action order."""
        self._review_message(platform_id, group_id, message_id, rule_id)
        db = self._connect()
        try:
            rows = db.execute("""SELECT id FROM execution_intents WHERE platform_id=? AND group_id=? AND message_id=?
                AND rule_id=? AND status='pending_confirm' ORDER BY action_index, id""",
                (platform_id, group_id, message_id, rule_id)).fetchall()
            return [row["id"] for row in rows]
        finally:
            db.close()

    def close_rule_actions(self, *, platform_id, group_id, message_id, rule_id, actor):
        """Give up every pending confirmable action of one rule for one message."""
        self._review_message(platform_id, group_id, message_id, rule_id)
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("invalid review item")
        key = (platform_id, group_id, message_id)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            rows = db.execute("""SELECT id FROM execution_intents WHERE platform_id=? AND group_id=? AND message_id=?
                AND rule_id=? AND status='pending_confirm' ORDER BY action_index, id""", (*key, rule_id)).fetchall()
            closed = already = 0
            for row in rows:
                if db.execute("SELECT 1 FROM review_closures WHERE target='intent' AND ref_id=?", (row["id"],)).fetchone():
                    already += 1
                    continue
                db.execute("UPDATE execution_intents SET status='dismissed', reason_code='dismissed', updated_at=? "
                           "WHERE id=? AND status='pending_confirm'", (now, row["id"]))
                db.execute("INSERT INTO review_closures (target, ref_id, kind, closed_by, closed_at) VALUES "
                           "('intent', ?, 'dismissed', ?, ?)", (row["id"], actor, now))
                closed += 1
            if not rows:
                prior = db.execute("""SELECT COUNT(*) FROM execution_intents i JOIN review_closures c
                    ON c.target='intent' AND c.ref_id=i.id
                    WHERE i.platform_id=? AND i.group_id=? AND i.message_id=? AND i.rule_id=?""",
                    (*key, rule_id)).fetchone()[0]
                if prior:
                    stored = db.execute("""SELECT c.closed_by, c.closed_at FROM review_closures c
                        JOIN execution_intents i ON i.id=c.ref_id AND c.target='intent'
                        WHERE i.platform_id=? AND i.group_id=? AND i.message_id=? AND i.rule_id=?
                        ORDER BY c.id LIMIT 1""", (*key, rule_id)).fetchone()
                    db.commit()
                    return {"closed": 0, "already_closed": prior, "closed_by": stored["closed_by"],
                            "closed_at": stored["closed_at"]}
                raise ValueError("no review action")
            publish_id = db.execute("""SELECT MAX(source_event_id) FROM execution_intents
                WHERE platform_id=? AND group_id=? AND message_id=? AND rule_id=?""",
                (*key, rule_id)).fetchone()[0]
            db.commit()
            if closed:
                self._publish(key, publish_id)
            return {"closed": closed, "already_closed": already, "closed_by": actor, "closed_at": now}
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def confirmation_state(self, intent_id):
        if type(intent_id) is not int or intent_id <= 0:
            raise ValueError("invalid intent")
        db = self._connect()
        try:
            row = db.execute("SELECT status, reason_code FROM execution_intents WHERE id=?", (intent_id,)).fetchone()
            return dict(row) if row else None
        finally:
            db.close()

    def intent_identity(self, intent_id):
        """Read one intent's scope and state for an authorized retry request."""
        if type(intent_id) is not int or intent_id <= 0:
            raise ValueError("invalid intent")
        db = self._connect()
        try:
            row = db.execute("""SELECT platform_id, group_id, message_id, rule_id, action, status, mode, attempts
                FROM execution_intents WHERE id=?""", (intent_id,)).fetchone()
            return dict(row) if row else None
        finally:
            db.close()

    @staticmethod
    def _review_sender(db, platform_id, group_id, message_id):
        """Find the trigger sender of a reviewed message from its judgment audit.

        The message payload is cleared after judging, so the sender comes from
        the start snapshot of an attempt or, failing that, from exactly one
        known execution intent of the same message.
        """
        rows = db.execute("""SELECT detail FROM dry_run_events
            WHERE platform_id=? AND group_id=? AND message_id=? AND status='started'
            ORDER BY id DESC""", (platform_id, group_id, message_id)).fetchall()
        for row in rows:
            try:
                decoded = json.loads(row["detail"])
            except (TypeError, ValueError, RecursionError):
                continue
            sender = decoded.get("sender_id") if isinstance(decoded, dict) else None
            if isinstance(sender, str) and sender.strip():
                return sender
        senders = {row["target_sender_id"] for row in db.execute(
            """SELECT DISTINCT target_sender_id FROM execution_intents
               WHERE platform_id=? AND group_id=? AND message_id=?""",
            (platform_id, group_id, message_id))}
        if len(senders) == 1:
            return senders.pop()
        raise ValueError("invalid message snapshot")

    @staticmethod
    def _review_action_plans(rule, sender, *, severity, duration_seconds):
        """Expand the current rule into validated per-action proposals.

        The human supplies the severity (strict mute) or duration (autonomous
        mute); a cumulative mute counts at confirmation instead.
        """
        from .action_config import validate_actions

        try:
            actions = validate_actions(rule.actions)
        except (TypeError, ValueError) as error:
            raise ValueError("invalid rule actions") from error
        if not actions:
            raise ValueError("rule has no actions")
        strict = any(entry["type"] == "mute" and entry.get("duration_mode") == "strict" for entry in actions)
        autonomous = any(entry["type"] == "mute" and entry.get("duration_mode") == "autonomous" for entry in actions)
        if (severity is not None) != strict:
            raise ValueError("invalid severity")
        if (duration_seconds is not None) != autonomous:
            raise ValueError("invalid duration")
        plans = []
        for entry in actions:
            proposal = {"rule_id": rule.rule_id, "rule_version": rule.version,
                        "target_sender_id": sender, "action": entry["type"], "duration_seconds": None}
            if entry["type"] == "mute":
                if entry["duration_mode"] == "strict":
                    mapping = entry["severity_seconds"]
                    if severity not in mapping:
                        raise ValueError("invalid severity")
                    proposal["duration_seconds"] = mapping[severity]
                elif entry["duration_mode"] == "autonomous":
                    proposal["duration_seconds"] = duration_seconds
                elif entry["duration_mode"] != "cumulative":
                    raise ValueError("invalid duration mode")
            plans.append(proposal)
        return plans

    def apply_review_rule(self, *, platform_id, group_id, message_id, event_id, rule_id, actor,
                          severity=None, duration_seconds=None):
        """Create the current rule's action intents for a reviewed message.

        The judgment event keeps its original audit; the closure of the review
        item names the applied rule. Intents wait in confirm mode and the
        caller executes them in action order, so leftovers stay confirmable.
        Real execution must be allowed before calling.
        """
        platform_id, group_id, message_id, rule_id = self._review_message(platform_id, group_id, message_id, rule_id)
        if type(event_id) is not int or event_id <= 0 or not isinstance(actor, str) or not actor.strip():
            raise ValueError("invalid review item")
        if severity is not None and (not isinstance(severity, str) or not severity.strip() or len(severity) > 100):
            raise ValueError("invalid severity")
        if duration_seconds is not None and (type(duration_seconds) is not int or duration_seconds <= 0):
            raise ValueError("invalid duration")
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT id, status, attempt_id FROM dry_run_events
                WHERE platform_id=? AND group_id=? AND message_id=? AND id=?""",
                (platform_id, group_id, message_id, event_id)).fetchone()
            newest = db.execute("""SELECT MAX(id) FROM dry_run_events
                WHERE platform_id=? AND group_id=? AND message_id=?""",
                (platform_id, group_id, message_id)).fetchone()[0]
            if (row is None or row["status"] != "review" or newest != event_id
                    or db.execute("SELECT 1 FROM review_closures WHERE target='event' AND ref_id=?",
                                  (event_id,)).fetchone()
                    or db.execute("SELECT 1 FROM execution_intents WHERE source_event_id=?",
                                  (event_id,)).fetchone()):
                raise ValueError("review item is no longer open")
            from .group_settings import execution_allowed
            has_settings = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dashboard_settings'").fetchone()
            stored_settings = db.execute("SELECT payload FROM dashboard_settings WHERE id=1").fetchone() if has_settings else None
            settings = json.loads(stored_settings["payload"]) if stored_settings else {}
            if not execution_allowed(settings, platform_id, group_id):
                raise ValueError("execution not allowed")
            sender = self._review_sender(db, platform_id, group_id, message_id)
            from .rule_store import RuleStore
            rule_row = db.execute("""SELECT * FROM rule_versions WHERE platform_id=? AND group_id=? AND rule_id=?
                ORDER BY version DESC LIMIT 1""", (platform_id, group_id, rule_id)).fetchone()
            rule = RuleStore._decode(rule_row) if rule_row else None
            if rule is None or not rule.enabled:
                raise ValueError("invalid action rule")
            plans = self._review_action_plans(rule, sender, severity=severity, duration_seconds=duration_seconds)
            item = WorkItem(platform_id, group_id, message_id, {}, row["attempt_id"] or "manual")
            snapshot = {"sender_id": sender}
            for index, proposal in enumerate(plans):
                DryRunQueue._record_action_intent(db, item, snapshot, event_id, proposal, rule, index,
                                                  False, manual=True)
            now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            db.execute("""INSERT INTO review_closures (target, ref_id, kind, closed_by, closed_at, rule_id)
                VALUES ('event', ?, 'applied', ?, ?, ?)""", (event_id, actor, now, rule_id))
            intents = [row["id"] for row in db.execute(
                "SELECT id FROM execution_intents WHERE source_event_id=? ORDER BY action_index", (event_id,))]
            db.commit()
            self._publish((platform_id, group_id, message_id), event_id)
            return {"closed": True, "rule_id": rule_id, "rule_version": rule.version, "intent_ids": intents}
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def purge_message_contents(self):
        from .message_retention import purge_expired_contents, stored_retention_days
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            days = stored_retention_days(db)
            count = purge_expired_contents(db, days) if days is not None else 0
            db.commit()
            return count
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def purge_expired_records(self, days, *, batch: int = 50000):
        """Delete old audit and notification events while preserving execution history.

        Events for a message linked to any execution intent stay, so pending
        confirmations and action history never lose their decision context.
        """
        if type(days) is not int or not 0 <= days <= 36500 or type(batch) is not int or not 1 <= batch <= 50000:
            raise ValueError("invalid audit retention")
        if days == 0:
            return 0, 0
        cutoff = f"-{days} days"
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            events = db.execute("""
                DELETE FROM dry_run_events WHERE id IN (
                    SELECT e.id FROM dry_run_events e
                    WHERE e.created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)
                      AND NOT EXISTS (
                          SELECT 1 FROM execution_intents i
                          WHERE i.platform_id = e.platform_id
                            AND i.group_id = e.group_id
                            AND i.message_id = e.message_id)
                    ORDER BY e.id LIMIT ?)""", (cutoff, batch))
            notices = db.execute("""
                DELETE FROM notification_events WHERE id IN (
                    SELECT id FROM notification_events
                    WHERE created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)
                    ORDER BY id LIMIT ?)""", (cutoff, batch))
            db.commit()
            return events.rowcount, notices.rowcount
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def event_detail(self, *, platform_id: str, group_id: str, message_id: str, event_id: int):
        """Read one audit event for an authorized message scope."""
        if any(not isinstance(value, str) or not value.strip() or len(value) > 512
               for value in (platform_id, group_id, message_id)):
            raise ValueError("invalid message identity")
        if type(event_id) is not int or event_id <= 0:
            raise ValueError("invalid event identity")
        db = self._connect()
        try:
            row = db.execute("""SELECT id, status, detail, attempt_id, created_at
                FROM dry_run_events WHERE platform_id=? AND group_id=? AND message_id=? AND id=?""",
                (platform_id, group_id, message_id, event_id)).fetchone()
            if not row:
                return None
            result = dict(row)
            result["closure"] = self._event_closures(db, [event_id]).get(event_id)
            return result
        finally:
            db.close()

    def list_messages(self, *, platform_id: str | None, group_id: str | None,
                      before_id: int | None = None, limit: int = 50, all_groups: bool = False) -> list[dict]:
        """Page newest first; before_id excludes that latest event id and newer."""
        if type(all_groups) is not bool or (all_groups and (platform_id is not None or group_id is not None)):
            raise ValueError("invalid group identity")
        if not all_groups and any(not isinstance(x, str) or not x.strip() for x in (platform_id, group_id)):
            raise ValueError("invalid group identity")
        if (before_id is not None and (type(before_id) is not int or not 1 <= before_id <= 9223372036854775807)) or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("invalid pagination")
        db = self._connect()
        try:
            db.execute("BEGIN")
            predicate = "platform_id != ?" if all_groups else "platform_id=? AND group_id=?"
            scope = (SYSTEM_PLATFORM,) if all_groups else (platform_id, group_id)
            rows = db.execute(f"""WITH grouped AS (
                SELECT platform_id, group_id, message_id, MIN(id) AS first_id, MAX(id) AS latest_id
                FROM dry_run_events WHERE {predicate}
                GROUP BY platform_id, group_id, message_id HAVING (? IS NULL OR MAX(id)<?) ORDER BY latest_id DESC LIMIT ?
            ) SELECT g.platform_id, g.group_id, g.message_id, e.id, e.status, f.created_at AS first_created_at,
                      e.created_at, e.detail, e.attempt_id
              FROM grouped g JOIN dry_run_events e ON e.id=g.latest_id
              JOIN dry_run_events f ON f.id=g.first_id ORDER BY e.id DESC""",
                              (*scope, before_id, before_id, limit)).fetchall()
            result = [dict(row) for row in rows]
            if result:
                by_message = {(row["platform_id"], row["group_id"], row["message_id"]): row for row in result}
                for row in result:
                    row["events"] = []
                    row["executions"] = self._executions_for_event(db, row["id"])
                    row["execution"] = row["executions"][0] if row["executions"] else None
                    row["execution_summary"] = self._execution_summary(row["executions"])
                    self._attach_violations(db, row, row["id"])
                placeholders = ",".join("(?,?,?)" for _ in result)
                timeline = db.execute(
                    "SELECT platform_id, group_id, message_id, id, status, created_at FROM dry_run_events "
                    f"WHERE (platform_id, group_id, message_id) IN ({placeholders}) ORDER BY id",
                    tuple(value for row in result for value in (row["platform_id"], row["group_id"], row["message_id"]))).fetchall()
                closures = self._event_closures(db, [event["id"] for event in timeline])
                for event in timeline:
                    by_message[(event["platform_id"], event["group_id"], event["message_id"])]["events"].append(
                        {"id": event["id"], "status": event["status"], "created_at": event["created_at"],
                         "closure": closures.get(event["id"])})
            return result
        finally:
            db.close()

    def list_known_groups(self) -> list[dict]:
        """List known groups from rule history, audit activity and names."""
        db = self._connect()
        try:
            rows = db.execute("""
                WITH rule_groups AS (
                    SELECT platform_id, group_id, COUNT(DISTINCT rule_id) AS rule_count
                    FROM rule_versions WHERE platform_id != ? GROUP BY platform_id, group_id
                ), audit_groups AS (
                    SELECT platform_id, group_id, MAX(created_at) AS last_activity
                    FROM dry_run_events WHERE platform_id != ? GROUP BY platform_id, group_id
                ), groups AS (
                    SELECT platform_id, group_id FROM rule_groups
                    UNION SELECT platform_id, group_id FROM audit_groups
                    UNION SELECT platform_id, group_id FROM dashboard_group_names WHERE platform_id != ?
                )
                SELECT g.platform_id, g.group_id, COALESCE(r.rule_count, 0) AS rule_count,
                       a.last_activity, COALESCE(n.alias, '') AS alias,
                       COALESCE(n.platform_name, '') AS platform_name
                FROM groups g LEFT JOIN rule_groups r USING (platform_id, group_id)
                LEFT JOIN audit_groups a USING (platform_id, group_id)
                LEFT JOIN dashboard_group_names n USING (platform_id, group_id)
                ORDER BY a.last_activity IS NULL, a.last_activity DESC, g.platform_id, g.group_id
            """, (SYSTEM_PLATFORM, SYSTEM_PLATFORM, SYSTEM_PLATFORM)).fetchall()
            return [dict(row) for row in rows]
        finally:
            db.close()

    def save_group_name(self, platform_id: str, group_id: str, name: str, *, platform_name=False) -> dict:
        column = "platform_name" if platform_name else "alias"
        db = self._connect()
        try:
            db.execute(f"""INSERT INTO dashboard_group_names (platform_id, group_id, {column}) VALUES (?, ?, ?)
                ON CONFLICT(platform_id, group_id) DO UPDATE SET {column}=excluded.{column}""",
                       (platform_id, group_id, name))
            db.commit()
            return dict(db.execute("SELECT platform_id, group_id, alias, platform_name FROM dashboard_group_names "
                                   "WHERE platform_id=? AND group_id=?", (platform_id, group_id)).fetchone())
        finally:
            db.close()

    def group_label(self, platform_id: str, group_id: str) -> str:
        """Return the dashboard alias, else the platform group name, else empty."""
        if not isinstance(platform_id, str) or not isinstance(group_id, str):
            return ""
        db = self._connect()
        try:
            row = db.execute("SELECT alias, platform_name FROM dashboard_group_names "
                             "WHERE platform_id=? AND group_id=?", (platform_id, group_id)).fetchone()
            if row is None:
                return ""
            return row["alias"] or row["platform_name"] or ""
        finally:
            db.close()

    def ensure_group(self, platform_id: str, group_id: str, platform_name: str = "") -> dict:
        db = self._connect()
        try:
            db.execute("INSERT OR IGNORE INTO dashboard_group_names (platform_id, group_id, platform_name) VALUES (?, ?, ?)",
                       (platform_id, group_id, platform_name))
            db.commit()
            return dict(db.execute("SELECT platform_id, group_id, alias, platform_name FROM dashboard_group_names "
                                   "WHERE platform_id=? AND group_id=?", (platform_id, group_id)).fetchone())
        finally:
            db.close()

    def summarize_group(self, *, platform_id: str | None, group_id: str | None, all_groups: bool = False) -> dict:
        """Summarize the latest event per message, with bounded streaming of details."""
        import math

        if type(all_groups) is not bool or (all_groups and (platform_id is not None or group_id is not None)):
            raise ValueError("invalid group identity")
        if not all_groups and any(not isinstance(value, str) or not value.strip() for value in (platform_id, group_id)):
            raise ValueError("invalid group identity")
        db = self._connect()
        try:
            predicate = "platform_id != ?" if all_groups else "platform_id=? AND group_id=?"
            scope = (SYSTEM_PLATFORM,) if all_groups else (platform_id, group_id)
            cursor = db.execute(f"""
                WITH latest AS (
                    SELECT MAX(id) AS id FROM dry_run_events
                    WHERE {predicate} GROUP BY platform_id, group_id, message_id
                    ORDER BY id DESC LIMIT ?
                )
                SELECT e.status, e.detail, julianday(e.created_at) >= julianday('now', '-1 day') AS recent
                FROM latest JOIN dry_run_events e ON e.id=latest.id ORDER BY e.id DESC
            """, (*scope, SUMMARY_LIMIT + 1))
            counts, recent, latencies = {}, {"messages": 0, "proposed": 0, "no_action": 0, "failed": 0, "review": 0}, []
            total = 0
            truncated = False
            for row in cursor:
                if total == SUMMARY_LIMIT:
                    truncated = True
                    break
                total += 1
                status = row["status"]
                counts[status] = counts.get(status, 0) + 1
                if not row["recent"]:
                    continue
                recent["messages"] += 1
                if status in ("proposed", "no_action"):
                    recent[status] += 1
                elif status in ("failed", "timed_out"):
                    recent["failed"] += 1
                elif status == "review":
                    recent["review"] += 1
                try:
                    detail = json.loads(row["detail"])
                    if isinstance(detail, dict) and isinstance(detail.get("decision"), dict):
                        detail = detail["decision"]
                    latency = detail.get("model_latency_ms") if isinstance(detail, dict) else None
                    if type(latency) in (int, float) and latency >= 0 and math.isfinite(latency):
                        latencies.append(latency)
                except (ValueError, TypeError, RecursionError, OverflowError):
                    pass
            latencies.sort()
            return {"total_messages": total, "status_counts": counts, "recent_24h": recent,
                    "latency_p95_ms": latencies[math.ceil(len(latencies) * .95) - 1] if latencies else None,
                    "truncated": truncated, "limit": SUMMARY_LIMIT}
        finally:
            db.close()

    def get_ui_state(self, username: str) -> dict | None:
        db = self._connect()
        try:
            row = db.execute("""SELECT platform_id, group_id, active_tab, records_platform_id, records_group_id
                FROM dashboard_ui_state WHERE username=?""", (username,)).fetchone()
            return dict(row) if row else None
        finally:
            db.close()

    def get_overview_layout(self, username):
        db = self._connect()
        try:
            row = db.execute("SELECT payload FROM dashboard_overview_layout WHERE username=?", (username,)).fetchone()
            if row is None:
                return None
            return json.loads(row["payload"])
        finally:
            db.close()

    def save_overview_layout(self, username, layout):
        payload = json.dumps(layout, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        db = self._connect()
        try:
            db.execute("""INSERT INTO dashboard_overview_layout (username, payload) VALUES (?, ?)
                ON CONFLICT(username) DO UPDATE SET payload=excluded.payload""", (username, payload))
            db.commit()
            return layout
        finally:
            db.close()

    def quick_start_completed(self) -> bool:
        db = self._connect()
        try:
            return db.execute("SELECT 1 FROM dashboard_quick_start WHERE id=1").fetchone() is not None
        finally:
            db.close()

    def complete_quick_start(self) -> None:
        db = self._connect()
        try:
            db.execute("INSERT OR IGNORE INTO dashboard_quick_start (id) VALUES (1)")
            db.commit()
        finally:
            db.close()

    def save_ui_state(self, username: str, platform_id: str, group_id: str) -> dict:
        db = self._connect()
        try:
            db.execute("""INSERT INTO dashboard_ui_state (username, platform_id, group_id) VALUES (?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET platform_id=excluded.platform_id, group_id=excluded.group_id""",
                (username, platform_id, group_id))
            db.commit()
            return {"platform_id": platform_id, "group_id": group_id}
        finally:
            db.close()

    def save_records_filter(self, username: str, platform_id: str, group_id: str) -> dict:
        db = self._connect()
        try:
            db.execute("""INSERT INTO dashboard_ui_state (username, platform_id, group_id, records_platform_id, records_group_id)
                VALUES (?, '', '', ?, ?) ON CONFLICT(username) DO UPDATE SET
                records_platform_id=excluded.records_platform_id, records_group_id=excluded.records_group_id""",
                (username, platform_id, group_id))
            db.commit()
            return {"records_platform_id": platform_id, "records_group_id": group_id}
        finally:
            db.close()

    def save_active_tab(self, username: str, active_tab: str) -> dict:
        db = self._connect()
        try:
            db.execute("""INSERT INTO dashboard_ui_state (username, platform_id, group_id, active_tab)
                VALUES (?, '', '', ?) ON CONFLICT(username) DO UPDATE SET active_tab=excluded.active_tab""",
                (username, active_tab))
            db.commit()
            return {"active_tab": active_tab}
        finally:
            db.close()

    def pending_groups(self) -> list[tuple[str, str]]:
        db = self._connect()
        try:
            rows = db.execute(
                "SELECT DISTINCT platform_id, group_id FROM dry_run_queue WHERE state='pending'"
            ).fetchall()
            return [(row["platform_id"], row["group_id"]) for row in rows]
        finally:
            db.close()

    def record_notification(self, code: str, status: str, summary: str = "") -> None:
        if code not in {"model_failed", "model_timeout", "context_limit", "rule_snapshot_too_large", "queue_full", "storage_failed", "circuit_open", "action_rejected", "test"}:
            raise ValueError("invalid notification code")
        if status not in {"submitted", "failed", "unknown"}:
            raise ValueError("invalid notification status")
        if not isinstance(summary, str) or len(summary) > MAX_NOTIFICATION_SUMMARY_CHARS:
            raise ValueError("invalid notification summary")
        db = self._connect()
        try:
            db.execute("INSERT INTO notification_events (code, status, summary) VALUES (?, ?, ?)",
                       (code, status, summary))
            db.commit()
        finally:
            db.close()

    def list_notifications(self, *, after_id: int = 0, limit: int = 50) -> list[dict]:
        if type(after_id) is not int or after_id < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("invalid pagination")
        db = self._connect()
        try:
            rows = db.execute("SELECT id, code, status, summary, created_at FROM notification_events "
                              "WHERE id>? ORDER BY id LIMIT ?", (after_id, limit)).fetchall()
            return [dict(row) for row in rows]
        finally:
            db.close()

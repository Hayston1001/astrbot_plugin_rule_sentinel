import json
import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sentinel.dry_run_queue import DryRunQueue
from sentinel.mute_execution_store import MuteExecutionStore
from sentinel.mute_executor import MuteExecutor
from sentinel.rule_store import RuleStore
from sentinel.settings_store import SettingsStore


class FakePlatform:
    def __init__(self):
        self.calls = []

    async def verify_permission(self, platform_id, group_id):
        return True

    async def mute(self, platform_id, group_id, sender, expires_at):
        self.calls.append((platform_id, group_id, sender))
        return {"outcome": "succeeded", "platform_code": "200"}


class ReviewApplyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state.sqlite"
        self.rules, self.queue = RuleStore(self.path), DryRunQueue(self.path)
        self.rules.initialize()
        self.queue.initialize()
        self.rules.save(platform_id="p", group_id="g", rule_id="r", expected_version=0,
                        text="rule", enabled=True, execution_mode="confirm", actions=[
                            {"type": "recall"},
                            {"type": "reply", "template": "notice"},
                            {"type": "mute", "duration_mode": "strict", "severity_seconds": {"low": 60}},
                        ], modified_by="admin")
        self.counter = 0

    def enable_execution(self):
        settings = SettingsStore(self.path, self.path.parent / "backup.json")
        config = settings.load_or_migrate({})
        config.update(action_execution_enabled=True, monitoring_groups=["p/g"],
                      decision_backend="llm", llm_provider_id="model")
        settings.save(config)

    def judged(self, message="m", *, status="review", start=True, sender="sender",
               detail=None, rule_id="r"):
        self.queue.enqueue(platform_id="p", group_id="g", message_id=message,
                           payload={"text": "hello", "sender_id": sender}, capacity=10)
        item = self.queue.claim("p", "g")
        if start:
            self.queue.record_evaluation_start(item, json.dumps({"sender_id": sender}))
        detail = json.dumps(detail if detail is not None else {"review_reason": "uncertain_assessment"})
        self.assertTrue(self.queue.finish(item, status=status, detail=detail))
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("""SELECT id FROM dry_run_events WHERE platform_id='p' AND group_id='g'
                AND message_id=? ORDER BY id DESC LIMIT 1""", (message,)).fetchone()
        return row[0]

    def apply(self, event_id=None, message="m", rule_id="r", **kwargs):
        if event_id is None:
            self.counter += 1
            message = f"m{self.counter}"
            event_id = self.judged(message)
        return self.queue.apply_review_rule(platform_id="p", group_id="g", message_id=message,
                                            event_id=event_id, rule_id=rule_id, actor="admin", **kwargs)

    def intents(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""SELECT action, action_index, mode, mode_reason, status, rule_version,
                duration_seconds, target_sender_id, reason_code FROM execution_intents ORDER BY action_index""").fetchall()

    def closure(self, event_id):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT kind, closed_by, rule_id FROM review_closures WHERE target='event' AND ref_id=?",
                             (event_id,)).fetchone()
        return tuple(row) if row else None

    def test_apply_creates_ordered_confirm_intents_and_closes_the_review(self):
        self.enable_execution()
        event = self.judged()
        result = self.apply(event_id=event, severity="low")
        self.assertEqual((result["rule_id"], result["rule_version"]), ("r", 1))
        rows = self.intents()
        self.assertEqual([(row[0], row[1]) for row in rows], [("recall", 0), ("reply", 1), ("mute", 2)])
        self.assertEqual({(row[2], row[3], row[4]) for row in rows}, {("confirm", "review", "pending_confirm")})
        self.assertEqual({row[5] for row in rows}, {1})
        self.assertEqual(rows[2][6], 60)
        self.assertEqual({row[7] for row in rows}, {"sender"})
        self.assertEqual(result["intent_ids"],
                         [item["id"] for item in self.queue.list_messages(platform_id="p", group_id="g")[0]["executions"]])
        self.assertEqual(self.closure(event), ("applied", "admin", "r"))
        message = self.queue.list_messages(platform_id="p", group_id="g")[0]
        self.assertEqual(message["events"][-1]["closure"]["kind"], "applied")
        self.assertEqual(message["events"][-1]["closure"]["rule_id"], "r")
        pending = self.queue.pending_reviews(None, None, all_groups=True)["messages"]
        self.assertEqual((pending[0]["checks"], len(pending[0]["actions"])), ([], 3))

    def test_apply_uses_the_current_rule_version(self):
        self.enable_execution()
        self.rules.save(platform_id="p", group_id="g", rule_id="r", expected_version=1,
                        text="rule", enabled=True, execution_mode="confirm",
                        actions=[{"type": "mute", "duration_mode": "strict", "severity_seconds": {"low": 30}}],
                        modified_by="admin")
        result = self.apply(severity="low")
        self.assertEqual(result["rule_version"], 2)
        rows = self.intents()
        self.assertEqual([(row[0], row[6]) for row in rows], [("mute", 30)])

    def test_apply_refuses_missing_or_unexpected_duration_input(self):
        self.enable_execution()
        event = self.judged()
        for kwargs, reason in [({}, "invalid severity"), ({"severity": "high"}, "invalid severity"),
                               ({"severity": "low", "duration_seconds": 60}, "invalid duration"),
                               ({"severity": 60}, "invalid severity")]:
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, reason.split()[-1]):
                self.apply(event_id=event, **kwargs)
        self.assertEqual(self.intents(), [])
        self.assertIsNone(self.closure(event))
        self.apply(event_id=event, severity="low")
        self.assertEqual(len(self.intents()), 3)

    def test_autonomous_and_cumulative_mutes_take_their_own_inputs(self):
        self.enable_execution()
        self.rules.save(platform_id="p", group_id="g", rule_id="auto", expected_version=0,
                        text="rule", enabled=True, actions=[
                            {"type": "mute", "duration_mode": "autonomous", "severity_seconds": {}}],
                        modified_by="admin")
        self.rules.save(platform_id="p", group_id="g", rule_id="cum", expected_version=0,
                        text="rule", enabled=True, actions=[
                            {"type": "mute", "duration_mode": "cumulative",
                             "window_seconds": 600, "tiers_seconds": [60, 120]}],
                        modified_by="admin")
        with self.assertRaisesRegex(ValueError, "duration"):
            self.apply(rule_id="auto")
        result = self.apply(rule_id="auto", duration_seconds=90)
        self.assertEqual([row[6] for row in self.intents()], [90])
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DELETE FROM execution_intents")
            db.execute("DELETE FROM review_closures")
            db.commit()
        with self.assertRaisesRegex(ValueError, "severity"):
            self.apply(rule_id="cum", severity="low")
        self.apply(rule_id="cum")
        rows = self.intents()
        self.assertEqual([(row[0], row[6], row[8]) for row in rows], [("mute", None, "cumulative_mute_on_confirmation")])

    def test_apply_refuses_closed_or_already_handled_review_items(self):
        self.enable_execution()
        event = self.judged()
        self.apply(event_id=event, severity="low")
        with self.assertRaisesRegex(ValueError, "no longer open"):
            self.apply(event_id=event, severity="low")
        other = self.judged(message="n", status="no_action")
        with self.assertRaisesRegex(ValueError, "no longer open"):
            self.apply(event_id=other, message="n", severity="low")
        older = self.judged(message="k", status="review", detail={"review_reason": "why"})
        self.queue.record_skip(platform_id="p", group_id="g", message_id="k", reason="later")
        with self.assertRaisesRegex(ValueError, "no longer open"):
            self.apply(event_id=older, message="k", severity="low")
        checked = self.judged(message="c")
        self.queue.close_review_item(target="event_check", actor="admin", event_id=checked)
        with self.assertRaisesRegex(ValueError, "no longer open"):
            self.apply(event_id=checked, message="c", severity="low")

    def test_apply_refuses_unavailable_rules_and_disabled_execution(self):
        event = self.judged()
        with self.assertRaisesRegex(ValueError, "execution not allowed"):
            self.apply(event_id=event, severity="low")
        self.enable_execution()
        with self.assertRaisesRegex(ValueError, "invalid action rule"):
            self.apply(event_id=event, rule_id="missing", severity="low")
        self.rules.save(platform_id="p", group_id="g", rule_id="r", expected_version=1,
                        text="rule", enabled=False, execution_mode="confirm", actions=[
                            {"type": "mute", "duration_mode": "strict", "severity_seconds": {"low": 60}}],
                        modified_by="admin")
        with self.assertRaisesRegex(ValueError, "invalid action rule"):
            self.apply(event_id=event, severity="low")

    def test_sender_comes_from_the_judgment_audit_and_never_from_nothing(self):
        self.enable_execution()
        bare = self.judged(message="b", start=False)
        with self.assertRaisesRegex(ValueError, "snapshot"):
            self.apply(event_id=bare, message="b", severity="low")
        # An earlier judgment of the same message keeps the sender on its intent.
        self.queue.enqueue(platform_id="p", group_id="g", message_id="t",
                           payload={"text": "hello", "sender_id": "sender"}, capacity=10)
        item = self.queue.claim("p", "g")
        detail = json.dumps({"proposal": {"action": "mute", "rule_id": "r", "rule_version": 1,
                                          "target_sender_id": "sender", "duration_seconds": 60}})
        self.assertTrue(self.queue.finish(item, status="proposed", detail=detail, rule_versions=(("r", 1),)))
        with closing(sqlite3.connect(self.path)) as db:
            event = db.execute("""INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail)
                VALUES ('p', 'g', 't', 'review', '{}')""").lastrowid
            db.commit()
        result = self.apply(event_id=event, message="t", severity="low")
        self.assertEqual(result["rule_id"], "r")
        self.assertEqual({row[7] for row in self.intents()}, {"sender"})

    def test_human_retry_reexecutes_only_unresolved_intents(self):
        self.enable_execution()
        self.rules.save(platform_id="p", group_id="g", rule_id="r", expected_version=1,
                        text="rule", enabled=True, execution_mode="auto",
                        actions=[{"type": "mute", "duration_mode": "strict", "severity_seconds": {"low": 60}}],
                        modified_by="admin")
        self.queue.enqueue(platform_id="p", group_id="g", message_id="m",
                           payload={"text": "hello", "sender_id": "sender"}, capacity=10)
        item = self.queue.claim("p", "g")
        detail = json.dumps({"proposal": {"action": "mute", "rule_id": "r", "rule_version": 2,
                                          "target_sender_id": "sender", "duration_seconds": 60}})
        self.assertTrue(self.queue.finish(item, status="proposed", detail=detail, rule_versions=(("r", 2),)))
        store = MuteExecutionStore(self.path)
        store.begin_attempt(1, requested_mode="auto")
        self.assertEqual(store.complete_attempt(1, 1, outcome="unknown"), "unknown")
        self.assertIsNone(store.begin_attempt(1, requested_mode="auto"))
        retried = store.retry_intent(1)
        self.assertEqual(retried["mode"], "auto")
        claimed = store.begin_attempt(1, requested_mode="auto", allow_retry=True)
        self.assertEqual(claimed["attempt"], 2)
        self.assertEqual(store.complete_attempt(1, 2, outcome="unknown"), "unknown")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE execution_intents SET attempts=3")
            db.commit()
        self.assertIsNone(store.retry_intent(1))
        with self.assertRaises(ValueError):
            store.retry_intent(999)

    def test_retry_refuses_waiting_and_resolved_intents(self):
        self.enable_execution()
        event = self.judged()
        self.apply(event_id=event, severity="low")
        store = MuteExecutionStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            ids = [item[0] for item in db.execute("SELECT id FROM execution_intents ORDER BY action_index")]
        self.assertEqual(len(ids), 3)
        for intent_id in ids:
            self.assertIsNone(store.retry_intent(intent_id))
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE execution_intents SET status='succeeded'")
            db.commit()
        for intent_id in ids:
            self.assertIsNone(store.retry_intent(intent_id))

    def test_executor_never_retries_an_unknown_result_without_the_flag(self):
        self.enable_execution()
        self.rules.save(platform_id="p", group_id="g", rule_id="r", expected_version=1,
                        text="rule", enabled=True, execution_mode="auto",
                        actions=[{"type": "mute", "duration_mode": "strict", "severity_seconds": {"low": 60}}],
                        modified_by="admin")
        self.queue.enqueue(platform_id="p", group_id="g", message_id="m",
                           payload={"text": "hello", "sender_id": "sender"}, capacity=10)
        item = self.queue.claim("p", "g")
        detail = json.dumps({"proposal": {"action": "mute", "rule_id": "r", "rule_version": 2,
                                          "target_sender_id": "sender", "duration_seconds": 60}})
        self.assertTrue(self.queue.finish(item, status="proposed", detail=detail, rule_versions=(("r", 2),)))
        store = MuteExecutionStore(self.path)
        platform, executor = FakePlatform(), None
        executor = MuteExecutor(store, platform, sleep=lambda _: asyncio.sleep(0))
        self.assertEqual(asyncio.run(executor.execute(1, mode="auto")), "succeeded")
        self.assertEqual(asyncio.run(executor.execute(1, mode="auto")), "not_claimed")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE execution_intents SET status='unknown', attempts=1")
            db.commit()
        self.assertEqual(asyncio.run(executor.execute(1, mode="auto")), "not_claimed")
        self.assertEqual(len(platform.calls), 1)
        self.assertIsNotNone(store.retry_intent(1))
        self.assertEqual(asyncio.run(executor.execute(1, mode="auto", retry=True)), "succeeded")
        self.assertEqual(len(platform.calls), 2)


if __name__ == "__main__":
    unittest.main()

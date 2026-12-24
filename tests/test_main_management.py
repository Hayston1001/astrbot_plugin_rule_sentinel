"""Mocked plugin wiring tests; these do not load a running AstrBot instance."""

import importlib
import importlib.machinery
import importlib.util
import asyncio
import json
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock, patch
from test_message_entry import CommandFilter, CommandGroupFilter, RegexFilter, modules as command_modules


NO_RECORDS_FILTER = {"records_platform_id": "", "records_group_id": ""}


class MainManagementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(__file__).resolve().parent.parent
        package = types.ModuleType("sentinel_test_plugin")
        package.__path__ = [str(root)]
        astrbot = types.ModuleType("astrbot")
        astrbot.__spec__ = importlib.machinery.ModuleSpec("astrbot", None)
        api = types.ModuleType("astrbot.api")
        api.AstrBotConfig = dict
        api.logger = types.SimpleNamespace(info=lambda *args: None, error=lambda *args: None, warning=lambda *args: None, debug=lambda *args: None)
        star = types.ModuleType("astrbot.api.star")
        star.Context = object
        class Star:
            def __init__(self, context):
                self.context = context
        star.Star = Star
        event = types.ModuleType("astrbot.api.event")
        event.AstrMessageEvent = object
        event.filter = types.SimpleNamespace(EventMessageType=types.SimpleNamespace(GROUP_MESSAGE="group"),
                                              event_message_type=lambda *_args, **_kwargs: lambda handler: handler,
                                              on_llm_request=lambda: lambda handler: handler)
        components = types.ModuleType("astrbot.api.message_components")
        components.At = type("At", (), {})
        components.Plain = type("Plain", (), {})
        components.Reply = type("Reply", (), {})
        components.Image = type("Image", (), {})
        web = types.ModuleType("astrbot.api.web")
        self.request = types.SimpleNamespace(username="admin", query={}, headers={"content-type": "application/json"})
        async def body():
            return self.raw_body
        self.request.body = body
        self.raw_body = b"{}"
        web.request = self.request
        web.error_response = lambda message, status_code=400: {"error": message, "status_code": status_code}
        web.json_response = lambda data: {"data": data}
        core = types.ModuleType("astrbot.core")
        utils = types.ModuleType("astrbot.core.utils")
        paths = types.ModuleType("astrbot.core.utils.astrbot_path")
        paths.get_astrbot_plugin_data_path = lambda: self.temp.name
        modules = {"sentinel_test_plugin": package, "astrbot": astrbot, "astrbot.api": api,
                   "astrbot.api.star": star, "astrbot.api.web": web, "astrbot.api.event": event,
                   "astrbot.api.message_components": components, "astrbot.core": core,
                   "astrbot.core.utils": utils, "astrbot.core.utils.astrbot_path": paths}
        self.patch = patch.dict(sys.modules, modules)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(lambda: [sys.modules.pop(name, None) for name in list(sys.modules)
                                 if name.startswith("sentinel_test_plugin.")])
        self.module = importlib.import_module("sentinel_test_plugin.main")
        class Context:
            def __init__(self):
                self.routes = []
                self.registered_web_apis = self.routes
                official = types.SimpleNamespace(meta=lambda: types.SimpleNamespace(name="qq_official", id="qq1"))
                telegram = types.SimpleNamespace(meta=lambda: types.SimpleNamespace(name="telegram", id="tg"))
                self.platform_manager = types.SimpleNamespace(get_insts=lambda: [official, telegram])
            def register_web_api(self, *args):
                self.routes.append(args)
        self.context = Context()
        self.plugin = self.module.RuleSentinel(self.context, {"dashboard_admins": ["admin"]})
        await self.plugin.initialize()

    async def test_routes_and_confirmed_rule(self):
        self.assertEqual(len(self.context.routes), 42)
        names = {route[3] for route in self.context.routes}
        self.assertTrue({"pending-reviews", "review-close", "review-apply", "retry-action",
                         "execute-action", "execute-mute", "execute-rule", "confirm-pending-mute"} <= names)
        self.assertEqual([route[2] for route in self.context.routes if route[3] == "execute-rule"], [["POST"]])
        self.assertNotIn("pending-confirmations", names)
        self.assertEqual((await self.plugin.list_platforms())["data"], [{"id": "qq1", "type": "qq_official"}])
        fields = dict(platform_id="p", group_id="g", rule_id="r", expected_version=0,
                      text="rule", enabled=True, allowed_actions=["mute"], duration_mode="strict",
                      severity_seconds={"low": 30})
        self.raw_body = json.dumps(fields).encode()
        preview = (await self.plugin.preview_rule())["data"]
        self.raw_body = json.dumps(preview).encode()
        result = await self.plugin.confirm_rule()
        self.assertEqual(result["data"]["modified_by"], "admin")
        self.request.query = {"platform_id": "p", "group_id": "g"}
        self.assertEqual(len((await self.plugin.list_rules())["data"]), 1)
        self.request.query["rule_id"] = "r"
        self.assertEqual((await self.plugin.rule_history())["data"][0]["version"], 1)

    async def test_notification_recipient_lookup_is_authorized_and_read_only(self):
        from sentinel_test_plugin.sentinel import notification_recipients as recipients

        self.context.get_db = lambda: "db"
        response = {"recipients": [], "selected": None, "has_more": False}
        with patch.object(recipients, "find_notification_recipients", new=AsyncMock(return_value=response)) as lookup:
            for actor in ("", "api_key:synthetic"):
                self.request.username = actor
                self.assertEqual((await self.plugin.list_notification_recipients())["status_code"], 403)
                self.assertEqual((await self.plugin.get_notification_recipient_labels())["status_code"], 403)
            self.request.username = "admin"
            for query in ({"page": "0"}, {"page": "401"}, {"page": "1" * 500}, {"search": "x" * 256},
                          {"selected": "line\nbreak"}):
                self.request.query = query
                self.assertEqual((await self.plugin.list_notification_recipients())["status_code"], 400)
            lookup.assert_not_awaited()
            self.request.query = {"search": "  昵称 ", "page": "2", "selected": "tg:FriendMessage:u"}
            self.assertEqual((await self.plugin.list_notification_recipients())["data"], response)
            lookup.assert_awaited_once_with("db", {"qq1": "qq_official", "tg": "telegram"},
                                           search="昵称", page=2, selected="tg:FriendMessage:u")
            self.assertFalse(self.plugin.config["notification_targets"])
            self.raw_body = b'{"targets":["tg:GroupMessage:g"]}'
            self.assertEqual((await self.plugin.get_notification_recipient_labels())["status_code"], 400)
            self.raw_body = b'{"targets":["tg:FriendMessage:u","qq1:FriendMessage:u"]}'
            lookup.return_value = []
            self.assertEqual((await self.plugin.get_notification_recipient_labels())["data"], {"recipients": []})
            self.assertEqual(lookup.await_args.kwargs, {"page": None, "targets": ("tg:FriendMessage:u", "qq1:FriendMessage:u")})

    async def test_save_notification_recipients_roundtrip(self):
        targets = ["qq1:FriendMessage:admin", "tg:FriendMessage:admin"]
        self.raw_body = json.dumps({"notification_targets": targets, "notification_interval_seconds": 90}).encode()
        self.assertEqual((await self.plugin.save_settings())["data"]["settings"]["notification_targets"], targets)
        self.assertEqual(self.plugin.settings_store.load_or_migrate({})["notification_targets"], targets)
        self.raw_body = b'{"notification_targets":["qq1:GroupMessage:group"]}'
        self.assertEqual((await self.plugin.save_settings())["status_code"], 400)
        self.assertEqual((await self.plugin.get_settings())["data"]["notification_targets"], targets)

    async def test_test_notification_uses_saved_recipients_only(self):
        from sentinel_test_plugin.sentinel import notifications

        self.plugin.config["notification_targets"] = ["tg:FriendMessage:u"]
        self.plugin._notification_test_at = 0.0
        self.raw_body = b"{}"
        with patch.object(notifications, "send_test_notifications",
                          new=AsyncMock(return_value=["submitted", "unknown"])) as send:
            response = await self.plugin.test_notification()
        self.assertEqual(response["data"], {"submitted": 1, "failed": 0, "unknown": 1})
        audit = await asyncio.to_thread(self.plugin._queue.list_notifications)
        self.assertEqual([(row["code"], row["status"]) for row in audit],
                         [("test", "submitted"), ("test", "unknown")])
        send.assert_awaited_once()
        self.assertEqual(send.await_args.kwargs["targets"], ("tg:FriendMessage:u",))
        self.assertEqual((await self.plugin.test_notification())["status_code"], 429)
        self.plugin.config["notification_targets"] = []
        self.plugin._notification_test_at = 0.0
        self.assertEqual((await self.plugin.test_notification())["status_code"], 400)
        self.raw_body = b'{"targets":["tg:FriendMessage:other"]}'
        self.assertEqual((await self.plugin.test_notification())["status_code"], 400)
        self.request.username = ""
        self.raw_body = b"{}"
        self.plugin._notification_test_at = 0.0
        self.assertEqual((await self.plugin.test_notification())["status_code"], 403)

    async def test_action_rules_and_execution_status(self):
        fields = {"platform_id": "p", "group_id": "g", "rule_id": "reply", "expected_version": 0,
                  "text": "rule", "enabled": True, "execution_mode": "confirm", "actions": [
                      {"type": "reply", "template": "{sender_id}: {rule_id}"},
                      {"type": "recall"}]}
        self.raw_body = json.dumps(fields).encode()
        preview = await self.plugin.preview_rule()
        self.assertIn("data", preview)
        self.assertEqual(preview["data"]["fields"]["execution_mode"], "confirm")
        self.assertNotIn("default_action_mode", preview["data"])
        self.raw_body = json.dumps(preview["data"]).encode()
        saved = await self.plugin.confirm_rule()
        self.assertEqual(saved["data"]["actions"], fields["actions"])
        self.assertEqual(saved["data"]["execution_mode"], "confirm")
        self.request.query = {"platform_id": "p", "group_id": "g"}
        self.assertEqual((await self.plugin.list_rules())["data"][0]["execution_mode"], "confirm")
        self.request.query = {"platform_id": "p", "group_id": "g", "rule_id": "reply"}
        self.assertEqual((await self.plugin.rule_history())["data"][0]["execution_mode"], "confirm")
        legacy = {**fields, "rule_id": "legacy", "actions": [
            {"type": "reply", "mode": "auto", "template": "x"}, {"type": "recall", "mode": "confirm"}]}
        legacy.pop("execution_mode")
        self.raw_body = json.dumps(legacy).encode()
        legacy_preview = (await self.plugin.preview_rule())["data"]
        self.raw_body = json.dumps(legacy_preview).encode()
        migrated = (await self.plugin.confirm_rule())["data"]
        self.assertEqual(migrated["execution_mode"], "confirm")
        self.assertEqual(migrated["actions"], [{"type": "reply", "template": "x"}, {"type": "recall"}])
        bad = {**fields, "rule_id": "bad", "execution_mode": "sometimes"}
        self.raw_body = json.dumps(bad).encode()
        self.assertEqual((await self.plugin.preview_rule())["status_code"], 400)
        status = (await self.plugin.status())["data"]
        self.assertTrue(status["dry_run_only"])
        self.assertTrue(status["action_execution_enabled"])
        self.assertFalse(status["action_execution_available"])
        fields["actions"] = [{"type": "mute", "duration_mode": "strict",
                              "severity_seconds": {"low": 2592001}}]
        self.raw_body = json.dumps(fields).encode()
        self.assertEqual((await self.plugin.preview_rule())["status_code"], 400)

    async def test_save_cumulative_rule_with_explicit_minute_tiers(self):
        actions = [
            {"type": "recall"},
            {"type": "mute", "duration_mode": "cumulative",
             "window_seconds": 30 * 86400, "window_unit": 86400,
             "tiers_seconds": [60, 600, 3600], "tier_units": [60, 60, 60]},
        ]
        fields = {"platform_id": "p", "group_id": "g", "rule_id": "r", "expected_version": 0,
                  "text": "No advertising", "enabled": True, "execution_mode": "inherit", "actions": actions}
        self.raw_body = json.dumps(fields).encode()
        preview = await self.plugin.preview_rule()
        self.assertIn("data", preview)
        self.assertEqual(preview["data"]["default_action_mode"], "auto")
        self.raw_body = json.dumps(preview["data"]).encode()
        result = await self.plugin.confirm_rule()
        self.assertEqual(result["data"]["actions"], actions)
        self.assertEqual(result["data"]["execution_mode"], "inherit")
        self.request.query = {"platform_id": "p", "group_id": "g"}
        self.assertEqual((await self.plugin.list_rules())["data"][0]["actions"], actions)

    async def test_action_confirmation_accepts_only_id_and_dashboard_user(self):
        host = types.SimpleNamespace(mute_executor=object(), confirm_action=AsyncMock(return_value="succeeded"))
        self.plugin.host = host
        self.plugin.config["action_execution_enabled"] = True
        try:
            for body in ({"intent_id": 2, "target_sender_id": "other"}, {"intent_id": True}, {}, {"intent_id": -1}):
                self.raw_body = json.dumps(body).encode()
                self.assertEqual((await self.plugin.execute_mute())["status_code"], 400)
            self.raw_body = b'{"intent_id": 2}'
            self.request.username = "api_key:synthetic"
            self.assertEqual((await self.plugin.execute_mute())["status_code"], 403)
            self.request.username = "admin"
            result = (await self.plugin.execute_mute())["data"]
            self.assertEqual(result, {"status": "succeeded", "current_status": None, "reason_code": None})
            host.confirm_action.assert_awaited_once_with(2)
        finally:
            self.plugin.host = None

    async def test_overview_confirmation_only_dispatches_one_mute(self):
        host = types.SimpleNamespace(mute_executor=object(), confirm_single_mute=AsyncMock(return_value="succeeded"))
        self.plugin.host = host
        self.plugin.config["action_execution_enabled"] = True
        try:
            for body in ({"intent_id": 2, "action": "reply"}, {"intent_id": True}, {}, {"intent_id": -1}):
                self.raw_body = json.dumps(body).encode()
                self.assertEqual((await self.plugin.confirm_pending_mute())["status_code"], 400)
            self.raw_body = b'{"intent_id":2}'
            result = (await self.plugin.confirm_pending_mute())["data"]
            self.assertEqual(result["status"], "succeeded")
            host.confirm_single_mute.assert_awaited_once_with(2)
            host.confirm_single_mute.return_value = "not_claimed"
            with patch.object(self.plugin.management, "confirmation_state", return_value={
                    "status": "review", "reason_code": "intent_expired"}) as state:
                result = (await self.plugin.confirm_pending_mute())["data"]
            self.assertEqual(result, {"status": "not_claimed", "current_status": "review", "reason_code": "intent_expired"})
            state.assert_called_once_with("admin", 2)
        finally:
            self.plugin.host = None

    async def test_public_settings_do_not_expose_unknown_fields(self):
        self.plugin.config["unknown_secret"] = "saved-secret"
        result = await self.plugin.get_settings()
        self.assertNotIn("saved-secret", repr(result))
        self.assertNotIn("unknown_secret", result["data"])

    async def test_dashboard_users_allowed_but_api_key_and_anonymous_denied(self):
        self.request.query = {"platform_id": "p", "group_id": "g"}
        self.plugin.config["dashboard_admins"] = {"invalid": "legacy value ignored"}
        self.request.username = "member"
        self.assertEqual((await self.plugin.list_rules())["data"], [])
        self.assertEqual((await self.plugin.list_groups())["data"], [])
        for username in ("api_key:123", None, ""):
            self.request.username = username
            self.assertEqual((await self.plugin.list_rules())["status_code"], 403)
            self.assertEqual((await self.plugin.rule_history())["status_code"], 403)
            self.assertEqual((await self.plugin.preview_rule())["status_code"], 403)
            self.assertEqual((await self.plugin.status())["status_code"], 403)
            self.assertEqual((await self.plugin.list_notifications())["status_code"], 403)
            self.assertEqual((await self.plugin.list_platforms())["status_code"], 403)
            self.assertEqual((await self.plugin.list_groups())["status_code"], 403)
            self.assertEqual((await self.plugin.list_available_groups())["status_code"], 403)
            self.assertEqual((await self.plugin.get_available_group_name())["status_code"], 403)
            self.assertEqual((await self.plugin.register_group())["status_code"], 403)
            self.assertEqual((await self.plugin.save_group_alias())["status_code"], 403)
            self.assertEqual((await self.plugin.get_group_name())["status_code"], 403)
            self.assertEqual((await self.plugin.list_messages())["status_code"], 403)
            self.assertEqual((await self.plugin.pending_reviews())["status_code"], 403)
            self.assertEqual((await self.plugin.close_review_item())["status_code"], 403)
            self.assertEqual((await self.plugin.execute_mute())["status_code"], 403)
            self.assertEqual((await self.plugin.revoke_violation_count())["status_code"], 403)
            self.assertEqual((await self.plugin.confirm_pending_mute())["status_code"], 403)
            self.assertEqual((await self.plugin.stream_events())["status_code"], 403)
            self.assertEqual((await self.plugin.get_ui_state())["status_code"], 403)
            self.assertEqual((await self.plugin.save_ui_state())["status_code"], 403)
            self.assertEqual((await self.plugin.get_overview_layout())["status_code"], 403)
            self.assertEqual((await self.plugin.save_overview_layout())["status_code"], 403)
            self.assertEqual((await self.plugin.complete_quick_start())["status_code"], 403)
            self.assertEqual((await self.plugin.summary())["status_code"], 403)
            self.assertEqual((await self.plugin.get_settings())["status_code"], 403)
            self.assertEqual((await self.plugin.save_settings())["status_code"], 403)
            self.assertEqual((await self.plugin.set_group_monitoring())["status_code"], 403)
            self.assertEqual((await self.plugin.save_group_settings())["status_code"], 403)
            self.assertEqual((await self.plugin.list_providers())["status_code"], 403)
            self.assertEqual((await self.plugin.list_image_model_options())["status_code"], 403)

    async def test_image_model_options_report_declared_capability(self):
        providers = [
            types.SimpleNamespace(provider_config={"id": "no-vision", "modalities": ["text"]},
                                  get_model=lambda: "no-vision-model"),
            types.SimpleNamespace(provider_config={"id": "vision", "modalities": ["text", "image", "tool_use"]},
                                  get_model=lambda: "vision-model"),
            types.SimpleNamespace(provider_config={"id": "legacy", "modalities": []},
                                  get_model=lambda: "legacy-model"),
        ]
        self.context.get_all_providers = lambda: providers
        self.context.get_config = lambda: {"provider_settings": {
            "default_image_caption_provider_id": "vision"}}
        data = (await self.plugin.list_image_model_options())["data"]
        self.assertEqual([item["id"] for item in data["providers"]], ["vision", "legacy", "no-vision"])
        self.assertEqual(data["providers"][0]["image_capability"], "image")
        self.assertEqual(data["providers"][0]["tool_capability"], "tool_use")
        self.assertEqual(data["providers"][1]["image_capability"], "undeclared")
        self.assertEqual(data["providers"][2]["image_capability"], "no_image")
        self.assertEqual(data["framework_caption_provider_id"], "vision")

    async def test_group_settings_register_monitoring_and_platform_isolation(self):
        self.raw_body = json.dumps({"platform_id": "p1", "group_id": "g"}).encode()
        self.assertEqual((await self.plugin.register_group())["data"]["group_id"], "g")
        self.raw_body = json.dumps({"platform_id": "p1", "group_id": "g", "name": "group"}).encode()
        await self.plugin.save_group_alias()
        self.raw_body = json.dumps({"platform_id": "p1", "group_id": "g"}).encode()
        self.assertEqual((await self.plugin.register_group())["data"]["alias"], "group")
        self.raw_body = json.dumps({"platform_id": "p2", "group_id": "g", "overrides": {
            "model": {"backend": "llm", "model": "local"}, "execution_mode": "record",
            "llm_reason_language": "English", "context_messages": 6}}).encode()
        result = (await self.plugin.save_group_settings())["data"]["settings"]
        self.assertEqual(result["group_overrides"]["p2/g"]["model"]["model"], "local")
        self.assertEqual(result["group_overrides"]["p2/g"]["llm_reason_language"], "English")
        self.assertEqual(result["group_overrides"]["p2/g"]["context_messages"], 6)
        self.assertNotIn("p1/g", result["group_overrides"])
        self.assertNotIn("jev_api_key", result)
        self.raw_body = json.dumps({"platform_id": "p2", "group_id": "g", "enabled": True}).encode()
        self.assertIn("p2/g", (await self.plugin.set_group_monitoring())["data"]["settings"]["monitoring_groups"])
        self.raw_body = json.dumps({"platform_id": "p2", "group_id": "g", "enabled": False}).encode()
        self.assertNotIn("p2/g", (await self.plugin.set_group_monitoring())["data"]["settings"]["monitoring_groups"])
        self.raw_body = json.dumps({"platform_id": "p2", "group_id": "g", "overrides": {}}).encode()
        self.assertEqual((await self.plugin.save_group_settings())["data"]["settings"]["group_overrides"], {})
        groups = (await self.plugin.list_groups())["data"]
        self.assertEqual({(item["platform_id"], item["group_id"]) for item in groups}, {("p1", "g"), ("p2", "g")})
        for overrides in ({"model": None}, {"execution_mode": "invalid"}, {"protected_quote": 1},
                          {"llm_reason_language": None}, {"llm_reason_language": "English\ninvalid"},
                          {"context_messages": 101}, {"context_messages": True}, {"other": True}):
            self.raw_body = json.dumps({"platform_id": "p1", "group_id": "g", "overrides": overrides}).encode()
            self.assertEqual((await self.plugin.save_group_settings())["status_code"], 400)
        self.raw_body = b'{"platform_id":"p1","group_id":"g","overrides":{},"overrides":{}}'
        self.assertEqual((await self.plugin.save_group_settings())["status_code"], 400)
        self.raw_body = json.dumps({"platform_id": "__rule_sentinel_system__", "group_id": "g"}).encode()
        self.assertEqual((await self.plugin.register_group())["status_code"], 400)

    async def test_group_chat_disclosure_roundtrip(self):
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"chat_query_inherit":false,"chat_show_rules":true,"chat_show_mute_target":true}}'
        result = await self.plugin.save_group_settings()
        self.assertEqual(result["data"]["settings"]["group_overrides"]["p/g"],
                         {"chat_query_inherit": False, "chat_show_rules": True, "chat_show_mute_target": True})
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"chat_show_rules":1}}'
        self.assertEqual((await self.plugin.save_group_settings())["status_code"], 400)
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"chat_query_items":[]}}'
        result = await self.plugin.save_group_settings()
        self.assertEqual(result["data"]["settings"]["group_overrides"]["p/g"],
                         {"chat_query_inherit": False, "chat_query_items": []})
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"chat_query_items":["mute_target"]}}'
        self.assertEqual((await self.plugin.save_group_settings())["status_code"], 400)

    async def test_no_action_reason_setting_roundtrip_and_invalid_input(self):
        self.assertTrue((await self.plugin.get_settings())["data"]["llm_no_action_reason_enabled"])
        self.raw_body = b'{"llm_no_action_reason_enabled":false}'
        result = await self.plugin.save_settings()
        self.assertFalse(result["data"]["settings"]["llm_no_action_reason_enabled"])
        self.assertFalse((await self.plugin.get_settings())["data"]["llm_no_action_reason_enabled"])
        for value in (None, 0, 1, "false"):
            self.raw_body = json.dumps({"llm_no_action_reason_enabled": value}).encode()
            self.assertEqual((await self.plugin.save_settings())["status_code"], 400)
        self.assertFalse(self.plugin.config["llm_no_action_reason_enabled"])

    async def test_context_messages_global_roundtrip_and_group_override(self):
        self.assertEqual((await self.plugin.get_settings())["data"]["context_messages"], 0)
        self.raw_body = b'{"context_messages":40}'
        result = await self.plugin.save_settings()
        self.assertEqual(result["data"]["settings"]["context_messages"], 40)
        self.assertEqual(self.plugin.config["context_messages"], 40)
        for value in (101, -1, True, "3", None):
            self.raw_body = json.dumps({"context_messages": value}).encode()
            self.assertEqual((await self.plugin.save_settings())["status_code"], 400)
        self.assertEqual(self.plugin.config["context_messages"], 40)
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"context_messages":0}}'
        result = await self.plugin.save_group_settings()
        self.assertEqual(result["data"]["settings"]["group_overrides"]["p/g"], {"context_messages": 0})

    async def test_reply_defaults_are_saved_without_restarting_monitoring(self):
        defaults = (await self.plugin.get_settings())["data"]
        self.assertIs(defaults["reply_quote"], True)
        self.assertIs(defaults["reply_mention_sender"], False)
        self.raw_body = b'{"reply_quote":false,"reply_mention_sender":true}'
        with (patch.object(self.plugin, "_stop_monitoring", side_effect=AssertionError("unexpected stop")),
              patch.object(self.plugin, "_start_monitoring", side_effect=AssertionError("unexpected start"))):
            result = await self.plugin.save_settings()
        self.assertIs(result["data"]["settings"]["reply_quote"], False)
        self.assertIs(result["data"]["settings"]["reply_mention_sender"], True)
        self.raw_body = b'{"reply_mention_sender":"false"}'
        self.assertEqual((await self.plugin.save_settings())["status_code"], 400)

    async def test_shared_count_groups_require_disjoint_rules_from_the_same_group(self):
        for rule_id in ("a", "b", "c", "d", "strict", "other"):
            self.plugin.management.rules.save(
                platform_id="p", group_id="g2" if rule_id == "other" else "g", rule_id=rule_id,
                text="Rule", enabled=False, actions=[] if rule_id == "strict" else [{"type": "mute", "mode": "auto",
                    "duration_mode": "cumulative", "window_seconds": 86400, "tiers_seconds": [60]}],
                expected_version=0, modified_by="admin",
            )

        async def save(**payload):
            self.raw_body = json.dumps({"platform_id": "p", "group_id": "g", **payload}).encode()
            return await self.plugin.save_group_settings()

        first = {"name": "", "rule_ids": ["a", "b"]}
        second = {"name": "", "rule_ids": ["c", "d"]}
        for groups in ([first, {**second, "rule_ids": ["b", "c"]}],
                       [first, {**second, "rule_ids": ["c", "other"]}],
                       [first, {**second, "rule_ids": ["c", "strict"]}]):
            self.assertEqual((await save(expected_groups=[], shared_violation_groups=groups))["status_code"], 400)
        await save(overrides={"execution_mode": "record", "llm_reason_language": "English"})
        saved = [first, second]
        result = await save(expected_groups=[], shared_violation_groups=saved)
        self.assertEqual(result["data"]["settings"]["group_overrides"]["p/g"], {
            "execution_mode": "record", "llm_reason_language": "English", "shared_violation_groups": saved})
        result = await save(overrides={"execution_mode": "execute"})
        self.assertEqual(result["data"]["settings"]["group_overrides"]["p/g"], {
            "execution_mode": "execute", "shared_violation_groups": saved})
        self.assertEqual((await save(overrides={"shared_violation_groups": []}))["status_code"], 400)
        self.assertEqual((await save(expected_groups=[], shared_violation_groups=[]))["status_code"], 409)
        self.assertEqual(self.plugin.config["group_overrides"]["p/g"]["shared_violation_groups"], saved)
        self.plugin.management.rules.save(
            platform_id="p", group_id="g", rule_id="a", text="Rule", enabled=False, actions=[],
            expected_version=1, modified_by="admin",
        )
        renamed = [{**first, "name": "推广"}, second]
        result = await save(expected_groups=saved, shared_violation_groups=renamed)
        self.assertEqual(result["data"]["settings"]["group_overrides"]["p/g"]["shared_violation_groups"], renamed)
        result = await save(expected_groups=renamed, shared_violation_groups=[])
        self.assertEqual(result["data"]["settings"]["group_overrides"]["p/g"], {"execution_mode": "execute"})

    async def test_event_stream_invalid_scope_and_limit(self):
        for query in ({}, {"platform_id": "p", "group_id": " "},
                      {"platform_id": "x" * 129, "group_id": "g"}):
            self.request.query = query
            self.assertEqual((await self.plugin.stream_events())["status_code"], 400)
        for _ in range(4):
            self.plugin._event_hub.subscribe("p", "g")
        self.request.query = {"platform_id": "p", "group_id": "g"}
        self.assertEqual((await self.plugin.stream_events())["status_code"], 429)
        self.plugin._event_hub.close()

    @unittest.skipUnless(importlib.util.find_spec("starlette"), "Starlette is unavailable")
    async def test_event_stream_disconnect_cleans_subscription(self):
        self.request.query = {"platform_id": "p", "group_id": "g"}
        response = await self.plugin.stream_events()
        self.assertEqual(len(self.plugin._event_hub.subscribers), 1)
        async def receive():
            return {"type": "http.disconnect"}
        async def send(message):
            pass
        await response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send)
        self.assertEqual(len(self.plugin._event_hub.subscribers), 0)

    async def test_ui_state_round_trip_is_user_scoped_and_survives_reload(self):
        self.assertIsNone((await self.plugin.get_ui_state())["data"])
        first = {"platform_id": "p", "group_id": "g"}
        self.raw_body = json.dumps(first).encode()
        self.assertEqual((await self.plugin.save_ui_state())["data"], first)
        self.request.username = "other"
        self.assertIsNone((await self.plugin.get_ui_state())["data"])
        second = {"platform_id": "other-platform", "group_id": "other-group"}
        self.raw_body = json.dumps(second).encode()
        self.assertEqual((await self.plugin.save_ui_state())["data"], second)
        self.request.username = "admin"
        self.assertEqual((await self.plugin.get_ui_state())["data"], {**first, "active_tab": "status", **NO_RECORDS_FILTER})
        other_plugin = self.module.RuleSentinel(self.context, {})
        await other_plugin.initialize()
        try:
            self.assertEqual((await other_plugin.get_ui_state())["data"], {**first, "active_tab": "status", **NO_RECORDS_FILTER})
        finally:
            await other_plugin.terminate()

    async def test_overview_endpoints_require_valid_json_and_keep_user_layouts_separate(self):
        self.assertEqual((await self.plugin.get_overview_layout())["data"], {"cards": []})
        self.raw_body = b'{"cards":[{"id":"pending","width":"full","visible":true}]}'
        saved = (await self.plugin.save_overview_layout())["data"]
        self.assertEqual((await self.plugin.get_overview_layout())["data"], saved)
        self.request.username = "other"
        self.assertEqual((await self.plugin.get_overview_layout())["data"], {"cards": []})
        self.request.username = "admin"
        self.raw_body = b'{"cards":[],"cards":[]}'
        self.assertEqual((await self.plugin.save_overview_layout())["status_code"], 400)
        self.assertEqual((await self.plugin.get_overview_layout())["data"], saved)
        self.request.query = {"all_groups": "true"}
        self.assertEqual((await self.plugin.pending_reviews())["data"]["total_actions"], 0)
        self.request.query = {"all_groups": "true", "group_id": "g"}
        self.assertEqual((await self.plugin.pending_reviews())["status_code"], 400)

    async def test_ui_tab_and_group_choices_are_independent_and_user_scoped(self):
        self.raw_body = b'{"active_tab":"settings"}'
        self.assertEqual((await self.plugin.save_ui_state())["data"], {"active_tab": "settings"})
        self.assertEqual((await self.plugin.get_ui_state())["data"],
                         {"platform_id": "", "group_id": "", "active_tab": "settings", **NO_RECORDS_FILTER})
        self.raw_body = b'{"platform_id":"p","group_id":"g"}'
        self.assertEqual((await self.plugin.save_ui_state())["data"], {"platform_id": "p", "group_id": "g"})
        self.assertEqual((await self.plugin.get_ui_state())["data"],
                         {"platform_id": "p", "group_id": "g", "active_tab": "settings", **NO_RECORDS_FILTER})
        self.request.username = "other"
        self.assertIsNone((await self.plugin.get_ui_state())["data"])
        self.raw_body = b'{"active_tab":"rules"}'
        self.assertEqual((await self.plugin.save_ui_state())["data"], {"active_tab": "rules"})
        self.request.username = "admin"
        other_plugin = self.module.RuleSentinel(self.context, {})
        await other_plugin.initialize()
        try:
            self.assertEqual((await other_plugin.get_ui_state())["data"],
                             {"platform_id": "p", "group_id": "g", "active_tab": "settings", **NO_RECORDS_FILTER})
        finally:
            await other_plugin.terminate()

    async def test_quick_start_completion_is_validated_and_persistent(self):
        self.assertFalse((await self.plugin.get_settings())["data"]["quick_start_completed"])
        for raw in (b'{"completed":true}', b'{"x":1,"x":2}', b'[]'):
            self.raw_body = raw
            self.assertEqual((await self.plugin.complete_quick_start())["status_code"], 400)
        self.raw_body = b'{}'
        self.assertEqual((await self.plugin.complete_quick_start())["data"], {"completed": False})
        self.plugin.config["decision_backend"] = "llm"
        self.plugin.config["llm_provider_id"] = "model-a"
        self.plugin.config["monitoring_groups"] = ["p/g"]
        self.assertEqual((await self.plugin.complete_quick_start())["data"], {"completed": False})
        await asyncio.to_thread(self.plugin._rules.save, platform_id="p", group_id="g", rule_id="r",
                                expected_version=0, text="rule", enabled=True, modified_by="admin",
                                allowed_actions=["mute"], duration_mode="strict", severity_seconds={"low": 30})
        self.assertEqual((await self.plugin.complete_quick_start())["data"], {"completed": True})
        self.plugin.config["llm_provider_id"] = ""
        self.request.username = "another-admin"
        self.assertTrue((await self.plugin.get_settings())["data"]["quick_start_completed"])
        self.assertEqual((await self.plugin.complete_quick_start())["data"], {"completed": True})
        other_plugin = self.module.RuleSentinel(self.context, {})
        await other_plugin.initialize()
        try:
            self.assertTrue((await other_plugin.get_settings())["data"]["quick_start_completed"])
        finally:
            await other_plugin.terminate()

    async def test_unavailable_quick_start_state_does_not_block_settings(self):
        with patch.object(self.plugin.management, "quick_start_completed", side_effect=RuntimeError):
            settings = (await self.plugin.get_settings())["data"]
        self.assertIsNone(settings["quick_start_completed"])
        self.assertIn("decision_backend", settings)

    async def test_group_names_are_scoped_persistent_and_validated(self):
        self.raw_body = json.dumps({"platform_id": "qq1", "group_id": "g", "name": "测试群"}).encode()
        result = (await self.plugin.save_group_alias())["data"]
        self.assertEqual(result["alias"], "测试群")
        self.raw_body = json.dumps({"platform_id": "other", "group_id": "g", "name": "另一个群"}).encode()
        await self.plugin.save_group_alias()
        groups = (await self.plugin.list_groups())["data"]
        self.assertEqual({(item["platform_id"], item["alias"]) for item in groups},
                         {("qq1", "测试群"), ("other", "另一个群")})
        for invalid in ({"platform_id": "qq1", "group_id": "g", "name": "x" * 101},
                        {"platform_id": "qq1", "group_id": "g", "name": "bad\nname"},
                        {"platform_id": "qq1", "group_id": "g", "name": "x", "username": "other"}):
            self.raw_body = json.dumps(invalid).encode()
            self.assertEqual((await self.plugin.save_group_alias())["status_code"], 400)
        self.raw_body = b'{"platform_id":"qq1","group_id":"g","name":"a","name":"b"}'
        self.assertEqual((await self.plugin.save_group_alias())["status_code"], 400)
        self.raw_body = json.dumps({"platform_id": "qq1", "group_id": "g", "name": ""}).encode()
        self.assertEqual((await self.plugin.save_group_alias())["data"]["alias"], "")
        other = self.module.RuleSentinel(self.context, {})
        await other.initialize()
        try:
            self.assertEqual(len((await other.list_groups())["data"]), 2)
        finally:
            await other.terminate()

    async def test_group_name_lookup_uses_official_platform_and_preserves_alias(self):
        self.raw_body = json.dumps({"platform_id": "qq1", "group_id": "g", "name": "备注"}).encode()
        await self.plugin.save_group_alias()
        self.raw_body = json.dumps({"platform_id": "qq1", "group_id": "g"}).encode()
        request_name = AsyncMock(return_value={"group_name": "QQ 群名"})
        official = types.SimpleNamespace(meta=lambda: types.SimpleNamespace(name="qq_official", id="qq1"),
                                         get_client=lambda: types.SimpleNamespace(api=types.SimpleNamespace(
                                             _http=types.SimpleNamespace(request=request_name))))
        self.context.platform_manager.get_insts = lambda: [official]
        botpy = types.ModuleType("botpy")
        http = types.ModuleType("botpy.http")
        http.Route = lambda method, path, **kwargs: (method, path, kwargs)
        with patch.dict(sys.modules, {"botpy": botpy, "botpy.http": http}):
            result = (await self.plugin.get_group_name())["data"]
        self.assertEqual((result["alias"], result["platform_name"]), ("备注", "QQ 群名"))
        request_name.assert_awaited_once_with(("GET", "/v2/groups/{group_openid}/info", {"group_openid": "g"}))
        request_name.side_effect = RuntimeError("private platform error")
        with patch.dict(sys.modules, {"botpy": botpy, "botpy.http": http}):
            self.assertEqual((await self.plugin.get_group_name())["status_code"], 502)
        self.assertEqual((await self.plugin.list_groups())["data"][0]["platform_name"], "QQ 群名")
        for group_id in ("../other", "a/b", "a%2fb", "a?x=y", "..", "x" * 129):
            self.raw_body = json.dumps({"platform_id": "qq1", "group_id": group_id}).encode()
            self.assertEqual((await self.plugin.get_group_name())["status_code"], 400)

    async def test_available_groups_and_name_lookup_do_not_register_or_enable_monitoring(self):
        group_id = "a" * 32
        request_name = AsyncMock(return_value={"group_name": "QQ 群名"})
        official = types.SimpleNamespace(meta=lambda: types.SimpleNamespace(name="qq_official", id="qq1"),
            _session_scene={group_id: "group", "ignored": "friend"},
            get_client=lambda: types.SimpleNamespace(api=types.SimpleNamespace(
                _http=types.SimpleNamespace(request=request_name))))
        self.context.platform_manager.get_insts = lambda: [official]
        self.assertIsNone(self.plugin.host)
        available = (await self.plugin.list_available_groups())["data"]
        self.assertEqual(available["groups"], [{"platform_id": "qq1", "group_id": group_id, "name": ""}])
        self.assertFalse(available["history_available"])
        self.assertEqual((await self.plugin.list_groups())["data"], [])
        self.raw_body = json.dumps({"platform_id": "qq1", "group_id": group_id}).encode()
        botpy = types.ModuleType("botpy")
        http = types.ModuleType("botpy.http")
        http.Route = lambda method, path, **kwargs: (method, path, kwargs)
        with patch.dict(sys.modules, {"botpy": botpy, "botpy.http": http}):
            first = (await self.plugin.get_available_group_name())["data"]
            second = (await self.plugin.get_available_group_name())["data"]
        self.assertEqual(first["name"], "QQ 群名")
        self.assertEqual(second, first)
        request_name.assert_awaited_once()
        self.assertEqual((await self.plugin.list_groups())["data"], [])
        self.assertEqual(self.plugin.config["monitoring_groups"], [])
        self.assertIsNone(self.plugin.host)
        registered = (await self.plugin.register_group())["data"]
        self.assertEqual(registered["platform_name"], "QQ 群名")
        self.assertEqual(self.plugin.config["monitoring_groups"], [])
        request_name.assert_awaited_once()

    async def test_available_name_rejects_invalid_input_and_hides_errors(self):
        self.raw_body = b'{"platform_id":"qq1","group_id":"../bad"}'
        self.assertEqual((await self.plugin.get_available_group_name())["status_code"], 400)
        self.raw_body = b'{"platform_id":"qq1","group_id":"g","group_id":"g"}'
        self.assertEqual((await self.plugin.get_available_group_name())["status_code"], 400)
        request_name = AsyncMock(side_effect=RuntimeError("private platform error"))
        official = types.SimpleNamespace(meta=lambda: types.SimpleNamespace(name="qq_official", id="qq1"),
            get_client=lambda: types.SimpleNamespace(api=types.SimpleNamespace(
                _http=types.SimpleNamespace(request=request_name))))
        self.context.platform_manager.get_insts = lambda: [official]
        self.raw_body = b'{"platform_id":"qq1","group_id":"g"}'
        botpy = types.ModuleType("botpy")
        http = types.ModuleType("botpy.http")
        http.Route = lambda method, path, **kwargs: (method, path, kwargs)
        with patch.dict(sys.modules, {"botpy": botpy, "botpy.http": http}):
            result = await self.plugin.get_available_group_name()
            self.assertEqual((await self.plugin.get_available_group_name())["status_code"], 502)
        self.assertEqual(result["status_code"], 502)
        self.assertNotIn("private", repr(result))
        request_name.assert_awaited_once()
        self.plugin._group_name_cache[("qq1", "g")] = (self.module.time.monotonic() - 3, None)
        self.plugin._group_name_last_request["qq1"] = self.module.time.monotonic() - 3
        request_name.side_effect = None
        request_name.return_value = {"group_name": "重试成功"}
        with patch.dict(sys.modules, {"botpy": botpy, "botpy.http": http}):
            self.assertEqual((await self.plugin.get_available_group_name())["data"]["name"], "重试成功")
        self.assertEqual(request_name.await_count, 2)

    async def test_concurrent_available_name_requests_share_one_platform_call(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def lookup(_route):
            started.set()
            await release.wait()
            return {"group_name": "QQ 群名"}
        request_name = AsyncMock(side_effect=lookup)
        official = types.SimpleNamespace(meta=lambda: types.SimpleNamespace(name="qq_official", id="qq1"),
            get_client=lambda: types.SimpleNamespace(api=types.SimpleNamespace(
                _http=types.SimpleNamespace(request=request_name))))
        self.context.platform_manager.get_insts = lambda: [official]
        self.raw_body = b'{"platform_id":"qq1","group_id":"g"}'
        botpy = types.ModuleType("botpy")
        http = types.ModuleType("botpy.http")
        http.Route = lambda method, path, **kwargs: (method, path, kwargs)
        with patch.dict(sys.modules, {"botpy": botpy, "botpy.http": http}):
            first = asyncio.create_task(self.plugin.get_available_group_name())
            await asyncio.wait_for(started.wait(), timeout=2)
            second = asyncio.create_task(self.plugin.get_available_group_name())
            await asyncio.sleep(0)
            release.set()
            results = await asyncio.wait_for(asyncio.gather(first, second), timeout=2)
        self.assertEqual([result["data"]["name"] for result in results], ["QQ 群名", "QQ 群名"])
        request_name.assert_awaited_once()

    async def test_register_uses_discovered_name_without_overwriting_existing_name(self):
        candidate = {"platform_id": "qq1", "group_id": "g", "name": "会话群名"}
        result = {"groups": [candidate], "platforms_available": True, "history_available": True, "truncated": False}
        with patch.object(self.module, "discover_groups", new=AsyncMock(return_value=result)):
            await self.plugin.list_available_groups()
        self.raw_body = b'{"platform_id":"qq1","group_id":"g"}'
        self.assertEqual((await self.plugin.register_group())["data"]["platform_name"], "会话群名")
        self.raw_body = json.dumps({"platform_id": "qq1", "group_id": "g", "name": "我的备注"}).encode()
        await self.plugin.save_group_alias()
        candidate["name"] = "新的会话群名"
        with patch.object(self.module, "discover_groups", new=AsyncMock(return_value=result)):
            await self.plugin.list_available_groups()
        self.raw_body = b'{"platform_id":"qq1","group_id":"g"}'
        registered = (await self.plugin.register_group())["data"]
        self.assertEqual((registered["alias"], registered["platform_name"]), ("我的备注", "会话群名"))

    async def test_ui_state_rejects_invalid_payload_and_overlong_ids(self):
        cases = ({}, {"platform_id": "p"}, {"platform_id": "p", "group_id": "g", "username": "other"},
                  {"platform_id": " ", "group_id": "g"}, {"platform_id": "p", "group_id": None},
                  {"platform_id": "", "group_id": "g"}, {"platform_id": "p", "group_id": ""},
                  {"platform_id": "p" * 129, "group_id": "g"}, {"platform_id": "p", "group_id": "g" * 129},
                  {"active_tab": ""}, {"active_tab": "unknown"}, {"active_tab": None},
                  {"active_tab": []}, {"active_tab": "records", "username": "other"},
                  {"platform_id": "p", "group_id": "g", "active_tab": "status"})
        for body in cases:
            with self.subTest(body=body):
                self.raw_body = json.dumps(body).encode()
                self.assertEqual((await self.plugin.save_ui_state())["status_code"], 400)
        self.raw_body = b'{"platform_id":"p","platform_id":"p","group_id":"g"}'
        self.assertEqual((await self.plugin.save_ui_state())["status_code"], 400)
        self.raw_body = b"x" * (self.module.MAX_BODY_BYTES + 1)
        self.assertEqual((await self.plugin.save_ui_state())["status_code"], 400)
        self.raw_body = b'{"platform_id":' + b'[' * 65 + b'0' + b']' * 65 + b',"group_id":"g"}'
        self.assertEqual((await self.plugin.save_ui_state())["status_code"], 400)
        self.raw_body = b'{"platform_id":"p","group_id":"g"}'
        self.request.headers = {"content-type": "text/plain"}
        self.assertEqual((await self.plugin.save_ui_state())["status_code"], 400)
        self.request.headers = {"content-type": "application/json"}
        self.raw_body = json.dumps({"platform_id": "p" * 128, "group_id": "g" * 128}).encode()
        self.assertEqual((await self.plugin.save_ui_state())["data"]["group_id"], "g" * 128)
        self.raw_body = b'{"platform_id":"","group_id":""}'
        self.assertEqual((await self.plugin.save_ui_state())["data"], {"platform_id": "", "group_id": ""})
        self.assertEqual((await self.plugin.get_ui_state())["data"],
                         {"platform_id": "", "group_id": "", "active_tab": "status", **NO_RECORDS_FILTER})

    async def test_all_groups_records_keep_scope_pagination_and_exclude_system(self):
        queue = self.plugin.management.queue
        for platform, group, message in (("p1", "g", "same"), ("p2", "g", "same"),
                                         ("p1", "other", "new"), ("p1", "g", "same"),
                                         ("__rule_sentinel_system__", "__ingress_overflow__", "system")):
            queue.record_skip(platform_id=platform, group_id=group, message_id=message, reason="skip")
        self.request.query = {"all_groups": "true", "limit": "2"}
        first = (await self.plugin.list_messages())["data"]
        self.assertEqual([(row["platform_id"], row["group_id"], row["message_id"]) for row in first],
                         [("p1", "g", "same"), ("p1", "other", "new")])
        self.assertEqual(len(first[0]["events"]), 2)
        self.request.query["before_id"] = str(first[-1]["id"])
        second = (await self.plugin.list_messages())["data"]
        self.assertEqual([(row["platform_id"], row["group_id"], row["message_id"]) for row in second], [("p2", "g", "same")])
        self.assertEqual(len(second[0]["events"]), 1)
        self.request.query = {"all_groups": "true"}
        summary = (await self.plugin.summary())["data"]
        self.assertEqual(summary["total_messages"], 3)
        self.assertEqual(summary["recent_24h"]["messages"], 3)
        for query in ({"all_groups": "false"}, {"all_groups": "true", "platform_id": "p1"},
                      {"all_groups": "true", "group_id": "g"}):
            self.request.query = query
            self.assertEqual((await self.plugin.list_messages())["status_code"], 400)
            self.assertEqual((await self.plugin.summary())["status_code"], 400)
            self.assertEqual((await self.plugin.stream_events())["status_code"], 400)
        self.request.query = {"all_groups": "true"}
        self.request.username = "api_key:synthetic"
        self.assertEqual((await self.plugin.list_messages())["status_code"], 403)
        self.assertEqual((await self.plugin.summary())["status_code"], 403)
        self.assertEqual((await self.plugin.stream_events())["status_code"], 403)

    async def test_groups_union_counts_latest_activity_without_limit(self):
        rules = self.plugin.management.rules
        queue = self.plugin.management.queue
        for group in ("rules-only", "both"):
            for rule in ("r1", "r2"):
                fields = dict(platform_id="p", group_id=group, rule_id=rule, expected_version=0,
                              text="rule", enabled=True, allowed_actions=["mute"], duration_mode="strict",
                              severity_seconds={"low": 30}, modified_by="admin")
                rules.save(**fields)
                if rule == "r1":
                    rules.save(**{**fields, "expected_version": 1})
        queue.record_skip(platform_id="p", group_id="both", message_id="m", reason="skipped")
        queue.record_skip(platform_id="other", group_id="audit-only", message_id="m", reason="skipped")
        queue.record_skip(platform_id="__rule_sentinel_system__", group_id="__ingress_overflow__", message_id="m", reason="skipped")
        with closing(sqlite3.connect(queue.path)) as db:
            db.execute("UPDATE dry_run_events SET created_at='2026-01-02T00:00:00Z' WHERE group_id='both'")
            db.execute("UPDATE dry_run_events SET created_at='2026-01-03T00:00:00Z' WHERE group_id='audit-only'")
            db.commit()
        result = (await self.plugin.list_groups())["data"]
        self.assertEqual(result, [
            {"platform_id": "other", "group_id": "audit-only", "rule_count": 0, "last_activity": "2026-01-03T00:00:00Z", "alias": "", "platform_name": ""},
            {"platform_id": "p", "group_id": "both", "rule_count": 2, "last_activity": "2026-01-02T00:00:00Z", "alias": "", "platform_name": ""},
            {"platform_id": "p", "group_id": "rules-only", "rule_count": 2, "last_activity": None, "alias": "", "platform_name": ""},
        ])
        for index in range(60):
            queue.record_skip(platform_id="p", group_id=f"g{index:02}", message_id="m", reason="skipped")
        result = (await self.plugin.list_groups())["data"]
        self.assertEqual(len(result), 63)
        self.assertTrue(any(row["group_id"] == "rules-only" for row in result))

    async def test_group_list_includes_monitoring_and_override_only_groups(self):
        self.plugin.config["monitoring_groups"] = ["p1/monitor-only"]
        self.plugin.config["group_overrides"] = {"p2/override-only": {"execution_mode": "record"}}
        groups = (await self.plugin.list_groups())["data"]
        self.assertEqual({(item["platform_id"], item["group_id"]) for item in groups},
                         {("p1", "monitor-only"), ("p2", "override-only")})
        self.assertTrue(all(item["rule_count"] == 0 and item["last_activity"] is None for item in groups))

    async def test_summary_counts_latest_per_message_and_bounds(self):
        path = self.plugin.management.queue.path
        with closing(sqlite3.connect(path)) as db:
            for group, message, status, detail, timestamp in (
                ("g", "one", "started", "{}", "2020-01-01T00:00:00Z"),
                ("g", "one", "proposed", '{"model_latency_ms": 12}', None),
                ("g", "two", "no_action", '{"model_latency_ms": 20}', None),
                ("g", "old", "skipped", "{}", "2020-01-01T00:00:00Z"),
                ("other", "one", "failed", "{}", None),
            ):
                db.execute("""INSERT INTO dry_run_events(platform_id,group_id,message_id,status,detail,created_at)
                    VALUES ('p',?,?,?,?,COALESCE(?,strftime('%Y-%m-%dT%H:%M:%fZ','now')))""",
                    (group, message, status, detail, timestamp))
            db.commit()
        self.request.query = {"platform_id": "p", "group_id": "g"}
        result = (await self.plugin.summary())["data"]
        self.assertEqual(result["total_messages"], 3)
        self.assertEqual(result["status_counts"], {"proposed": 1, "no_action": 1, "skipped": 1})
        self.assertEqual(result["recent_24h"], {"messages": 2, "proposed": 1, "no_action": 1, "failed": 0, "review": 0})
        self.assertEqual(result["latency_p95_ms"], 20)
        self.assertFalse(result["truncated"])
        with closing(sqlite3.connect(path)) as db:
            db.execute("""INSERT INTO dry_run_events(platform_id,group_id,message_id,status,detail)
                          VALUES ('p','g','two','started','{}')""")
            db.commit()
        latest = (await self.plugin.summary())["data"]
        self.assertEqual(latest["total_messages"], 3)
        self.assertEqual(latest["status_counts"], {"proposed": 1, "started": 1, "skipped": 1})
        self.assertEqual(latest["recent_24h"]["no_action"], 0)
        self.assertEqual(latest["latency_p95_ms"], 12)
        queue_module = sys.modules["sentinel_test_plugin.sentinel.dry_run_queue"]
        with patch.object(queue_module, "SUMMARY_LIMIT", 2):
            result = (await self.plugin.summary())["data"]
        self.assertTrue(result["truncated"])
        self.assertEqual((result["total_messages"], result["limit"]), (2, 2))
        for query in ({}, {"platform_id": "p", "group_id": ""},
                      {"platform_id": "x" * 129, "group_id": "g"}):
            self.request.query = query
            self.assertEqual((await self.plugin.summary())["status_code"], 400)

    async def test_unconfigured_model_keeps_monitoring_stopped_and_settings_editable(self):
        status = (await self.plugin.status())["data"]
        self.assertEqual(status["monitoring"], "disabled")
        self.assertEqual(status["start_error"], "model_not_configured")
        self.assertEqual(status["backend"], "llm")
        self.assertNotIn("configured_enabled", status)
        self.assertTrue(status["action_execution_enabled"])
        self.assertFalse(status["action_execution_available"])
        self.assertEqual((await self.plugin.get_settings())["data"]["llm_provider_id"], "")
        self.assertNotIn("monitoring_enabled", (await self.plugin.get_settings())["data"])
        self.raw_body = b'{"monitoring_enabled":false}'
        self.assertEqual((await self.plugin.save_settings())["status_code"], 400)
        self.assertIsNone(self.plugin.host)
        self.assertIsNone(self.plugin.intake)
        await self.plugin.capture_group_message(None)
        self.raw_body = b'{"message_retention_days": 10}'
        result = await self.plugin.save_settings()
        self.assertEqual(result["data"]["start_error"], "model_not_configured")
        self.assertEqual(result["data"]["settings"]["message_retention_days"], 10)
        self.raw_body = b'{"platform_id":"p","group_id":"g","enabled":true}'
        self.assertEqual((await self.plugin.set_group_monitoring())["data"]["start_error"], "model_not_configured")
        host = types.SimpleNamespace(intake=object(), mute_executor=object(), start=AsyncMock(), close=AsyncMock())
        with patch.object(self.module, "DryRunHost", return_value=host):
            result = await self.plugin._change_settings({"decision_backend": "llm", "llm_provider_id": "model"})
            self.assertEqual(result["monitoring"], "dry_run")
            self.assertIsNone(result["start_error"])
            self.assertTrue((await self.plugin.status())["data"]["action_execution_available"])
            host.start.assert_awaited_once()
            await self.plugin._stop_monitoring()
            host.close.assert_awaited_once()

    async def test_legacy_unselected_backend_does_not_activate_a_saved_provider(self):
        with patch.object(self.module, "DryRunHost") as host_factory:
            result = await self.plugin._change_settings({"decision_backend": "", "llm_provider_id": "old-provider"})
            self.assertEqual(result["start_error"], "model_not_configured")
            self.assertEqual((await self.plugin.status())["data"]["backend"], "none")
            await self.plugin._change_settings({"message_retention_days": 10})
            self.assertEqual(self.plugin.config["decision_backend"], "")
            self.assertIsNone(self.plugin.intake)
            host_factory.assert_not_called()

    async def test_previously_disabled_monitoring_starts_when_model_is_configured(self):
        config = {**self.plugin.config, "monitoring_enabled": False,
                  "llm_provider_id": "model", "monitoring_groups": ["p/g"],
                  "action_execution_enabled": False}
        with closing(sqlite3.connect(self.plugin._queue.path)) as db:
            db.execute("UPDATE dashboard_settings SET payload=? WHERE id=1", (json.dumps(config),))
            db.commit()
        host = types.SimpleNamespace(intake=object(), mute_executor=None, start=AsyncMock(), close=AsyncMock())
        plugin = self.module.RuleSentinel(self.context, {})
        with patch.object(self.module, "DryRunHost", return_value=host):
            await plugin.initialize()
            try:
                self.assertNotIn("monitoring_enabled", plugin.config)
                self.assertFalse(plugin.config["action_execution_enabled"])
                self.assertEqual((await plugin.status())["data"]["monitoring"], "dry_run")
                self.assertFalse((await plugin.status())["data"]["action_execution_available"])
                host.start.assert_awaited_once()
            finally:
                await plugin.terminate()

    async def test_status_reports_monitoring_start_errors_without_exception_details(self):
        self.assertEqual((await self.plugin.status())["data"]["start_error"], "model_not_configured")
        config = {"dashboard_admins": ["admin"],
                  "monitoring_groups": ["p/g"], "decision_backend": "llm", "llm_provider_id": "model"}
        await self.plugin._change_settings({key: value for key, value in config.items() if key != "dashboard_admins"})
        await self.plugin._stop_monitoring()
        for error, expected in ((self.module.LockInUseError("secret path"), "lock_in_use"),
                                (RuntimeError("secret path"), "start_failed")):
            plugin = self.module.RuleSentinel(self.context, dict(config))
            with patch.object(self.module.DryRunHost, "start", new=AsyncMock(side_effect=error)):
                await plugin.initialize()
            status = (await plugin.status())["data"]
            self.assertEqual(status["start_error"], expected)
            self.assertNotIn("secret", json.dumps(status))
            await plugin.terminate()
        await asyncio.to_thread(self.plugin.settings_store.save, {**self.plugin.config, "llm_provider_id": ""})
        plugin = self.module.RuleSentinel(self.context, {**config, "monitoring_groups": ["invalid"]})
        await plugin.initialize()
        plugin.config["monitoring_groups"] = ["invalid"]
        await plugin._start_monitoring()
        self.assertEqual((await plugin.status())["data"]["start_error"], "invalid_configuration")
        await plugin.terminate()

    async def test_running_monitoring_has_no_start_error(self):
        config = {"dashboard_admins": ["admin"],
                  "monitoring_groups": ["p/g"], "decision_backend": "llm", "llm_provider_id": "model"}
        await asyncio.to_thread(self.plugin.settings_store.save, {**self.plugin.config, **{k: v for k, v in config.items() if k != "dashboard_admins"}})
        plugin = self.module.RuleSentinel(self.context, config)
        await plugin.initialize()
        try:
            status = (await plugin.status())["data"]
            self.assertEqual(status["monitoring"], "dry_run")
            self.assertIsNone(status["start_error"])
            second = self.module.RuleSentinel(self.context, dict(config))
            await second.initialize()
            try:
                self.assertEqual((await second.status())["data"]["start_error"], "lock_in_use")
            finally:
                await second.terminate()
        finally:
            await plugin.terminate()

    async def test_settings_save_restarts_monitoring(self):
        first = types.SimpleNamespace(intake=object(), start=AsyncMock(), close=AsyncMock())
        second = types.SimpleNamespace(intake=object(), start=AsyncMock(), close=AsyncMock())
        with patch.object(self.module, "DryRunHost", side_effect=[first, second]):
            result = await self.plugin._change_settings({"decision_backend": "llm", "llm_provider_id": "model"})
            self.assertEqual(result["monitoring"], "dry_run")
            self.assertNotIn("jev_api_key", result["settings"])
            await self.plugin._change_settings({"model_concurrency": 3})
            first.close.assert_awaited_once()
            second.start.assert_awaited_once()
            self.assertEqual(self.plugin.config["llm_provider_id"], "model")
            with self.assertRaises(ValueError):
                await self.plugin._change_settings({"model_concurrency": 0})
            await self.plugin._stop_monitoring()
            second.close.assert_awaited_once()
            self.assertIsNone(self.plugin.intake)

    async def test_global_chat_scope_changes_apply_to_already_attached_tools(self):
        from test_group_chat_help import FakeTool, FakeToolSet, group_event

        self.raw_body = b'{"chat_query_items":["rules","recall"]}'
        self.assertIn("data", await self.plugin.save_settings())
        self.raw_body = b'{"platform_id":"p","group_id":"local","overrides":{"chat_query_inherit":false,"chat_query_items":["rules"]}}'
        self.assertIn("data", await self.plugin.save_group_settings())
        event = group_event()
        sdk = types.SimpleNamespace(FunctionTool=FakeTool, ToolSet=FakeToolSet)
        context = types.SimpleNamespace(context=types.SimpleNamespace(event=event))

        async def attach(event):
            req = types.SimpleNamespace(func_tool=None, system_prompt="")
            await self.plugin.provide_group_chat_info(event, req)
            return req.func_tool.get_tool("rule_sentinel_group_info") if req.func_tool else None

        self.plugin.config["monitoring_groups"] = ["p/g", "other/g", "p/other", "p/local"]
        with patch.dict(sys.modules, {"astrbot.core.agent.tool": sdk}), \
                patch.object(self.plugin, "_stop_monitoring", new=AsyncMock()) as stop, \
                patch.object(self.plugin, "_start_monitoring", new=AsyncMock()) as start:
            old_tool = await attach(event)
            self.assertEqual(json.loads(await old_tool.call(context, topic="rules"))["status"], "ok")
            self.raw_body = b'{"chat_query_items":["recall"]}'
            self.request.username = "api_key:synthetic"
            self.assertEqual((await self.plugin.save_settings())["status_code"], 403)
            self.request.username = "admin"
            self.assertEqual((await self.plugin.save_settings())["data"]["settings"]["chat_query_items"], ["recall"])
            self.assertEqual(json.loads(await old_tool.call(context, topic="rules")), {"status": "not_public"})
            for current_event in (event, group_event(platform="other"), group_event(group="other")):
                tool = await attach(current_event)
                self.assertEqual(tool.parameters["properties"]["topic"]["enum"], ["recall", "actions"])
            self.raw_body = b'{"chat_query_items":[]}'
            self.assertEqual((await self.plugin.save_settings())["data"]["settings"]["chat_query_items"], [])
            self.assertIsNone(await attach(event))
            self.assertEqual(json.loads(await old_tool.call(context, topic="actions")), {"status": "not_public"})
            local = await attach(group_event(group="local"))
            self.assertEqual(local.parameters["properties"]["topic"]["enum"], ["rules"])
            stop.assert_not_awaited()
            start.assert_not_awaited()
        self.assertEqual((await self.plugin.get_settings())["data"]["chat_query_items"], [])

    async def test_chat_tool_requires_group_monitoring(self):
        from test_group_chat_help import FakeTool, FakeToolSet, group_event

        sdk = types.SimpleNamespace(FunctionTool=FakeTool, ToolSet=FakeToolSet)

        async def attach(event):
            req = types.SimpleNamespace(func_tool=None, system_prompt="original")
            await self.plugin.provide_group_chat_info(event, req)
            return req

        with patch.dict(sys.modules, {"astrbot.core.agent.tool": sdk}), \
                patch.object(self.plugin, "_stop_monitoring", new=AsyncMock()), \
                patch.object(self.plugin, "_start_monitoring", new=AsyncMock()):
            req = await attach(group_event())
            self.assertIsNone(req.func_tool)
            self.assertEqual(req.system_prompt, "original")
            await self.plugin._change_settings({"monitoring_groups": ["p/g"]})
            req = await attach(group_event())
            self.assertIsNotNone(req.func_tool.get_tool("rule_sentinel_group_info"))
            self.assertIn("群规守卫", req.system_prompt)
            for foreign in (group_event(platform="other"), group_event(group="other")):
                req = await attach(foreign)
                self.assertIsNone(req.func_tool)
                self.assertEqual(req.system_prompt, "original")
            await self.plugin._change_settings({"monitoring_mode": "blocklist"})
            req = await attach(group_event())
            self.assertIsNone(req.func_tool)
            self.assertIsNotNone((await attach(group_event(group="other"))).func_tool.get_tool("rule_sentinel_group_info"))
            await self.plugin._change_settings({"monitoring_mode": "allowlist"})
            self.plugin.config["monitoring_mode"] = "invalid"
            req = await attach(group_event())
            self.assertIsNone(req.func_tool)

    async def test_chat_query_lock_preserves_local_settings_and_rejects_api_edits(self):
        self.raw_body = b'{"chat_query_items":["rules"]}'
        self.assertIn("data", await self.plugin.save_settings())
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"chat_query_inherit":false,"chat_query_items":[]}}'
        self.assertIn("data", await self.plugin.save_group_settings())
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"chat_query_inherit":true,"context_messages":4}}'
        data = (await self.plugin.save_group_settings())["data"]
        self.assertEqual(data["settings"]["group_overrides"]["p/g"], {"context_messages": 4, "chat_query_items": []})
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"chat_query_items":["rules"]}}'
        self.assertEqual((await self.plugin.save_group_settings())["status_code"], 400)
        self.raw_body = b'{"platform_id":"p","group_id":"g","overrides":{"context_messages":5}}'
        data = (await self.plugin.save_group_settings())["data"]
        self.assertEqual(data["settings"]["group_overrides"]["p/g"], {"context_messages": 5, "chat_query_items": []})
        self.raw_body = b'{"chat_query_items":["mute_target"]}'
        self.assertEqual((await self.plugin.save_settings())["status_code"], 400)

    async def test_reason_only_setting_keeps_monitor_running(self):
        first = types.SimpleNamespace(intake=object(), start=AsyncMock(), close=AsyncMock())
        second = types.SimpleNamespace(intake=object(), start=AsyncMock(), close=AsyncMock())
        with patch.object(self.module, "DryRunHost", side_effect=[first, second]):
            await self.plugin._change_settings({"decision_backend": "llm", "llm_provider_id": "model"})
            fields = {key: value for key, value in self.plugin.config.items()
                      if key not in ("group_overrides", "monitoring_groups")}
            result = await self.plugin._change_settings({**fields, "llm_no_action_reason_enabled": False})
            self.assertEqual(result["monitoring"], "dry_run")
            self.assertIs(self.plugin.host, first)
            self.assertIs(self.plugin.intake, first.intake)
            first.close.assert_not_awaited()
            self.assertFalse(self.plugin.config["llm_no_action_reason_enabled"])
            self.assertFalse((await asyncio.to_thread(self.plugin.settings_store.load_or_migrate, {}))["llm_no_action_reason_enabled"])
            await self.plugin._change_settings({"llm_no_action_reason_enabled": True})
            self.assertIs(self.plugin.host, first)
            first.close.assert_not_awaited()
            await self.plugin._change_settings({"llm_no_action_reason_enabled": False, "model_concurrency": 3})
            first.close.assert_awaited_once()
            second.start.assert_awaited_once()
            await self.plugin._stop_monitoring()
            second.close.assert_awaited_once()

    async def test_reason_setting_change_during_model_call_keeps_host_and_current_decision(self):
        await self.plugin._change_settings({"monitoring_groups": ["p/g"],
                                            "decision_backend": "llm", "llm_provider_id": "model"})
        started, release = asyncio.Event(), asyncio.Event()
        drain = None
        try:
            host, intake = self.plugin.host, self.plugin.intake
            await asyncio.to_thread(self.plugin._rules.save, platform_id="p", group_id="g", rule_id="r",
                expected_version=0, text="No spam", enabled=True, modified_by="admin", allowed_actions=["mute"],
                duration_mode="strict", severity_seconds={"low": 60})
            await asyncio.to_thread(self.plugin._queue.enqueue, platform_id="p", group_id="g", message_id="first",
                capacity=10, payload={"text": "first message", "sender_id": "sender"})
            router = host.runtime.worker.decide.decide
            make_decider = router.make_decider
            async def invoke(**kwargs):
                if kwargs["message"] == "first message":
                    started.set()
                    await release.wait()
                return types.SimpleNamespace(role="assistant", is_chunk=False, tools_call_name=["assess_rules"],
                    tools_call_args=[{"assessments": [{"rule_id": "r", "outcome": "no_hit", "reason": "No violation."}]}],
                    completion_text="")
            def make(*route):
                decider = make_decider(*route)
                for enabled in (False, True):
                    decider.for_setting(enabled).invoke = invoke
                return decider
            router.make_decider = make
            drain = asyncio.create_task(host.runtime.worker.drain_group("p", "g"))
            await asyncio.wait_for(started.wait(), timeout=10)
            await asyncio.wait_for(self.plugin._change_settings({"llm_no_action_reason_enabled": False}), timeout=10)
            self.assertIs(self.plugin.host, host)
            self.assertIs(self.plugin.intake, intake)
            self.assertFalse(drain.done())
            await asyncio.to_thread(self.plugin._queue.enqueue, platform_id="p", group_id="g", message_id="second",
                capacity=10, payload={"text": "second message", "sender_id": "sender"})
            release.set()
            self.assertEqual(await asyncio.wait_for(drain, timeout=10), 2)
            events = [event for event in self.plugin._queue.list_events(platform_id="p", group_id="g") if event["status"] != "started"]
            self.assertEqual([event["status"] for event in events], ["no_action", "no_action"])
            first, second = [json.loads(event["detail"]) for event in events]
            self.assertTrue(first["no_action_reason_enabled"])
            self.assertEqual(first["reason"], "r: No violation.")
            self.assertFalse(second["no_action_reason_enabled"])
            self.assertNotIn("reason", second)
        finally:
            release.set()
            if drain is not None and not drain.done():
                await asyncio.gather(drain, return_exceptions=True)
            await self.plugin._stop_monitoring()

    def seed_review(self, message, *, action="mute", status="pending_confirm", group="g", event_status="proposed",
                    mode="confirm", mode_reason="rule", index=0, event=None, rule="r"):
        path = self.plugin._queue.path
        with closing(sqlite3.connect(path)) as db:
            if event is None:
                event = db.execute("""INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail)
                    VALUES ('p', ?, ?, ?, ?)""", (group, message, event_status, json.dumps({"review_reason": "why"}))).lastrowid
            intent = db.execute("""INSERT INTO execution_intents
                (source_event_id, source_attempt_id, platform_id, group_id, message_id, rule_id, rule_version,
                 action, target_sender_id, mode, duration_seconds, expires_at, status, created_at, updated_at,
                 plan_id, action_index, mode_reason)
                VALUES (?, 'attempt', 'p', ?, ?, ?, 1, ?, 'sender', ?, NULL, NULL, ?,
                 '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', ?, ?, ?)""",
                (event, group, message, rule, action, mode, status, f"event:{event}", index, mode_reason)).lastrowid
            db.commit()
        return event, intent

    async def review_totals(self, **query):
        self.request.query = {"all_groups": "true", **query}
        result = (await self.plugin.pending_reviews())["data"]
        return result["total_messages"], result["total_actions"], result["total_checks"]

    async def test_pending_reviews_lists_every_action_type_and_checks_with_scope_and_pagination(self):
        self.seed_review("a", action="mute")
        self.seed_review("a", action="reply", index=1, event=1)
        self.seed_review("b", action="recall")
        self.seed_review("c", action="mute", status="unknown")
        self.seed_review("d", action="reply", status="pending_auto", mode="auto", mode_reason=None)
        self.seed_review("e", action="mute", group="other")
        self.seed_review("f", event_status="review", status="succeeded")
        self.assertEqual(await self.review_totals(), (5, 3 + 1, 2))
        self.request.query = {"all_groups": "true", "limit": "2"}
        first = (await self.plugin.pending_reviews())["data"]
        self.assertEqual(len(first["messages"]), 2)
        self.assertIsNotNone(first["next_before_id"])
        self.request.query = {"all_groups": "true", "limit": "10", "before_id": str(first["next_before_id"])}
        rest = (await self.plugin.pending_reviews())["data"]
        keys = {(item["group_id"], item["message_id"]) for item in first["messages"] + rest["messages"]}
        self.assertEqual(keys, {("g", "a"), ("g", "b"), ("g", "c"), ("other", "e"), ("g", "f")})
        self.assertEqual(await self.review_totals(), await self.review_totals())
        self.request.query = {"platform_id": "p", "group_id": "other"}
        scoped = (await self.plugin.pending_reviews())["data"]
        self.assertEqual([item["message_id"] for item in scoped["messages"]], ["e"])
        by_message = {item["message_id"]: item for item in first["messages"] + rest["messages"]}
        self.assertEqual(sorted(action["action"] for action in by_message["a"]["actions"]), ["mute", "reply"])
        self.assertEqual(by_message["a"]["actions"][0]["mode_reason"], "rule")
        self.assertEqual(by_message["c"]["checks"][0]["kind"], "intent")
        self.assertEqual(by_message["f"]["checks"][0], {"kind": "event", "event_id": by_message["f"]["checks"][0]["event_id"],
                                                        "status": "review", "review_reason": "why",
                                                        "created_at": by_message["f"]["checks"][0]["created_at"]})
        for query in ({"all_groups": "true", "limit": "0"}, {"all_groups": "true", "limit": "x"},
                      {"all_groups": "true", "before_id": "0"}, {"all_groups": "true", "before_id": "z"},
                      {"all_groups": "true", "group_id": "g"}):
            with self.subTest(query=query):
                self.request.query = query
                self.assertEqual((await self.plugin.pending_reviews())["status_code"], 400)
        for query in ({"platform_id": "p"}, {}):
            with self.subTest(query=query):
                self.request.query = query
                self.assertEqual((await self.plugin.pending_reviews())["status_code"], 403)

    async def test_review_close_gives_up_actions_and_checks_without_calling_the_platform(self):
        host = types.SimpleNamespace(mute_executor=object(), confirm_action=AsyncMock(), confirm_single_mute=AsyncMock())
        self.plugin.host = host
        try:
            event, action = self.seed_review("a", action="reply")
            _, check = self.seed_review("b", status="unknown")
            event_check, _ = self.seed_review("c", event_status="review", status="succeeded")
            self.assertEqual(await self.review_totals(), (3, 1, 2))
            self.raw_body = json.dumps({"target": "action", "intent_id": action}).encode()
            result = (await self.plugin.close_review_item())["data"]
            self.assertEqual((result["closed"], result["already_closed"], result["closed_by"]), (True, False, "admin"))
            self.assertEqual(await self.review_totals(), (2, 0, 2))
            self.assertEqual((await self.plugin.close_review_item())["data"]["already_closed"], True)
            self.assertEqual(self.plugin._queue.confirmation_state(action), {"status": "dismissed", "reason_code": "dismissed"})
            self.raw_body = json.dumps({"target": "intent_check", "intent_id": check}).encode()
            self.assertTrue((await self.plugin.close_review_item())["data"]["closed"])
            self.raw_body = json.dumps({"target": "event_check", "event_id": event_check}).encode()
            self.assertTrue((await self.plugin.close_review_item())["data"]["closed"])
            self.assertEqual(await self.review_totals(), (0, 0, 0))
            host.confirm_action.assert_not_awaited()
            host.confirm_single_mute.assert_not_awaited()
            with closing(sqlite3.connect(self.plugin._queue.path)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM execution_intents").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT count(*) FROM dry_run_events").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT count(*) FROM execution_attempts").fetchone()[0], 0)
                closures = db.execute("SELECT closed_by FROM review_closures").fetchall()
            self.assertEqual(closures, [("admin",)] * 3)
        finally:
            self.plugin.host = None

    async def test_review_close_rejects_bad_requests_and_wrong_item_states(self):
        _, waiting = self.seed_review("a")
        _, running = self.seed_review("b", status="pending_auto", mode="auto", mode_reason=None)
        _, unknown = self.seed_review("c", status="unknown")
        event, _ = self.seed_review("d", event_status="review", status="succeeded")
        bad = ({}, {"target": "action"}, {"target": "other", "intent_id": waiting},
               {"target": "action", "intent_id": True}, {"target": "action", "intent_id": 0},
               {"target": "action", "intent_id": waiting, "event_id": event},
               {"target": "event_check", "intent_id": waiting}, {"target": "action", "intent_id": waiting, "actor": "x"},
               {"target": "action", "intent_id": 9999}, {"target": "action", "intent_id": running},
               {"target": "action", "intent_id": unknown}, {"target": "intent_check", "intent_id": waiting},
               {"target": "event_check", "event_id": 9999}, {"target": "event_check", "event_id": waiting})
        for body in bad:
            with self.subTest(body=body):
                self.raw_body = json.dumps(body).encode()
                self.assertEqual((await self.plugin.close_review_item())["status_code"], 400)
        self.raw_body = b'{"target":"action","target":"action","intent_id":1}'
        self.assertEqual((await self.plugin.close_review_item())["status_code"], 400)
        self.assertEqual(await self.review_totals(), (3, 1, 2))
        self.request.username = "api_key:synthetic"
        self.raw_body = json.dumps({"target": "action", "intent_id": waiting}).encode()
        self.assertEqual((await self.plugin.close_review_item())["status_code"], 403)
        self.request.username = ""
        self.assertEqual((await self.plugin.close_review_item())["status_code"], 403)
        self.request.username = "admin"
        self.assertEqual(await self.review_totals(), (3, 1, 2))

    async def test_only_the_latest_review_event_of_a_message_can_be_marked_checked(self):
        older, _ = self.seed_review("a", event_status="review", status="succeeded")
        newer, _ = self.seed_review("a", event_status="review", status="succeeded")
        self.assertEqual(await self.review_totals(), (1, 0, 1))
        self.raw_body = json.dumps({"target": "event_check", "event_id": older}).encode()
        self.assertEqual((await self.plugin.close_review_item())["status_code"], 400)
        self.raw_body = json.dumps({"target": "event_check", "event_id": newer}).encode()
        self.assertTrue((await self.plugin.close_review_item())["data"]["closed"])
        self.assertEqual(await self.review_totals(), (0, 0, 0))

    async def test_closing_works_while_real_execution_is_off_but_confirming_does_not(self):
        _, action = self.seed_review("a")
        self.plugin.config["action_execution_enabled"] = False
        self.raw_body = json.dumps({"intent_id": action}).encode()
        self.assertEqual((await self.plugin.execute_mute())["status_code"], 503)
        self.assertEqual((await self.plugin.confirm_pending_mute())["status_code"], 503)
        self.assertEqual(await self.review_totals(), (1, 1, 0))
        self.raw_body = json.dumps({"target": "action", "intent_id": action}).encode()
        self.assertTrue((await self.plugin.close_review_item())["data"]["closed"])
        self.assertEqual(await self.review_totals(), (0, 0, 0))
        self.request.query = {"all_groups": "true"}
        row = (await self.plugin.list_messages())["data"][0]
        self.assertEqual(row["executions"][0]["closure"]["closed_by"], "admin")
        self.assertEqual(row["execution_summary"], "dismissed")

    async def test_execute_action_runs_one_action_and_never_schedules_the_plan(self):
        host = types.SimpleNamespace(mute_executor=object(), confirm_action=AsyncMock(return_value="succeeded"))
        self.plugin.host = host
        self.plugin.config["action_execution_enabled"] = True
        try:
            self.raw_body = b'{"intent_id": 5}'
            self.assertEqual((await self.plugin.execute_mute())["data"]["status"], "succeeded")
            host.confirm_action.assert_awaited_once_with(5)
            self.assertFalse(any(name.startswith("_schedule") or name == "confirm_mute" for name in vars(host)))
            host.confirm_action.return_value = "not_claimed"
            _, action = self.seed_review("a", action="recall")
            self.raw_body = json.dumps({"intent_id": action}).encode()
            result = (await self.plugin.execute_mute())["data"]
            self.assertEqual(result, {"status": "not_claimed", "current_status": "pending_confirm", "reason_code": None})
            host.confirm_action.side_effect = ValueError("unknown intent")
            self.assertEqual((await self.plugin.execute_mute())["status_code"], 400)
            host.confirm_action.side_effect = RuntimeError("boom")
            self.assertEqual((await self.plugin.execute_mute())["status_code"], 500)
        finally:
            self.plugin.host = None

    async def test_review_apply_executes_the_current_rule_and_closes_the_review(self):
        fields = dict(platform_id="p", group_id="g", rule_id="r", expected_version=0,
                      text="rule", enabled=True, allowed_actions=["mute"], duration_mode="strict",
                      severity_seconds={"low": 30})
        self.raw_body = json.dumps(fields).encode()
        preview = (await self.plugin.preview_rule())["data"]
        self.raw_body = json.dumps(preview).encode()
        await self.plugin.confirm_rule()
        with closing(sqlite3.connect(self.plugin._queue.path)) as db:
            db.execute("""INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail)
                VALUES ('p', 'g', 'a', 'started', ?)""", (json.dumps({"sender_id": "sender"}),))
            event = db.execute("""INSERT INTO dry_run_events (platform_id, group_id, message_id, status, detail)
                VALUES ('p', 'g', 'a', 'review', ?)""",
                (json.dumps({"review_reason": "uncertain_assessment"}),)).lastrowid
            db.commit()
        host = types.SimpleNamespace(mute_executor=object(), confirm_rule_actions=AsyncMock(
            return_value={"actions": [{"intent_id": 5, "status": "succeeded"}], "stopped": False, "remaining": 0}))
        self.plugin.host = host
        self.plugin.config["action_execution_enabled"] = True
        try:
            self.raw_body = json.dumps({"platform_id": "p", "group_id": "g", "message_id": "a",
                                        "event_id": event, "rule_id": "r", "severity": "low"}).encode()
            result = (await self.plugin.review_apply())["data"]
            self.assertEqual((result["status"], result["rule_id"], result["rule_version"]), ("applied", "r", 1))
            self.assertEqual(result["result"]["actions"], [{"intent_id": 5, "status": "succeeded"}])
            host.confirm_rule_actions.assert_awaited_once_with(platform_id="p", group_id="g",
                                                               message_id="a", rule_id="r")
            with closing(sqlite3.connect(self.plugin._queue.path)) as db:
                intent = db.execute("""SELECT action, target_sender_id, duration_seconds, mode, status, mode_reason
                    FROM execution_intents""").fetchone()
                closure = db.execute("SELECT kind, closed_by, rule_id FROM review_closures WHERE target='event'").fetchone()
            self.assertEqual(tuple(intent), ("mute", "sender", 30, "confirm", "pending_confirm", "review"))
            self.assertEqual(tuple(closure), ("applied", "admin", "r"))
        finally:
            self.plugin.host = None

    async def test_review_apply_and_retry_reject_bad_requests_and_unknown_items(self):
        host = types.SimpleNamespace(mute_executor=object(),
                                     confirm_rule_actions=AsyncMock(return_value={"actions": [], "stopped": False, "remaining": 0}),
                                     retry_action=AsyncMock(return_value="succeeded"))
        self.plugin.host = host
        try:
            self.plugin.config["action_execution_enabled"] = False
            self.raw_body = json.dumps({"platform_id": "p", "group_id": "g", "message_id": "a",
                                        "event_id": 1, "rule_id": "r"}).encode()
            self.assertEqual((await self.plugin.review_apply())["status_code"], 503)
            self.raw_body = b'{"intent_id": 1}'
            self.assertEqual((await self.plugin.retry_action())["status_code"], 503)
            await self.enable_execution()
            self.raw_body = b"{"
            self.assertEqual((await self.plugin.review_apply())["status_code"], 400)
            for body in ({}, {"platform_id": "p", "group_id": "g", "message_id": "a"},
                         {"platform_id": "p", "group_id": "g", "message_id": "a", "event_id": 1, "rule_id": "r", "extra": 1},
                         {"platform_id": "p", "group_id": "g", "message_id": "a", "event_id": 1, "rule_id": "r", "severity": 5}):
                with self.subTest(body=body):
                    self.raw_body = json.dumps(body).encode()
                    self.assertEqual((await self.plugin.review_apply())["status_code"], 400)
            for body in ({}, {"intent_id": "x"}, {"intent_id": 9999}, {"intent_id": 1, "more": 2}):
                with self.subTest(body=body):
                    self.raw_body = json.dumps(body).encode()
                    self.assertEqual((await self.plugin.retry_action())["status_code"], 400)
            host.confirm_rule_actions.assert_not_awaited()
            host.retry_action.assert_not_awaited()
            for actor in ("api_key:synthetic", "", None):
                self.request.username = actor
                self.raw_body = b'{"platform_id":"p","group_id":"g","message_id":"a","event_id":1,"rule_id":"r"}'
                self.assertEqual((await self.plugin.review_apply())["status_code"], 403)
                self.raw_body = b'{"intent_id": 1}'
                self.assertEqual((await self.plugin.retry_action())["status_code"], 403)
            self.request.username = "admin"
        finally:
            self.plugin.host = None

    async def test_retry_action_reexecutes_an_unresolved_intent(self):
        host = types.SimpleNamespace(mute_executor=object(), retry_action=AsyncMock(return_value="succeeded"))
        self.plugin.host = host
        self.plugin.config["action_execution_enabled"] = True
        try:
            _, action = self.seed_review("a", status="unknown")
            self.raw_body = json.dumps({"intent_id": action}).encode()
            self.assertEqual((await self.plugin.retry_action())["data"],
                             {"status": "succeeded", "current_status": None, "reason_code": None})
            host.retry_action.assert_awaited_once_with(action)
            host.retry_action.return_value = "not_claimed"
            result = (await self.plugin.retry_action())["data"]
            self.assertEqual(result, {"status": "not_claimed", "current_status": "unknown", "reason_code": None})
            host.retry_action.side_effect = RuntimeError("boom")
            self.assertEqual((await self.plugin.retry_action())["status_code"], 500)
        finally:
            self.plugin.host = None

    def rule_scope(self, **changes):
        return {"platform_id": "p", "group_id": "g", "message_id": "a", "rule_id": "r", **changes}

    async def enable_execution(self):
        self.plugin.config["action_execution_enabled"] = True

    async def test_execute_rule_requires_execution_and_a_valid_scope(self):
        host = types.SimpleNamespace(mute_executor=object(),
                                     confirm_rule_actions=AsyncMock(return_value={"actions": [], "stopped": False, "remaining": 0}),
                                     confirm_action=AsyncMock(return_value="succeeded"))
        self.plugin.host = host
        try:
            self.plugin.config["action_execution_enabled"] = False
            self.raw_body = json.dumps(self.rule_scope()).encode()
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 503)
            self.raw_body = b"{"
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 400)
            await self.enable_execution()
            for body in ({}, {"platform_id": "p", "group_id": "g", "message_id": "a"},
                         {**self.rule_scope(), "intent_id": 1}, {**self.rule_scope(), "rule_id": ""},
                         {**self.rule_scope(), "group_id": " "}, {**self.rule_scope(), "message_id": None},
                         {**self.rule_scope(), "message_id": 1}, {**self.rule_scope(), "rule_id": "x" * 513}):
                with self.subTest(body=body):
                    self.raw_body = json.dumps(body).encode()
                    self.assertEqual((await self.plugin.execute_rule())["status_code"], 400)
            self.raw_body = b'{"platform_id":"p","platform_id":"p","group_id":"g","message_id":"a","rule_id":"r"}'
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 400)
            self.raw_body = b"x" * (self.module.MAX_BODY_BYTES + 1)
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 400)
            host.confirm_rule_actions.assert_not_awaited()
            for actor in ("api_key:synthetic", "", None):
                self.request.username = actor
                self.raw_body = json.dumps(self.rule_scope()).encode()
                self.assertEqual((await self.plugin.execute_rule())["status_code"], 403)
            self.request.username = "admin"
            host.confirm_rule_actions.assert_not_awaited()
            self.request.username = "member"
            self.raw_body = json.dumps(self.rule_scope()).encode()
            self.assertEqual((await self.plugin.execute_rule())["data"], {"actions": [], "stopped": False, "remaining": 0})
            host.confirm_rule_actions.assert_awaited_once_with(**self.rule_scope())
            self.request.username = "admin"
            host.confirm_rule_actions.side_effect = PermissionError("not authorized")
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 403)
            host.confirm_rule_actions.side_effect = ValueError("no review action")
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 400)
            host.confirm_rule_actions.side_effect = RuntimeError("boom")
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 500)
            self.plugin.host = None
            self.assertEqual((await self.plugin.execute_rule())["status_code"], 503)
        finally:
            self.plugin.host = None

    async def test_execute_rule_returns_the_host_result_and_never_confirms_other_actions(self):
        host = types.SimpleNamespace(mute_executor=object(),
            confirm_rule_actions=AsyncMock(return_value={"actions": [{"intent_id": 1, "status": "succeeded"},
                                                                     {"intent_id": 2, "status": "unknown"}],
                                                         "stopped": True, "remaining": 1}),
            confirm_action=AsyncMock(return_value="succeeded"))
        self.plugin.host = host
        await self.enable_execution()
        try:
            _, first = self.seed_review("a", action="mute")
            _, second = self.seed_review("a", action="reply", index=1)
            _, other = self.seed_review("a", action="recall", index=2, rule="other")
            self.raw_body = json.dumps(self.rule_scope()).encode()
            result = (await self.plugin.execute_rule())["data"]
            self.assertEqual(result["actions"], [{"intent_id": 1, "status": "succeeded"},
                                                 {"intent_id": 2, "status": "unknown"}])
            self.assertTrue(result["stopped"])
            self.assertEqual(result["remaining"], 1)
            host.confirm_rule_actions.assert_awaited_once_with(**self.rule_scope())
            host.confirm_action.assert_not_awaited()
            with closing(sqlite3.connect(self.plugin._queue.path)) as db:
                statuses = dict(db.execute("SELECT id, status FROM execution_intents").fetchall())
            self.assertEqual(statuses, {first: "pending_confirm", second: "pending_confirm", other: "pending_confirm"})
        finally:
            self.plugin.host = None

    async def test_close_review_item_accepts_a_rule_scope_and_validates_it(self):
        _, first = self.seed_review("a", action="mute")
        _, second = self.seed_review("a", action="reply", index=1)
        _, other = self.seed_review("a", action="recall", index=2, rule="other")
        self.raw_body = json.dumps({"target": "rule_actions", **self.rule_scope()}).encode()
        self.assertEqual((await self.plugin.close_review_item())["data"]["closed"], 2)
        with closing(sqlite3.connect(self.plugin._queue.path)) as db:
            statuses = dict(db.execute("SELECT id, status FROM execution_intents").fetchall())
        self.assertEqual(statuses, {first: "dismissed", second: "dismissed", other: "pending_confirm"})
        self.request.query = {"all_groups": "true"}
        data = (await self.plugin.pending_reviews())["data"]
        self.assertEqual([(item["message_id"], [action["id"] for action in item["actions"]]) for item in data["messages"]],
                         [("a", [other])])
        for body in ({"target": "rule_actions", **self.rule_scope(), "intent_id": first},
                     {"target": "rule_actions", "platform_id": "p", "group_id": "g", "rule_id": "r"},
                     {"target": "rule_actions", **self.rule_scope(), "event_id": 1},
                     {"target": "action", "intent_id": first, "kind": "checked"}):
            with self.subTest(body=body):
                self.raw_body = json.dumps(body).encode()
                self.assertEqual((await self.plugin.close_review_item())["status_code"], 400)
        self.request.username = "api_key:synthetic"
        self.raw_body = json.dumps({"target": "rule_actions", **self.rule_scope(rule_id="other")}).encode()
        self.assertEqual((await self.plugin.close_review_item())["status_code"], 403)
        self.request.username = "admin"
        self.raw_body = json.dumps({"target": "rule_actions", **self.rule_scope(rule_id="missing")}).encode()
        self.assertEqual((await self.plugin.close_review_item())["status_code"], 400)

    async def test_records_filter_is_saved_per_user_and_separate_from_the_rules_group(self):
        self.raw_body = b'{"platform_id":"p","group_id":"g"}'
        await self.plugin.save_ui_state()
        self.raw_body = b'{"records_platform_id":"rp","records_group_id":"rg"}'
        self.assertEqual((await self.plugin.save_ui_state())["data"], {"records_platform_id": "rp", "records_group_id": "rg"})
        self.assertEqual((await self.plugin.get_ui_state())["data"],
                         {"platform_id": "p", "group_id": "g", "active_tab": "status",
                          "records_platform_id": "rp", "records_group_id": "rg"})
        self.request.username = "other"
        self.assertIsNone((await self.plugin.get_ui_state())["data"])
        self.raw_body = b'{"records_platform_id":"q","records_group_id":"h"}'
        await self.plugin.save_ui_state()
        self.request.username = "admin"
        self.assertEqual((await self.plugin.get_ui_state())["data"]["records_group_id"], "rg")
        self.raw_body = b'{"platform_id":"p2","group_id":"g2"}'
        await self.plugin.save_ui_state()
        state = (await self.plugin.get_ui_state())["data"]
        self.assertEqual((state["platform_id"], state["records_platform_id"], state["records_group_id"]), ("p2", "rp", "rg"))
        self.raw_body = b'{"records_platform_id":"","records_group_id":""}'
        self.assertEqual((await self.plugin.save_ui_state())["data"], NO_RECORDS_FILTER)
        self.assertEqual((await self.plugin.get_ui_state())["data"]["platform_id"], "p2")
        reopened = self.module.RuleSentinel(self.context, {})
        await reopened.initialize()
        try:
            self.raw_body = b'{"records_platform_id":"keep","records_group_id":"me"}'
            await self.plugin.save_ui_state()
            self.assertEqual((await reopened.get_ui_state())["data"]["records_group_id"], "me")
        finally:
            await reopened.terminate()

    async def test_records_filter_rejects_invalid_payloads(self):
        bodies = ({"records_platform_id": "p"}, {"records_group_id": "g"},
                  {"records_platform_id": "p", "records_group_id": ""}, {"records_platform_id": "", "records_group_id": "g"},
                  {"records_platform_id": " ", "records_group_id": "g"}, {"records_platform_id": None, "records_group_id": "g"},
                  {"records_platform_id": "p" * 129, "records_group_id": "g"},
                  {"records_platform_id": "p", "records_group_id": "g" * 129},
                  {"records_platform_id": "p", "records_group_id": "g", "username": "other"},
                  {"records_platform_id": "p", "records_group_id": "g", "platform_id": "p", "group_id": "g"},
                  {"records_platform_id": "p", "records_group_id": "g", "active_tab": "records"})
        for body in bodies:
            with self.subTest(body=body):
                self.raw_body = json.dumps(body).encode()
                self.assertEqual((await self.plugin.save_ui_state())["status_code"], 400)
        self.assertIsNone((await self.plugin.get_ui_state())["data"])
        self.raw_body = json.dumps({"records_platform_id": "p" * 128, "records_group_id": "g" * 128}).encode()
        self.assertEqual((await self.plugin.save_ui_state())["data"]["records_group_id"], "g" * 128)

    async def test_revoke_violation_count_validates_the_optional_count_id(self):
        base = {"platform_id": "p", "group_id": "g", "message_id": "m"}
        for body in ({**base, "count_id": "1"}, {**base, "count_id": 0}, {**base, "count_id": True},
                     {**base, "count_id": 1, "extra": 1}, {"platform_id": "p", "group_id": "g"}):
            with self.subTest(body=body):
                self.raw_body = json.dumps(body).encode()
                self.assertEqual((await self.plugin.revoke_violation_count())["status_code"], 400)
        self.raw_body = json.dumps({**base, "count_id": 7}).encode()
        self.assertEqual((await self.plugin.revoke_violation_count())["status_code"], 400)

    async def test_request_body_validation_rejects_invalid_payloads(self):
        original_body = self.request.body
        try:
            for name, scenario in (
                ("invalid or oversized body", self._scenario_invalid_or_oversized_body_is_rejected),
                ("declared length", self._scenario_declared_oversized_or_invalid_length_is_rejected_before_read),
                ("length mismatch", self._scenario_declared_body_length_must_match_actual_body),
                ("unsupported content type", self._scenario_form_or_ambiguous_content_type_is_rejected_before_read),
            ):
                with self.subTest(scenario=name):
                    self.request.body = original_body
                    await scenario()
        finally:
            self.request.body = original_body

    async def test_request_body_validation_accepts_valid_payloads(self):
        original_body = self.request.body
        try:
            for name, scenario in (
                ("quoted brackets", self._scenario_json_depth_check_ignores_quoted_and_escaped_brackets),
                ("content type with charset", self._scenario_json_content_type_with_charset_is_accepted),
            ):
                with self.subTest(scenario=name):
                    self.request.body = original_body
                    await scenario()
        finally:
            self.request.body = original_body

    async def _scenario_invalid_or_oversized_body_is_rejected(self):
        for body in (b"not json", b"x" * (self.module.MAX_BODY_BYTES + 1), b'{"x":1,"x":2}',
                     b'{"x":{"nested":1,"nested":2}}', b'{"x":NaN}', b'{"x":' + b'[' * 2000 + b']' * 2000 + b'}'):
            with self.subTest(body=body[:40]):
                self.raw_body = body
                self.assertEqual((await self.plugin.preview_rule())["status_code"], 400)

    async def _scenario_declared_oversized_or_invalid_length_is_rejected_before_read(self):
        async def forbidden_body():
            self.fail("invalid declared body length was read")
        self.request.body = forbidden_body
        for length in (str(self.module.MAX_BODY_BYTES + 1), "-1", "NaN", "1" * 11):
            with self.subTest(length=length):
                self.request.headers = {"content-type": "application/json", "content-length": length}
                self.assertEqual((await self.plugin.preview_rule())["status_code"], 400)
        self.request.headers = types.SimpleNamespace(getlist=lambda key: ["application/json"]
                                                     if key == "content-type" else ["1", "1"])
        self.assertEqual((await self.plugin.preview_rule())["status_code"], 400)

    async def _scenario_declared_body_length_must_match_actual_body(self):
        self.raw_body = b"{}"
        self.request.headers = {"content-type": "application/json", "content-length": "1"}
        self.assertEqual((await self.plugin.preview_rule())["status_code"], 400)

    async def _scenario_json_depth_check_ignores_quoted_and_escaped_brackets(self):
        payload = {"text": '"' + "[" * 200 + '\\"' + "]" * 200}
        self.raw_body = json.dumps(payload).encode()
        self.request.headers = {"content-type": "application/json", "content-length": str(len(self.raw_body))}
        self.assertEqual(await self.plugin._payload(), payload)

    async def _scenario_form_or_ambiguous_content_type_is_rejected_before_read(self):
        async def forbidden_body():
            self.fail("unsupported request body was read")
        self.request.body = forbidden_body
        for headers in ({}, {"content-type": "text/plain"},
                        {"content-type": "application/x-www-form-urlencoded"},
                        {"content-type": "multipart/form-data; boundary=x"},
                        types.SimpleNamespace(getlist=lambda key: ["application/json", "text/plain"]
                                              if key == "content-type" else [])):
            with self.subTest(headers=headers):
                self.request.headers = headers
                self.assertEqual((await self.plugin.preview_rule())["status_code"], 400)
                self.assertEqual((await self.plugin.confirm_rule())["status_code"], 400)

    async def _scenario_json_content_type_with_charset_is_accepted(self):
        self.raw_body = b'{}'
        self.request.headers = {"content-type": "Application/JSON; charset=utf-8"}
        self.assertEqual(await self.plugin._payload(), {})

    async def test_messages_group_latest_event_timelines_and_pagination(self):
        path = self.plugin.management.queue.path
        with closing(sqlite3.connect(path)) as db:
            for group, message, status, detail, timestamp in (
                ("g", "first", "started", "start", "2026-01-01T00:00:01Z"),
                ("g", "waiting", "started", "pending", "2026-01-01T00:00:02Z"),
                ("g", "first", "proposed", '{"reason":"x"}', "2026-01-01T00:00:03Z"),
                ("other", "first", "failed", "other", "2026-01-01T00:00:04Z"),
                ("g", "retry", "started", "start", "2026-01-01T00:00:05Z"),
                ("g", "retry", "failed", "failed", "2026-01-01T00:00:06Z"),
                ("g", "retry", "started", "retry", "2026-01-01T00:00:07Z"),
                ("g", "retry", "no_action", "done", "2026-01-01T00:00:08Z"),
            ):
                db.execute("""INSERT INTO dry_run_events(platform_id,group_id,message_id,status,detail,created_at)
                    VALUES ('p',?,?,?,?,?)""", (group, message, status, detail, timestamp))
            db.commit()
        self.request.query = {"platform_id": "p", "group_id": "g", "limit": "2"}
        first = (await self.plugin.list_messages())["data"]
        self.assertEqual([(row["message_id"], row["status"]) for row in first],
                         [("retry", "no_action"), ("first", "proposed")])
        self.assertEqual(first[1]["first_created_at"], "2026-01-01T00:00:01Z")
        self.assertEqual(first[1]["created_at"], "2026-01-01T00:00:03Z")
        self.assertEqual(first[1]["detail"], '{"reason":"x"}')
        self.assertEqual([event["status"] for event in first[1]["events"]], ["started", "proposed"])
        self.assertTrue(all(set(event) == {"id", "status", "created_at", "closure"} for event in first[1]["events"]))
        self.assertEqual([event["status"] for event in first[0]["events"]], ["started", "failed", "started", "no_action"])
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO dry_run_events(platform_id,group_id,message_id,status,detail) VALUES ('p','g','new','started','start')")
            db.commit()
        self.request.query["before_id"] = str(first[-1]["id"])
        second = (await self.plugin.list_messages())["data"]
        self.assertEqual([(row["message_id"], row["status"]) for row in second], [("waiting", "started")])
        self.request.query["before_id"] = str(second[-1]["id"])
        self.assertEqual((await self.plugin.list_messages())["data"], [])
        for value in ("0", "-1", "invalid", "9223372036854775808"):
            self.request.query["before_id"] = value
            self.assertEqual((await self.plugin.list_messages())["status_code"], 400)
        self.request.query.pop("before_id")
        self.request.query["after_id"] = "0"
        self.assertEqual((await self.plugin.list_messages())["status_code"], 400)
        self.request.query.pop("after_id")
        self.assertEqual((await self.plugin.list_messages())["data"][0]["message_id"], "new")
        for value in ("0", "101", "invalid"):
            self.request.query["limit"] = value
            self.assertEqual((await self.plugin.list_messages())["status_code"], 400)

    async def test_terminate_unhooks_only_own_routes(self):
        self.context.routes.append(("/other/x", lambda: None, ["GET"], "x"))
        cleanup = self.plugin._retention_task
        await self.plugin.terminate()
        self.assertTrue(cleanup.cancelled())
        self.assertIsNone(self.plugin._retention_task)
        self.assertEqual([route[0] for route in self.context.routes], ["/other/x"])
        self.assertEqual((await self.plugin.list_rules())["status_code"], 503)

    async def test_message_content_route_requires_dashboard_identity_and_scope(self):
        await asyncio.to_thread(self.plugin._queue.enqueue, platform_id="p", group_id="g", message_id="m",
                                capacity=10, payload={"text": "original"})
        self.request.query = {"platform_id": "p", "group_id": "g", "message_id": "m"}
        self.assertEqual((await self.plugin.message_content())["data"], {"content": "original", "images": []})
        self.request.query["group_id"] = "other"
        self.assertEqual((await self.plugin.message_content())["data"], {"content": None, "images": []})
        for username in ("", "api_key:synthetic"):
            self.request.username = username
            self.assertEqual((await self.plugin.message_content())["status_code"], 403)
        self.request.username = "admin"
        self.request.query.pop("message_id")
        self.assertEqual((await self.plugin.message_content())["status_code"], 400)

    async def test_retention_cleanup_runs_on_start_without_a_model(self):
        await asyncio.to_thread(self.plugin._queue.enqueue, platform_id="p", group_id="g", message_id="old",
                                capacity=10, payload={"text": "expired"})
        with closing(sqlite3.connect(self.plugin._queue.path)) as db:
            db.execute("UPDATE message_contents SET stored_at=strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-31 days')")
            db.commit()
        other = self.module.RuleSentinel(self.context, {})
        await other.initialize()
        try:
            with closing(sqlite3.connect(self.plugin._queue.path)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM message_contents").fetchone()[0], 0)
            self.assertIsNotNone(other._retention_task)
        finally:
            await other.terminate()

    async def test_retention_cleanup_repeats_until_cancelled(self):
        with patch.object(self.module.asyncio, "sleep", new=AsyncMock(side_effect=[None, asyncio.CancelledError()])), \
                patch.object(self.module, "run_sync_safely", new=AsyncMock()) as purge:
            with self.assertRaises(asyncio.CancelledError):
                await self.plugin._clean_message_contents()
            purge.assert_any_await(self.plugin._queue.purge_message_contents)
            purge.assert_any_await(self.plugin._queue.purge_expired_records,
                                   self.plugin.config.get("audit_retention_days", 90))
            self.assertEqual(purge.await_count, 2)

    async def test_snapshot_prefilter_does_not_extract_inactive_group_text(self):
        policy = types.SimpleNamespace(enabled=True, mode="blocklist", groups=set())
        admission = types.SimpleNamespace(policy=policy, settings_match=None)
        offered = []
        self.plugin.intake = types.SimpleNamespace(runtime=types.SimpleNamespace(admission=admission),
                                                   offer=offered.append)
        event = types.SimpleNamespace(message_obj=types.SimpleNamespace(group_id="g"),
                                      get_platform_id=lambda: "p")
        with patch.object(self.module, "extract") as extract:
            await self.plugin.capture_group_message(event)
            extract.assert_not_called()
            self.assertEqual(offered, [])
            fields = dict(platform_id="p", group_id="g", rule_id="r", expected_version=0,
                          text="rule", enabled=True, allowed_actions=["mute"], duration_mode="strict",
                          severity_seconds={"low": 30})
            self.plugin.management.confirm("admin", self.plugin.management.preview("admin", fields))
            extract.return_value = types.SimpleNamespace(message=None, status="unsupported_platform")
            await self.plugin.capture_group_message(event)
            extract.assert_called_once()
            self.plugin.management.confirm("admin", self.plugin.management.preview(
                "admin", {**fields, "expected_version": 1, "enabled": False}))
            extract.reset_mock()
            await self.plugin.capture_group_message(event)
            extract.assert_not_called()
        self.plugin.intake = None

    async def test_commands_never_reach_intake_but_wake_text_is_copied(self):
        policy = types.SimpleNamespace(enabled=True, mode="blocklist", groups=set())
        admission = types.SimpleNamespace(policy=policy, settings_match=None)
        offered = []
        self.plugin.intake = types.SimpleNamespace(runtime=types.SimpleNamespace(admission=admission), offer=offered.append)
        self.plugin.group_index = types.SimpleNamespace(is_enabled=lambda *_: True)
        self.context.get_config = lambda *, umo: {"wake_prefix": ["/", "!"]}
        plain = sys.modules["astrbot.api.message_components"].Plain()
        raw = types.SimpleNamespace(group_openid="g", raw_data={"author": {"member_openid": "sender", "bot": False}, "message_type": 0})
        obj = types.SimpleNamespace(raw_message=raw, group_id="g", message_id="message", message=[plain], message_str="/ 加微信拉群")
        event = types.SimpleNamespace(message_obj=obj, get_platform_name=lambda: "qq_official", get_platform_id=lambda: "p",
                                      get_sender_id=lambda: "sender", unified_msg_origin="p:GroupMessage:g")
        try:
            with patch.dict(sys.modules, command_modules()):
                for kind in (CommandFilter, CommandGroupFilter, RegexFilter):
                    handler = types.SimpleNamespace(handler=lambda: None, event_filters=[kind()])
                    event.get_extra = lambda _, item=handler: [item]
                    await self.plugin.capture_group_message(event)
                    self.assertEqual(offered, [])
                    self.assertEqual(self.plugin.management.list_audit("admin", "p", "g"), [])
                event.get_extra = lambda _: []
                await self.plugin.capture_group_message(event)
                self.assertEqual(offered[-1].text, "加微信拉群")
                self.assertEqual(offered[-1].original_text, "/ 加微信拉群")
                self.assertEqual(obj.message_str, "/ 加微信拉群")
            event.get_extra = lambda _: [types.SimpleNamespace(event_filters=[CommandFilter()])]
            with patch.dict(sys.modules, {name: None for name in command_modules()}):
                await self.plugin.capture_group_message(event)
                self.assertEqual(offered[-1].text, "加微信拉群")
        finally:
            self.plugin.intake = None

    async def test_nickname_capture_obeys_effective_chat_query_source(self):
        admission = types.SimpleNamespace(policy=types.SimpleNamespace(mode="blocklist", groups=set()), settings_match=None)
        offered = []
        self.plugin.intake = types.SimpleNamespace(runtime=types.SimpleNamespace(admission=admission), offer=offered.append)
        self.plugin.group_index = types.SimpleNamespace(is_enabled=lambda *_: True)
        self.context.get_config = lambda *, umo: {"wake_prefix": []}
        plain = sys.modules["astrbot.api.message_components"].Plain()
        raw = types.SimpleNamespace(group_openid="g", raw_data={"author": {"member_openid": "sender", "bot": False}, "message_type": 0})
        obj = types.SimpleNamespace(raw_message=raw, group_id="g", message_id="message", message=[plain],
                                    message_str="test", sender=types.SimpleNamespace(nickname="群昵称"))
        event = types.SimpleNamespace(message_obj=obj, get_platform_name=lambda: "qq_official", get_platform_id=lambda: "p",
                                      get_sender_id=lambda: "sender", unified_msg_origin="p:GroupMessage:g")
        try:
            self.plugin.config["group_overrides"] = {"p/g": {"chat_query_inherit": False, "chat_show_mute_target": True}}
            await self.plugin.capture_group_message(event)
            self.plugin.config["group_overrides"]["p/g"].pop("chat_query_inherit")
            self.plugin.config["chat_query_items"] = ["mute"]
            await self.plugin.capture_group_message(event)
            self.plugin.config.update(chat_query_items=["mute", "mute_target"],
                                      group_overrides={"p/g": {"chat_query_items": []}})
            await self.plugin.capture_group_message(event)
            self.plugin.config["group_overrides"]["p/g"]["chat_query_inherit"] = False
            await self.plugin.capture_group_message(event)
            self.assertEqual([msg.sender_display_name for msg in offered], ["群昵称", None, "群昵称", None])
        finally:
            self.plugin.intake = None

    async def test_quoted_message_reaches_intake_with_its_own_text(self):
        policy = types.SimpleNamespace(enabled=True, mode="blocklist", groups=set())
        admission = types.SimpleNamespace(policy=policy, settings_match=None)
        offered = []
        self.plugin.intake = types.SimpleNamespace(runtime=types.SimpleNamespace(admission=admission), offer=offered.append)
        self.plugin.group_index = types.SimpleNamespace(is_enabled=lambda *_: True)
        self.context.get_config = lambda *, umo: {"wake_prefix": []}
        components = sys.modules["astrbot.api.message_components"]
        raw = types.SimpleNamespace(group_openid="g", raw_data={
            "author": {"member_openid": "sender", "bot": False},
            "message_type": 103,
            "msg_elements": [{"id": "quoted", "content": "quoted words"}]})
        obj = types.SimpleNamespace(raw_message=raw, group_id="g", message_id="message",
                                    message=[components.Reply(), components.Plain()], message_str="reply text")
        event = types.SimpleNamespace(message_obj=obj, get_platform_name=lambda: "qq_official", get_platform_id=lambda: "p",
                                      get_sender_id=lambda: "sender", unified_msg_origin="p:GroupMessage:g")
        try:
            await self.plugin.capture_group_message(event)
            self.assertEqual(len(offered), 1)
            self.assertTrue(offered[0].is_text)
            self.assertEqual(offered[0].text, "reply text")
        finally:
            self.plugin.intake = None

    async def test_monitoring_listener_produces_a_dry_run_without_touching_the_event(self):
        config = {"dashboard_admins": ["admin"],
                  "monitoring_groups": ["p/g"], "decision_backend": "llm", "llm_provider_id": "model"}
        await asyncio.to_thread(self.plugin.settings_store.save, {**self.plugin.config, **{k: v for k, v in config.items() if k != "dashboard_admins"}})
        plugin = self.module.RuleSentinel(self.context, config)
        await plugin.initialize()
        management = plugin.management
        try:
            self.assertIsNotNone(plugin.intake)
            self.assertIsNotNone(plugin.host)
            fields = dict(platform_id="p", group_id="g", rule_id="r", expected_version=0,
                          text="No spam", enabled=True, allowed_actions=["mute"], duration_mode="strict",
                          severity_seconds={"low": 30})
            plugin.management.confirm("admin", plugin.management.preview("admin", fields))
            seen_messages = []
            self.context.get_config = lambda *, umo: {"wake_prefix": ["/"]}
            async def invoke(**kwargs):
                seen_messages.append(kwargs["message"])
                return types.SimpleNamespace(role="assistant", is_chunk=False, tools_call_name=["assess_rules"],
                    tools_call_args=[{"assessments": [{"rule_id": "r", "outcome": "hit", "severity": "low", "reason": "spam"}]}])
            router = plugin.host.runtime.worker.decide.decide
            make_decider = router.make_decider
            def fake_decider(*args):
                decider = make_decider(*args)
                decider.current().invoke = invoke
                return decider
            router.make_decider = fake_decider
            plain = sys.modules["astrbot.api.message_components"].Plain()
            raw = types.SimpleNamespace(group_openid="g", raw_data={"author": {"member_openid": "sender", "bot": False}, "message_type": 0})
            obj = types.SimpleNamespace(raw_message=raw, group_id="g", message_id="message",
                                        message=[plain], message_str="/ private message")
            def forbidden(*args, **kwargs):
                self.fail("the passive listener must not reply or stop the event")
            event = types.SimpleNamespace(message_obj=obj, get_platform_name=lambda: "qq_official",
                get_platform_id=lambda: "p", get_sender_id=lambda: "sender", is_wake=False,
                unified_msg_origin="p:GroupMessage:g", stop_event=forbidden, send=forbidden,
                set_result=forbidden)
            await plugin.capture_group_message(event)
            self.assertFalse(event.is_wake)
            await asyncio.wait_for(plugin.intake.inbox.join(), timeout=2)
            await asyncio.wait_for(asyncio.gather(*list(plugin.host.runtime._tasks.values())), timeout=2)
            self.assertEqual(seen_messages, ["private message"])
            self.assertEqual(management.message_content("admin", "p", "g", "message"), {"content": "/ private message", "images": []})
            self.assertEqual(obj.message_str, "/ private message")
            obj.message_id, obj.message_str = "empty", "/  "
            await plugin.capture_group_message(event)
            await asyncio.wait_for(plugin.intake.inbox.join(), timeout=2)
        finally:
            await plugin.terminate()
        events = management.list_audit("admin", "p", "g")
        self.assertEqual([event["status"] for event in events], ["started", "proposed", "skipped"])
        self.assertEqual(events[-1]["detail"], "empty_text")
        self.assertNotIn("private message", events[1]["detail"])

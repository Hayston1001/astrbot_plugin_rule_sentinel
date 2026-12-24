"""AstrBot entry point: dashboard management and group message monitoring."""

import asyncio
import json
import re
import time
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import At, Image, Plain, Reply
from astrbot.api.star import Context, Star
from astrbot.api.web import error_response, json_response, request
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

from .sentinel.active_group_index import ActiveGroupIndex
from .sentinel.async_io import run_sync_safely
from .sentinel.dry_run_host import DryRunHost, LockInUseError
from .sentinel.dry_run_ingest import MAX_MESSAGE_CHARS
from .sentinel.dry_run_queue import DryRunQueue
from .sentinel.event_intake import Skip
from .sentinel.event_stream import EventHub
from .sentinel.group_discovery import discover_groups
from .sentinel.group_chat_help import attach_group_tool, display_name, event_scope, group_info
from .sentinel.group_settings import (
    GROUP_CHAT_KEYS, effective_chat_query_items, group_monitored, merge_group_chat_settings,
)
from .sentinel.management_service import ManagementService
from .sentinel.plugin_settings import decision_model_unconfigured, read_settings
from .sentinel.provider_capabilities import declared_modalities, image_capability, tool_capability
from .sentinel.qq_official_snapshot import extract
from .sentinel.message_entry import is_activated_command, strip_wake_prefix
from .sentinel.rule_store import RuleStore, VersionConflict
from .sentinel.settings_store import DEFAULTS, LIVE_SETTING_KEYS, SettingsStore, capture_legacy_config, validate_settings


PLUGIN_NAME = "astrbot_plugin_rule_sentinel"
MAX_BODY_BYTES = 65536
MAX_JSON_DEPTH = 64

# AstrBot normalizes the legacy configuration after importing this module but
# before constructing the plugin. Preserve it before the empty schema is applied.
_plugin_data_root = Path(get_astrbot_plugin_data_path())
capture_legacy_config(_plugin_data_root / PLUGIN_NAME,
                      _plugin_data_root.parent / "config" / f"{PLUGIN_NAME}_config.json")



def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_json_constant(value):
    raise ValueError("non-finite JSON value")


def _bounded_json_depth(raw):
    depth = 0
    quoted = False
    escaped = False
    for char in raw:
        if quoted:
            if escaped:
                escaped = False
            elif char == 92:
                escaped = True
            elif char == 34:
                quoted = False
        elif char == 34:
            quoted = True
        elif char in (91, 123):
            depth += 1
            if depth > MAX_JSON_DEPTH:
                return False
        elif char in (93, 125):
            depth -= 1
            if depth < 0:
                return False
    return not quoted and depth == 0


def _all_groups_query(query):
    if "all_groups" not in query:
        return False
    if query.get("all_groups") != "true" or "platform_id" in query or "group_id" in query:
        raise ValueError("invalid group scope")
    return True


class RuleSentinel(Star):
    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        self.management = None
        self.group_index = None
        self.host = None
        self.intake = None
        self.start_error = None
        self.settings_store = None
        self._settings_lock = asyncio.Lock()
        self._notification_test_at = 0.0
        self._closing = False
        self._rules = None
        self._queue = None
        self._event_hub = None
        self._retention_task = None
        self._lock_path = None
        self._group_name_locks = {}
        self._group_name_last_request = {}
        self._group_name_cache = {}
        self._discovered_group_names = {}
        for route, handler, methods in (
            ("rules", self.list_rules, ["GET"]),
            ("rules/history", self.rule_history, ["GET"]),
            ("rules/preview", self.preview_rule, ["POST"]),
            ("rules/confirm", self.confirm_rule, ["POST"]),
            ("audit", self.list_audit, ["GET"]),
            ("messages", self.list_messages, ["GET"]),
            ("revoke-violation-count", self.revoke_violation_count, ["POST"]),
            ("pending-reviews", self.pending_reviews, ["GET"]),
            ("review-close", self.close_review_item, ["POST"]),
            ("review-apply", self.review_apply, ["POST"]),
            ("retry-action", self.retry_action, ["POST"]),
            ("message-content", self.message_content, ["GET"]),
            ("event-detail", self.event_detail, ["GET"]),
            ("execute-mute", self.execute_mute, ["POST"]),
            ("execute-action", self.execute_mute, ["POST"]),
            ("execute-rule", self.execute_rule, ["POST"]),
            ("confirm-pending-mute", self.confirm_pending_mute, ["POST"]),
            ("events", self.stream_events, ["GET"]),
            ("notifications", self.list_notifications, ["GET"]),
            ("notification-recipients", self.list_notification_recipients, ["GET"]),
            ("notification-recipient-labels", self.get_notification_recipient_labels, ["POST"]),
            ("notification-test", self.test_notification, ["POST"]),
            ("status", self.status, ["GET"]),
            ("platforms", self.list_platforms, ["GET"]),
            ("groups", self.list_groups, ["GET"]),
            ("available-groups", self.list_available_groups, ["GET"]),
            ("available-group-name", self.get_available_group_name, ["POST"]),
            ("group-register", self.register_group, ["POST"]),
            ("group-alias", self.save_group_alias, ["POST"]),
            ("group-name", self.get_group_name, ["POST"]),
            ("summary", self.summary, ["GET"]),
            ("ui-state", self.get_ui_state, ["GET"]),
            ("ui-state", self.save_ui_state, ["POST"]),
            ("overview-layout", self.get_overview_layout, ["GET"]),
            ("overview-layout", self.save_overview_layout, ["POST"]),
            ("quick-start/complete", self.complete_quick_start, ["POST"]),
            ("settings", self.get_settings, ["GET"]),
            ("settings", self.save_settings, ["POST"]),
            ("group-monitoring", self.set_group_monitoring, ["POST"]),
            ("group-settings", self.save_group_settings, ["POST"]),
            ("providers", self.list_providers, ["GET"]),
            ("image-model-options", self.list_image_model_options, ["GET"]),
        ):
            context.register_web_api(f"/{PLUGIN_NAME}/{route}", handler, methods, route)

    async def initialize(self):
        self.start_error = None
        data_dir = Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME
        await asyncio.to_thread(data_dir.mkdir, parents=True, exist_ok=True)
        database = data_dir / "sentinel.sqlite3"
        rules, queue = RuleStore(database), DryRunQueue(database)
        await asyncio.to_thread(rules.initialize)
        await asyncio.to_thread(queue.initialize)
        self.settings_store = SettingsStore(database, data_dir / "legacy-settings.json")
        self.config = await asyncio.to_thread(self.settings_store.load_or_migrate, dict(self.config))
        self._rules, self._queue, self._lock_path = rules, queue, data_dir / "sentinel.lock"
        self._event_hub = EventHub(asyncio.get_running_loop())
        queue.event_sink = self._event_hub.publish
        self.group_index = ActiveGroupIndex(rules)
        await asyncio.to_thread(self.group_index.reload)
        self.management = ManagementService(rules, queue,
            duration_limit=lambda: self.config.get("max_duration_seconds", 2592000), group_index=self.group_index)
        try:
            await run_sync_safely(queue.purge_message_contents)
        except Exception:
            logger.error("Rule Sentinel could not clean expired message contents.")
        try:
            await run_sync_safely(queue.purge_expired_records, self.config.get("audit_retention_days", 90))
        except Exception:
            logger.error("Rule Sentinel could not clean expired audit records.")
        self._retention_task = asyncio.create_task(self._clean_message_contents())
        await self._start_monitoring()

    async def _clean_message_contents(self):
        while True:
            await asyncio.sleep(3600)
            try:
                await run_sync_safely(self._queue.purge_message_contents)
            except Exception:
                logger.error("Rule Sentinel could not clean expired message contents.")
            try:
                await run_sync_safely(self._queue.purge_expired_records,
                                      self.config.get("audit_retention_days", 90))
            except Exception:
                logger.error("Rule Sentinel could not clean expired audit records.")

    async def _start_monitoring(self):
        self.start_error = None
        try:
            validate_settings(self.config)
            if decision_model_unconfigured(self.config):
                self.start_error = "model_not_configured"
                logger.info("Rule Sentinel monitoring is waiting for a decision model.")
                return
            read_settings(self.config)
        except (ValueError, TypeError):
            self.start_error = "invalid_configuration"
            logger.error("Rule Sentinel monitoring disabled: invalid configuration.")
            return
        try:
            host = DryRunHost(context=self.context, config=self.config, rules=self._rules,
                              queue=self._queue, lock_path=self._lock_path)
            await host.start()
        except LockInUseError:
            self.start_error = "lock_in_use"
            logger.error("Rule Sentinel could not start dry-run monitoring: lock in use.")
            return
        except Exception as error:
            self.start_error = "start_failed"
            logger.error(f"Rule Sentinel could not start dry-run monitoring: {type(error).__name__}")
            return
        self.host = host
        self.intake = host.intake
        logger.info("Rule Sentinel monitoring is active.")

    async def _stop_monitoring(self):
        host, self.intake = self.host, None
        if host is not None:
            await host.close()
            self.host = None

    @filter.on_llm_request()
    async def provide_group_chat_info(self, event: AstrMessageEvent, req):
        """Expose a group-scoped read tool to the ordinary reply agent only."""
        scope = event_scope(event)
        if scope is None or self._closing or self.management is None:
            return
        try:
            if not group_monitored(self.config, *scope):
                return
            items = effective_chat_query_items(self.config, *scope)
        except (AttributeError, TypeError, ValueError):
            return
        from astrbot.core.agent.tool import FunctionTool, ToolSet
        attach_group_tool(req, event, scope, self._lookup_group_chat_info,
                          tool_type=FunctionTool, tool_set_type=ToolSet, items=items)

    async def _lookup_group_chat_info(self, scope, topic):
        async with self._settings_lock:
            if self._closing or self.management is None:
                return {"status": "unavailable"}
            try:
                return await asyncio.to_thread(
                    group_info, rules=self._rules, queue=self._queue, config=self.config, scope=scope,
                    running=self.intake is not None, platform_ready=self._chat_platform_ready(scope[0]), topic=topic,
                )
            except Exception:
                return {"status": "unavailable"}

    def _chat_platform_ready(self, platform_id):
        executor = getattr(self.host, "mute_executor", None)
        return executor is not None and any(item.meta().id == platform_id for item in
                                            self.context.platform_manager.get_insts())

    async def terminate(self):
        self._closing = True
        if self._retention_task is not None:
            self._retention_task.cancel()
            try:
                await self._retention_task
            except asyncio.CancelledError:
                pass
            self._retention_task = None
        if self._event_hub is not None:
            self._event_hub.close()
        async with self._settings_lock:
            await self._stop_monitoring()
        self.management = None
        self.group_index = None
        routes = getattr(self.context, "registered_web_apis", None)
        if isinstance(routes, list):
            # Remove only this instance's handlers. A newer plugin instance or
            # another plugin may already have replaced a route on reload.
            routes[:] = [entry for entry in routes
                         if not (len(entry) >= 2 and entry[0].startswith(f"/{PLUGIN_NAME}/")
                                 and getattr(entry[1], "__self__", None) is self)]

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE, priority=10)
    async def capture_group_message(self, event: AstrMessageEvent):
        """Copy an admitted group message into the dry-run inbox.

        AstrBot activates this handler for ordinary group messages, but the
        pipeline only calls handlers after the whitelist, session, rate-limit
        and content-safety stages, so a message the framework rejected is never
        seen here. The handler only copies; it never sends a reply, sets a
        result or stops the event, so the rest of the pipeline is unaffected.
        """
        def diagnose(reason):
            # Short static codes only: no message text, links or member ids.
            logger.debug(f"Rule Sentinel message capture: {reason}")

        intake = self.intake
        if intake is None:
            diagnose("monitoring_not_ready")
            return
        if is_activated_command(event, self.capture_group_message):
            diagnose("command_handler")
            return
        try:
            admission = intake.runtime.admission
            if admission.settings_match is not None and not admission.settings_match():
                diagnose("settings_changed")
                return
            obj = event.message_obj
            key = (event.get_platform_id(), getattr(obj, "group_id", None))
            policy = admission.policy
            if (policy.mode == "allowlist" and key not in policy.groups) or (policy.mode == "blocklist" and key in policy.groups):
                diagnose("group_not_monitored")
                return
            if self.group_index is None or not self.group_index.is_enabled(*key):
                diagnose("group_disabled")
                return
            # This version exposes management only through the dashboard;
            # no plugin chat-management commands are registered.
            result = extract(event, is_management_command=lambda text: False,
                             text_segment_types=(Plain, At), quote_segment_types=(Reply,),
                             image_segment_types=(Image,))
            if result.message is not None:
                from dataclasses import replace
                nickname = (display_name(getattr(getattr(obj, "sender", None), "nickname", None), result.message.sender_id)
                             if {"target", "mute_target"}.intersection(effective_chat_query_items(self.config, *key)) else None)
                result_message = replace(result.message, text=strip_wake_prefix(event, self.context, result.message.text, At),
                                         sender_display_name=nickname)
                if len(result_message.text) > MAX_MESSAGE_CHARS or len(result.message.text) > MAX_MESSAGE_CHARS:
                    status = intake.offer(Skip(result_message.platform_id, result_message.group_id,
                                      result_message.message_id, "message_too_long", result_message.session_origin))
                else:
                    status = intake.offer(result_message)
                diagnose(f"offer_{status}")
            elif result.status != "unsupported_platform":
                if result.status == "invalid_image_reference":
                    for segment in getattr(obj, "message", ()) or ():
                        if isinstance(segment, Image):
                            reference = getattr(segment, "file", None) or getattr(segment, "url", None)
                            if isinstance(reference, str):
                                scheme = reference.split(":", 1)[0][:24] if ":" in reference else "none"
                                logger.debug(f"Rule Sentinel image reference: len={len(reference)} scheme={scheme}")
                            else:
                                logger.debug(f"Rule Sentinel image reference: type={type(reference).__name__}")
                            break
                platform_id, group_id = event.get_platform_id(), getattr(obj, "group_id", None)
                message_id = getattr(obj, "message_id", None)
                if all(isinstance(value, str) and value.strip() for value in (platform_id, group_id, message_id)):
                    status = intake.offer(Skip(platform_id, group_id, message_id, result.status,
                                      getattr(event, "unified_msg_origin", None)))
                    diagnose(f"extract_{result.status}_{status}")
        except Exception as error:
            diagnose("exception")
            logger.error(f"Rule Sentinel could not capture a group message: {type(error).__name__}")

    async def _run(self, operation, *args):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        try:
            return json_response(await asyncio.to_thread(operation, *args))
        except PermissionError:
            return error_response("Not authorized", status_code=403)
        except VersionConflict:
            return error_response("Rule changed; preview again", status_code=409)
        except (ValueError, TypeError, KeyError):
            return error_response("Invalid request", status_code=400)
        except Exception as error:
            operation_name = getattr(operation, "__name__", "unknown")
            logger.error(f"Rule Sentinel management operation failed: operation={operation_name} error={type(error).__name__}")
            return error_response("Operation failed", status_code=500)

    async def _payload(self):
        # The public AstrBot 4.29.3 API exposes body() but not a bounded stream.
        # Reject an oversized declared length before reading where possible.
        headers = getattr(request, "headers", {})
        getlist = getattr(headers, "getlist", None)
        if callable(getlist):
            content_types = getlist("content-type")
            if len(content_types) != 1:
                return None
            content_type = content_types[0]
            values = getlist("content-length")
            if len(values) > 1:
                return None
            length = values[0] if values else None
        else:
            content_type = headers.get("content-type")
            length = headers.get("content-length")
        # Browsers can submit text/plain forms without a CORS preflight. Only
        # accept the JSON media type used by the dashboard bridge; this reduces
        # form-based CSRF exposure but does not replace deployment CORS policy.
        if (not isinstance(content_type, str) or len(content_type) > 256
                or content_type.split(";", 1)[0].strip().lower() != "application/json"):
            return None
        if length is not None:
            if (not isinstance(length, str) or len(length) > 10 or not length.isascii()
                    or not length.isdigit() or int(length) > MAX_BODY_BYTES):
                return None
        raw = await request.body()
        if (len(raw) > MAX_BODY_BYTES or (length is not None and len(raw) != int(length))
                or not _bounded_json_depth(raw)):
            return None
        try:
            result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_object,
                                parse_constant=_reject_json_constant)
            return result if isinstance(result, dict) else None
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None

    async def list_rules(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        return await self._run(self.management.list_rules, request.username,
                               request.query.get("platform_id"), request.query.get("group_id"))

    async def rule_history(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        return await self._run(self.management.rule_history, request.username,
            request.query.get("platform_id"), request.query.get("group_id"), request.query.get("rule_id"))

    async def preview_rule(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid request", status_code=400)
        return await self._run(self.management.preview, request.username, data)

    async def confirm_rule(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid request", status_code=400)
        return await self._run(self.management.confirm, request.username, data)

    async def list_audit(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        try:
            after_id = int(request.query.get("after_id", "0"))
            limit = int(request.query.get("limit", "50"))
        except (TypeError, ValueError):
            return error_response("Invalid pagination", status_code=400)
        return await self._run(self.management.list_audit, request.username,
            request.query.get("platform_id"), request.query.get("group_id"), after_id, limit)

    async def list_messages(self):
        """Return newest messages first; before_id is an exclusive latest-event upper bound."""
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        try:
            all_groups = _all_groups_query(request.query)
            if "after_id" in request.query:
                return error_response("Invalid pagination", status_code=400)
            raw_before = request.query.get("before_id")
            before_id = None if raw_before is None else int(raw_before)
            limit = int(request.query.get("limit", "50"))
        except (TypeError, ValueError):
            return error_response("Invalid pagination", status_code=400)
        return await self._run(self.management.list_messages, request.username,
            request.query.get("platform_id"), request.query.get("group_id"), before_id, limit, all_groups)

    async def message_content(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        return await self._run(self.management.message_content, request.username,
                                request.query.get("platform_id"), request.query.get("group_id"), request.query.get("message_id"))

    async def event_detail(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        try:
            event_id = int(request.query.get("event_id", ""))
        except (TypeError, ValueError):
            return error_response("Invalid event", status_code=400)
        return await self._run(self.management.event_detail, request.username,
                               request.query.get("platform_id"), request.query.get("group_id"),
                               request.query.get("message_id"), event_id)

    async def revoke_violation_count(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid JSON", status_code=400)
        return await self._run(self.management.revoke_count, request.username, data)

    async def pending_reviews(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        try:
            all_groups = _all_groups_query(request.query)
            raw_before = request.query.get("before_id")
            before_id = None if raw_before is None else int(raw_before)
            limit = int(request.query.get("limit", "20"))
        except (TypeError, ValueError):
            return error_response("Invalid pagination", status_code=400)
        return await self._run(self.management.pending_reviews, request.username,
            request.query.get("platform_id"), request.query.get("group_id"), before_id, limit, all_groups)

    async def close_review_item(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid request", status_code=400)
        return await self._run(self.management.close_review_item, request.username, data)

    async def review_apply(self):
        """Apply one rule's current actions to a reviewed message, then execute them in order."""
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid request", status_code=400)
        host = self.host
        if self.config.get("action_execution_enabled") is not True or host is None or host.mute_executor is None:
            return error_response("Execution disabled or unavailable", status_code=503)
        try:
            applied = await asyncio.to_thread(self.management.review_apply, request.username, data)
        except PermissionError:
            return error_response("Not authorized", status_code=403)
        except (ValueError, TypeError, KeyError):
            return error_response("Invalid review request", status_code=400)
        try:
            result = await host.confirm_rule_actions(platform_id=applied["platform_id"], group_id=applied["group_id"],
                                                     message_id=applied["message_id"], rule_id=applied["rule_id"])
        except Exception:
            logger.error("Rule Sentinel review application failed")
            return error_response("Execution unavailable", status_code=500)
        return json_response({"status": "applied", "rule_id": applied["rule_id"],
                              "rule_version": applied["rule_version"], "intent_ids": applied["intent_ids"],
                              "result": result})

    async def retry_action(self):
        """Re-execute one unresolved action after a human checked the real state."""
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if not isinstance(data, dict) or set(data) != {"intent_id"} or type(data["intent_id"]) is not int or data["intent_id"] <= 0:
            return error_response("Invalid execution request", status_code=400)
        host = self.host
        if self.config.get("action_execution_enabled") is not True or host is None or host.mute_executor is None:
            return error_response("Execution disabled or unavailable", status_code=503)
        try:
            await asyncio.to_thread(self.management.retry_action, request.username, data)
        except PermissionError:
            return error_response("Not authorized", status_code=403)
        except (ValueError, TypeError, KeyError):
            return error_response("Invalid execution request", status_code=400)
        try:
            result = await host.retry_action(data["intent_id"])
            state = await asyncio.to_thread(self.management.confirmation_state, request.username, data["intent_id"]) \
                if result == "not_claimed" else None
            return json_response({"status": result, "current_status": state["status"] if state else None,
                                  "reason_code": state["reason_code"] if state else None})
        except Exception:
            logger.error("Rule Sentinel action retry failed")
            return error_response("Execution unavailable", status_code=500)

    async def stream_events(self):
        if self.management is None or self._event_hub is None or self._closing:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        platform = request.query.get("platform_id")
        group = request.query.get("group_id")
        try:
            all_groups = _all_groups_query(request.query)
        except ValueError:
            return error_response("Invalid group identity", status_code=400)
        if not all_groups and any(not isinstance(value, str) or not value.strip() or len(value) > 128 for value in (platform, group)):
            return error_response("Invalid group identity", status_code=400)
        try:
            subscription = self._event_hub.subscribe(platform, group)
        except RuntimeError:
            return error_response("Subscription limit reached", status_code=429)
        from starlette.responses import StreamingResponse
        class EventResponse(StreamingResponse):
            async def __call__(self, scope, receive, send):
                try:
                    await super().__call__(scope, receive, send)
                finally:
                    subscription.close()
        return EventResponse(subscription.stream(self._queue), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    async def status(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        try:
            validate_settings(self.config)
            if decision_model_unconfigured(self.config):
                return json_response({"monitoring": "disabled", "dry_run_only": True,
                                      "action_execution_enabled": self.config["action_execution_enabled"],
                                      "action_execution_available": False,
                                      "backend": self.config["decision_backend"] or "none", "start_error": "model_not_configured"})
            settings = read_settings(self.config)
        except (ValueError, TypeError):
            return json_response({"monitoring": "invalid_configuration", "dry_run_only": True,
                                  "action_execution_enabled": self.config.get("action_execution_enabled") is True,
                                  "action_execution_available": False,
                                  "backend": "none",
                                  "start_error": "invalid_configuration"})
        execution_available = (self.config.get("action_execution_enabled") is True and self.host is not None
                               and getattr(self.host, "mute_executor", None) is not None)
        return json_response({"monitoring": "dry_run" if self.intake is not None else "disabled",
                              "dry_run_only": not execution_available,
                              "action_execution_enabled": self.config.get("action_execution_enabled") is True,
                              "action_execution_available": execution_available,
                              "backend": settings.backend or "none", "start_error": self.start_error})

    async def execute_mute(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if not isinstance(data, dict) or set(data) != {"intent_id"} or type(data["intent_id"]) is not int or data["intent_id"] <= 0:
            return error_response("Invalid execution request", status_code=400)
        host = self.host
        if self.config.get("action_execution_enabled") is not True or host is None or host.mute_executor is None:
            return error_response("Execution disabled or unavailable", status_code=503)
        try:
            result = await host.confirm_action(data["intent_id"])
            state = await asyncio.to_thread(self.management.confirmation_state, request.username, data["intent_id"]) if result == "not_claimed" else None
            return json_response({"status": result, "current_status": state["status"] if state else None,
                                  "reason_code": state["reason_code"] if state else None})
        except (ValueError, TypeError):
            return error_response("Invalid execution request", status_code=400)
        except Exception:
            logger.error("Rule Sentinel action confirmation failed")
            return error_response("Execution unavailable", status_code=500)

    async def execute_rule(self):
        """Confirm one rule's pending actions of one message, in order; never other rules."""
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid execution request", status_code=400)
        try:
            scope = await asyncio.to_thread(self.management.rule_confirmation_scope, request.username, data)
        except PermissionError:
            return error_response("Not authorized", status_code=403)
        except (ValueError, TypeError):
            return error_response("Invalid execution request", status_code=400)
        host = self.host
        if self.config.get("action_execution_enabled") is not True or host is None or host.mute_executor is None:
            return error_response("Execution disabled or unavailable", status_code=503)
        try:
            result = await host.confirm_rule_actions(**scope)
            return json_response(result)
        except PermissionError:
            return error_response("Not authorized", status_code=403)
        except (ValueError, TypeError):
            return error_response("Invalid execution request", status_code=400)
        except Exception:
            logger.error("Rule Sentinel rule confirmation failed")
            return error_response("Execution unavailable", status_code=500)

    async def confirm_pending_mute(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if not isinstance(data, dict) or set(data) != {"intent_id"} or type(data["intent_id"]) is not int or data["intent_id"] <= 0:
            return error_response("Invalid execution request", status_code=400)
        host = self.host
        if self.config.get("action_execution_enabled") is not True or host is None or host.mute_executor is None:
            return error_response("Execution disabled or unavailable", status_code=503)
        try:
            result = await host.confirm_single_mute(data["intent_id"])
            state = await asyncio.to_thread(self.management.confirmation_state, request.username, data["intent_id"]) if result == "not_claimed" else None
            return json_response({"status": result, "current_status": state["status"] if state else None,
                                  "reason_code": state["reason_code"] if state else None})
        except (ValueError, TypeError):
            return error_response("Invalid execution request", status_code=400)
        except Exception:
            logger.error("Rule Sentinel mute confirmation failed")
            return error_response("Execution unavailable", status_code=500)

    async def list_notifications(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        try:
            after_id = int(request.query.get("after_id", "0"))
            limit = int(request.query.get("limit", "50"))
        except (TypeError, ValueError):
            return error_response("Invalid pagination", status_code=400)
        return await self._run(self.management.list_notifications, request.username, after_id, limit)

    async def list_notification_recipients(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        from .sentinel.notification_recipients import MAX_PAGE, find_notification_recipients, recipient_platforms
        search = request.query.get("search", "")
        selected = request.query.get("selected", "")
        raw_page = request.query.get("page", "1")
        if (not isinstance(search, str) or len(search) > 255 or not isinstance(selected, str)
                or len(selected) > 512 or not isinstance(raw_page, str) or not raw_page.isascii()
                or not raw_page.isdecimal() or len(raw_page) > len(str(MAX_PAGE))
                or not 1 <= int(raw_page) <= MAX_PAGE
                or any(ord(char) < 32 or ord(char) == 127 for char in search + selected)):
            return error_response("Invalid recipient search", status_code=400)
        try:
            return json_response(await find_notification_recipients(
                self.context.get_db(), recipient_platforms(self.context), search=search.strip(),
                page=int(raw_page), selected=selected.strip(),
            ))
        except Exception:
            logger.error("Rule Sentinel could not list notification recipients")
            return error_response("Could not load private sessions", status_code=503)

    async def get_notification_recipient_labels(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        from .sentinel.notification_recipients import find_notification_recipients, recipient_platforms
        from .sentinel.notifications import validate_notification_targets
        data = await self._payload()
        if not isinstance(data, dict) or set(data) != {"targets"} or not isinstance(data["targets"], list):
            return error_response("Invalid notification recipients", status_code=400)
        try:
            targets = validate_notification_targets(data["targets"])
        except ValueError:
            return error_response("Invalid notification recipients", status_code=400)
        try:
            recipients = await find_notification_recipients(
                self.context.get_db(), recipient_platforms(self.context), page=None, targets=targets,
            )
            return json_response({"recipients": recipients})
        except Exception:
            logger.error("Rule Sentinel could not resolve notification recipients")
            return error_response("Could not load private sessions", status_code=503)

    async def test_notification(self):
        """Send one test message to the saved private recipients only."""
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data != {}:
            return error_response("Invalid request", status_code=400)
        from .sentinel.notifications import TEST_MESSAGE, send_test_notifications, validate_notification_targets
        try:
            targets = validate_notification_targets(self.config.get("notification_targets", []))
        except ValueError:
            return error_response("Saved notification recipients are invalid", status_code=400)
        if not targets:
            return error_response("No saved notification recipients", status_code=400)
        now = time.monotonic()
        if now < self._notification_test_at:
            return error_response("Test notification is cooling down", status_code=429)
        self._notification_test_at = now + 10
        try:
            results = await send_test_notifications(context=self.context, targets=targets)
        except Exception:
            logger.error("Rule Sentinel test notification failed")
            return error_response("Test notification failed", status_code=500)
        for status in results:
            try:
                await run_sync_safely(self._queue.record_notification, "test", status, TEST_MESSAGE)
            except Exception:
                logger.error("Rule Sentinel could not record the test notification result")
        return json_response({status: results.count(status) for status in ("submitted", "failed", "unknown")})

    async def list_platforms(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        try:
            result = []
            for platform in list(self.context.platform_manager.get_insts()):
                metadata = platform.meta()
                if (metadata.name in ("qq_official", "qq_official_webhook")
                        and isinstance(metadata.id, str) and metadata.id.strip()):
                    result.append({"id": metadata.id, "type": metadata.name})
            return json_response(result)
        except Exception:
            logger.error("Rule Sentinel could not list platform instances")
            return error_response("Operation failed", status_code=500)

    async def list_groups(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        configured = set(self.config.get("monitoring_groups", [])) | set(self.config.get("group_overrides", {}))
        return await self._run(self.management.list_groups, request.username, configured)

    async def list_available_groups(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        try:
            result = await discover_groups(self.context)
            self._discovered_group_names = {(item["platform_id"], item["group_id"]): item["name"]
                                            for item in result["groups"] if item["name"]}
            return json_response(result)
        except Exception:
            logger.error("Rule Sentinel could not discover groups")
            return error_response("Group discovery unavailable", status_code=503)

    async def save_group_alias(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        return await self._run(self.management.save_group_name, request.username, data)

    async def register_group(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        platform_name = ""
        if isinstance(data, dict) and isinstance(data.get("platform_id"), str) and isinstance(data.get("group_id"), str):
            key = (data["platform_id"], data["group_id"])
            cached = self._group_name_cache.get(key)
            if cached and time.monotonic() - cached[0] < 300 and isinstance(cached[1], str):
                platform_name = cached[1]
            platform_name = platform_name or self._discovered_group_names.get(key, "")
        return await self._run(self.management.ensure_group, request.username, data, platform_name)

    async def _group_name_request(self, *, save):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if (not isinstance(data, dict) or set(data) != {"platform_id", "group_id"}
                or any(not isinstance(value, str) or not value.strip() or len(value) > 128 for value in data.values())
                or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", data["group_id"]) is None):
            return error_response("Invalid request", status_code=400)
        try:
            platform = next((p for p in self.context.platform_manager.get_insts()
                             if p.meta().id == data["platform_id"] and
                             p.meta().name in ("qq_official", "qq_official_webhook")), None)
            if platform is None:
                return error_response("Platform unavailable", status_code=404)
            key = (data["platform_id"], data["group_id"])
            name = None
            if not save:
                cached = self._group_name_cache.get(key)
                if cached and time.monotonic() - cached[0] < (300 if cached[1] else 2.1):
                    if not cached[1]:
                        return error_response("Group name unavailable", status_code=502)
                    name = cached[1]
            if name is None:
                lock = self._group_name_locks.setdefault(data["platform_id"], asyncio.Lock())
                async with lock:
                    cached = self._group_name_cache.get(key) if not save else None
                    if cached and time.monotonic() - cached[0] < (300 if cached[1] else 2.1):
                        name = cached[1]
                    else:
                        if not save:
                            delay = 2.1 - (time.monotonic() - self._group_name_last_request.get(data["platform_id"], 0))
                            if delay > 0:
                                await asyncio.sleep(delay)
                        self._group_name_last_request[data["platform_id"]] = time.monotonic()
                        from botpy.http import Route
                        route = Route("GET", "/v2/groups/{group_openid}/info", group_openid=data["group_id"])
                        try:
                            result = await asyncio.wait_for(platform.get_client().api._http.request(route), timeout=8)
                            name = result.get("group_name") if isinstance(result, dict) else None
                        except Exception:
                            name = None
                        if (not isinstance(name, str) or not name.strip() or len(name) > 100
                                or any(ord(char) < 32 or ord(char) == 127 for char in name)):
                            name = None
                        if not save:
                            if len(self._group_name_cache) >= 5000:
                                self._group_name_cache.clear()
                            self._group_name_cache[key] = (time.monotonic(), name)
            if not isinstance(name, str) or not name.strip():
                return error_response("Group name unavailable", status_code=502)
            if not save:
                return json_response({**data, "name": name})
            saved = await asyncio.to_thread(self.management.save_group_name, request.username,
                                            {**data, "name": name}, platform_name=True)
            return json_response(saved)
        except Exception:
            return error_response("Group name unavailable", status_code=502)

    async def get_group_name(self):
        return await self._group_name_request(save=True)

    async def get_available_group_name(self):
        return await self._group_name_request(save=False)

    async def summary(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        try:
            all_groups = _all_groups_query(request.query)
        except ValueError:
            return error_response("Invalid group identity", status_code=400)
        return await self._run(self.management.summarize_group, request.username,
                               request.query.get("platform_id"), request.query.get("group_id"), all_groups)

    async def get_ui_state(self):
        return await self._run(self.management.get_ui_state, request.username) if self.management else error_response(
            "Service not initialized", status_code=503)

    async def save_ui_state(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid request", status_code=400)
        return await self._run(self.management.save_ui_state, request.username, data)

    async def get_overview_layout(self):
        return await self._run(self.management.get_overview_layout, request.username) if self.management else error_response(
            "Service not initialized", status_code=503)

    async def save_overview_layout(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid request", status_code=400)
        return await self._run(self.management.save_overview_layout, request.username, data)

    def _public_settings(self):
        return {key: self.config[key] for key in DEFAULTS if key in self.config}

    async def get_settings(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        try:
            result = self._public_settings()
            result["quick_start_completed"] = await asyncio.to_thread(self.management.quick_start_completed, request.username)
        except Exception:
            logger.error("Rule Sentinel could not read quick start state")
            result = self._public_settings()
            result["quick_start_completed"] = None
        return json_response(result)

    async def complete_quick_start(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data != {}:
            return error_response("Invalid request", status_code=400)
        async with self._settings_lock:
            return await self._run(self.management.complete_quick_start, request.username, dict(self.config))

    async def _change_settings(self, data, group_change=False, group_settings=False):
        async with self._settings_lock:
            if self._closing:
                raise RuntimeError("plugin is closing")
            candidate = dict(self.config)
            if group_settings:
                from .sentinel.group_settings import (
                    GROUP_KEYS, resolve_violation_groups, validate_group_key, validate_violation_group_members,
                )
                shared_keys = {"shared_violation_rules", "shared_violation_groups"}
                shared_write = set(data) == {"platform_id", "group_id", "shared_violation_groups", "expected_groups"}
                if (not shared_write and (set(data) != {"platform_id", "group_id", "overrides"}
                        or not isinstance(data["overrides"], dict)
                        or set(data["overrides"]) - (GROUP_KEYS - shared_keys))):
                    raise ValueError("invalid group settings")
                platform, group = data["platform_id"], data["group_id"]
                if not isinstance(platform, str) or not isinstance(group, str):
                    raise ValueError("invalid group identity")
                key = f"{platform}/{group}"
                validate_group_key(key)
                overrides = dict(candidate["group_overrides"])
                previous = overrides.get(key, {})
                if shared_write:
                    expected = resolve_violation_groups({"shared_violation_groups": data["expected_groups"]})
                    if expected != resolve_violation_groups(previous):
                        raise VersionConflict("shared count groups changed")
                    submitted = resolve_violation_groups({"shared_violation_groups": data["shared_violation_groups"]})
                    updated = {k: v for k, v in previous.items() if k not in shared_keys}
                    if submitted:
                        updated["shared_violation_groups"] = submitted
                else:
                    updated = {k: v for k, v in data["overrides"].items() if k not in GROUP_CHAT_KEYS}
                    updated.update({k: v for k, v in previous.items() if k in shared_keys})
                    updated.update(merge_group_chat_settings(previous, data["overrides"]))
                if updated:
                    overrides[key] = updated
                else:
                    overrides.pop(key, None)
                candidate["group_overrides"] = overrides
            elif group_change:
                if set(data) != {"platform_id", "group_id", "enabled"} or type(data["enabled"]) is not bool:
                    raise ValueError("invalid group setting")
                platform, group = data["platform_id"], data["group_id"]
                if any(not isinstance(value, str) or not value.strip() or "/" in value or len(value) > 128
                       or value != value.strip() for value in (platform, group)):
                    raise ValueError("invalid group identity")
                entry = f"{platform}/{group}"
                groups = list(candidate["monitoring_groups"])
                should_list = data["enabled"] == (candidate["monitoring_mode"] == "allowlist")
                groups = [item for item in groups if item != entry]
                if should_list:
                    groups.append(entry)
                candidate["monitoring_groups"] = groups
            else:
                if not data or set(data) - (set(DEFAULTS) - {"group_overrides"}):
                    raise ValueError("invalid settings")
                candidate.update(data)
            validate_settings(candidate)
            if group_settings and shared_write and submitted:
                rules = await asyncio.to_thread(self.management.list_rules, request.username, platform, group)
                validate_violation_group_members(submitted, expected, rules)
            remember_group = f"{data['platform_id']}/{data['group_id']}" if group_change or group_settings else None
            changed = {key for key in candidate if candidate[key] != self.config.get(key)}
            if candidate != self.config or remember_group is not None:
                await asyncio.to_thread(self.settings_store.save, candidate, remember_group=remember_group)
            if changed and changed <= LIVE_SETTING_KEYS:
                self.config.update({key: candidate[key] for key in changed})
            elif candidate != self.config:
                self.config.clear()
                self.config.update(candidate)
                try:
                    await self._stop_monitoring()
                except Exception:
                    self.start_error = "stop_failed"
                    raise
                await self._start_monitoring()
            elif self.start_error and self.host is None:
                await self._start_monitoring()
            return {"settings": self._public_settings(), "monitoring": "dry_run" if self.intake else "disabled",
                    "start_error": self.start_error}

    async def _settings_request(self, group_change=False, group_settings=False):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        data = await self._payload()
        if data is None:
            return error_response("Invalid request", status_code=400)
        task = asyncio.create_task(self._change_settings(data, group_change, group_settings))
        # A disconnected dashboard must not cancel an in-progress host transition.
        task.add_done_callback(lambda finished: None if finished.cancelled() else finished.exception())
        try:
            return json_response(await asyncio.shield(task))
        except VersionConflict:
            return error_response("共享计数已被修改, 请重新打开后再保存.", status_code=409)
        except (ValueError, TypeError, KeyError):
            return error_response("Invalid settings", status_code=400)
        except Exception:
            logger.error("Rule Sentinel settings update failed")
            return error_response("Settings update failed", status_code=500)

    async def save_settings(self):
        return await self._settings_request()

    async def set_group_monitoring(self):
        return await self._settings_request(group_change=True)

    async def save_group_settings(self):
        return await self._settings_request(group_settings=True)

    async def list_providers(self):
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        try:
            providers = self.context.get_all_providers()
            return json_response([{"id": item.provider_config["id"]} for item in providers
                                  if isinstance(item.provider_config.get("id"), str)])
        except Exception:
            return error_response("Provider list unavailable", status_code=500)

    async def list_image_model_options(self):
        """Return providers with their declared image capability for the picker."""
        if self.management is None:
            return error_response("Service not initialized", status_code=503)
        if not self.management.actor_allowed(request.username):
            return error_response("Not authorized", status_code=403)
        try:
            providers = []
            for item in self.context.get_all_providers():
                config = getattr(item, "provider_config", None)
                provider_id = config.get("id") if isinstance(config, dict) else None
                if not isinstance(provider_id, str) or not provider_id:
                    continue
                try:
                    model = item.get_model()
                except Exception:
                    model = ""
                providers.append({"id": provider_id, "model": model if isinstance(model, str) else "",
                                  "modalities": list(declared_modalities(config) or ()),
                                  "image_capability": image_capability(config),
                                  "tool_capability": tool_capability(config)})
            order = {"image": 0, "undeclared": 1, "no_image": 2}
            providers.sort(key=lambda entry: (order.get(entry["image_capability"], 3), entry["id"]))
            framework_default = ""
            try:
                settings = self.context.get_config().get("provider_settings")
                value = settings.get("default_image_caption_provider_id") if isinstance(settings, dict) else ""
                if isinstance(value, str):
                    framework_default = value
            except Exception:
                framework_default = ""
            return json_response({"providers": providers, "framework_caption_provider_id": framework_default})
        except Exception:
            return error_response("Provider list unavailable", status_code=500)

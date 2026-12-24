import shutil
import subprocess
import unittest
import importlib.util
import re
from pathlib import Path


class ManagementUiTests(unittest.TestCase):
    def test_accessibility_and_text_contract(self):
        for name, check in (
            ("image viewer icons", self._check_image_viewer_zoom_buttons_have_accessible_icons),
            ("feedback accessibility", self._check_operation_feedback_is_accessible_and_respects_reduced_motion),
            ("records rendering", self._check_records_view_uses_bridge_and_text_rendering),
            ("typography", self._check_typography_distinguishes_headings_help_and_field_values),
        ):
            with self.subTest(check=name):
                check()

    def test_theme_and_status_contract(self):
        for name, check in (
            ("emphasis", self._check_record_and_rule_emphasis_are_distinct),
            ("notification records", self._check_notification_records_render_readable_chinese_summary),
            ("live badge", self._check_live_badge_alignment_and_shared_corner_radius),
            ("button colors", self._check_button_colors_remain_distinct_from_surfaces),
            ("neutral theme", self._check_neutral_theme_anchors_and_no_action_switch),
        ):
            with self.subTest(check=name):
                check()

    def test_layout_and_table_contract(self):
        for name, check in (
            ("responsive controls", self._check_management_layout_preserves_responsive_controls),
            ("record columns", self._check_record_table_column_sizes_do_not_depend_on_details),
            ("settings presentation", self._check_settings_save_and_monitor_status_presentation),
        ):
            with self.subTest(check=name):
                check()

    def test_motion_and_feedback_contract(self):
        for name, check in (
            ("tab slide", self._check_tab_changes_slide_and_editors_report_unsaved_state),
            ("copy button", self._check_raw_record_copy_button_is_icon_only),
            ("motion asset", self._check_motion_asset_is_loaded_and_respects_reduced_motion),
            ("hover lift", self._check_rule_and_group_hover_share_a_soft_animated_lift),
        ):
            with self.subTest(check=name):
                check()

    def test_image_viewer_zoom_drag_and_close(self):
        if not shutil.which("node"):
            self.skipTest("node is unavailable")
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_image_viewer_probe.mjs"),
                                 str(root / "views" / "management" / "app.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_review_pending_apply_retry_and_executing_states(self):
        if not shutil.which("node"):
            self.skipTest("node is unavailable")
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_review_probe.mjs"),
                                 str(root / "views" / "management" / "overview.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def _check_image_viewer_zoom_buttons_have_accessible_icons(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        for name, label in (("out", "缩小图片"), ("in", "放大图片")):
            button = html.split(f'id="image-zoom-{name}"', 1)[1].split("</button>", 1)[0]
            self.assertIn(f'aria-label="{label}"', button)
            self.assertIn("<svg", button)
            self.assertIn('aria-hidden="true"', button)

    def test_group_names_and_monitoring_badge_states(self):
        if not shutil.which("node"):
            self.skipTest("node is unavailable")
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_status_probe.mjs"),
                                 str(root / "views" / "management" / "app.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_feedback_timers_and_close_are_independent(self):
        if not shutil.which("node"):
            self.skipTest("node is unavailable")
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_feedback_probe.mjs"),
                                 str(root / "views" / "management" / "app.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def _check_operation_feedback_is_accessible_and_respects_reduced_motion(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="feedback-region" class="feedback-region" aria-live="polite" aria-relevant="additions"', html)
        self.assertIn('close.setAttribute("aria-label", "关闭提示")', script)
        self.assertRegex(css, r'\.feedback-region\s*\{[^}]*top:\s*8px;\s*right:\s*8px')
        self.assertIn('flex-direction: column', css)
        self.assertRegex(css, r'\.feedback-toast\s*\{[^}]*min-height:\s*50px')
        self.assertRegex(css, r'\.feedback-toast\s*\{[^}]*border:\s*2px solid')
        for tone in ("success", "warning", "error"):
            self.assertIn(f'.feedback-toast[data-tone="{tone}"]', css)
        self.assertIn('@keyframes feedback-enter', css)
        self.assertIn('@keyframes feedback-exit', css)
        self.assertIn('translateX(26px)', css)
        self.assertIn('.feedback-toast.is-leaving { animation: feedback-exit 180ms', css)
        self.assertIn('.feedback-toast, .feedback-toast.is-leaving { animation: none; }', css)
        self.assertIn('.feedback-countdown circle {', css)
        self.assertIn('stroke-width: 3', css)
        self.assertIn('.feedback-timer {', css)
        self.assertIn('inset: 2px', css)
        self.assertNotIn('has-countdown', css)
        self.assertIn('countdown?.pause()', script)
        self.assertIn('svg.setAttribute("viewBox", "0 0 26 26")', script)
        self.assertIn('content = content.slice(0, -1)', script)

    def test_unmodified_astrbot_bridge_detects_silent_close(self):
        self._run_management_sse_probe()

    def test_bridge_close_callback_reconnects_immediately(self):
        self._run_management_sse_probe("closed-callback")

    def _run_management_sse_probe(self, *args):
        if not shutil.which("node"):
            self.skipTest("node is unavailable")
        spec = importlib.util.find_spec("astrbot")
        if spec is None or spec.origin is None:
            self.skipTest("AstrBot bridge is unavailable")
        bridge = Path(spec.origin).parent / "dashboard" / "plugin_page_bridge.js"
        if not bridge.is_file():
            self.skipTest("AstrBot bridge script is unavailable")
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_sse_probe.mjs"),
                                 str(root / "views" / "management" / "app.js"), str(bridge), *args],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def _check_records_view_uses_bridge_and_text_rendering(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        for identifier in ("refresh-group", "records-next", "records-status", "records-table", "records-body"):
            self.assertIn(f'id="{identifier}"', html)
        for heading in ("时间", "结果", "规则 ID", "理由摘要", "模型延迟"):
            self.assertIn(heading, html)
        headers = html.split('<table id="records-table">', 1)[1].split('</thead>', 1)[0]
        for removed in ("执行状态", "动作 / 时长", "消息标识"):
            self.assertNotIn(removed, headers)
        for section in ("消息标识", "判定理由", "处理动作", "判定过程", "查看原始记录"):
            self.assertIn(section, script)
        self.assertIn('{before_id: recordsCursor}', script)
        self.assertIn('>加载更早</button>', html)
        self.assertIn('JSON.stringify(latest, null, 2)', script)
        self.assertIn('tr.addEventListener("click", toggle)', script)
        self.assertIn('id="audit"', html)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("fetch(", script)
        self.assertNotIn("localStorage", script)
        self.assertNotIn("sessionStorage", script)
        for code in ("model_not_configured", "invalid_configuration", "lock_in_use", "start_failed"):
            self.assertIn(code, script)
        self.assertIn("<summary>排查</summary>", html)
        self.assertIn('id="available-group-select"', html)
        for identifier in ('platform-select', 'platform', 'group'):
            self.assertNotIn(f'id="{identifier}"', html)
        self.assertIn('id="refresh-available-groups"', html)
        self.assertIn('id="group-select"', html)
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        self.assertIn(':root[data-theme="dark"]', css)
        self.assertIn(':root[data-theme="light"]', css)
        self.assertIn('prefers-color-scheme: dark', css)
        for tab in ("records", "rules", "groups", "status", "settings"):
            self.assertIn(f'id="tab-{tab}"', html)
            self.assertIn(f'id="panel-{tab}"', html)

    def _check_management_layout_preserves_responsive_controls(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        self.assertEqual(html.count("<h1"), 1)
        for identifier in ("page-title", "filter-options", "filter-summary", "rule-group-picker", "stat-latency"):
            self.assertIn(f'id="{identifier}"', html)
        self.assertNotIn('id="cancel-rule"', html)
        self.assertNotIn('取消编辑</button>', html)
        self.assertIn('id="new-rule" class="primary" type="button" aria-controls="rule-form" aria-expanded="false"', html)
        self.assertIn('id="preview" class="primary" type="button">保存</button>', html)
        self.assertNotIn('id="confirm"', html)
        self.assertNotIn('id="preview-result"', html)
        self.assertIn('>所有群</option>', html)
        save_bar = css.split('.save-bar {', 1)[1].split('}', 1)[0]
        self.assertIn('background: none', save_bar)
        self.assertIn('border: 0', save_bar)
        self.assertIn('width: fit-content', save_bar)
        self.assertNotIn('.save-bar > .primary { width: 100%', css)
        self.assertIn('.save-bar > .primary { min-height: 44px; }', css)
        self.assertNotIn('padding', css.split('.save-bar > .primary {', 1)[1].split('}', 1)[0])
        self.assertNotIn('.save-bar.is-dirty', css)
        self.assertIn('input.is-invalid, select.is-invalid, textarea.is-invalid,', css)
        self.assertNotIn('.editor-footer', css)
        self.assertNotIn('.editor-footer', html)
        self.assertNotIn("确认保存</button>", html)
        self.assertNotIn('<option value="priority">', html)
        self.assertNotIn('rule_selection_strategy', html + script)
        self.assertIn('id="setting-equal_priority_policy"', html)
        self.assertNotIn("管理员优先级", html + script)
        self.assertIn('aria-describedby="rule-priority-help"', html)
        self.assertIn('数值越大越优先', html)
        self.assertIn('aria-describedby="equal-priority-help"', html)
        self.assertIn('id="action-list" role="list"', html)
        self.assertIn('id="action-order-status"', html)
        self.assertIn('按方向键', html)
        self.assertIn('#action-list .form-panel, #action-list .action-drop-placeholder', css)
        self.assertIn('--action-card-highlight: hsl(var(--action-hue, 180) 55% var(--action-badge-lightness))', css)
        self.assertNotRegex(css, r'\.form-panel\.is-dragging\s*\{[^}]*border-color:\s*var\(--action-card-highlight\)')
        self.assertRegex(css, r'\.form-panel\.is-dragging\s*>\s*\*\s*\{[^}]*opacity:\s*\.5')
        self.assertRegex(css, r'\.action-drop-placeholder\s*\{[^}]*border:\s*2px dashed var\(--action-card-highlight\)')
        self.assertRegex(css, r'\.action-drop-placeholder\s*\{[^}]*color:\s*var\(--action-card-highlight\)')
        self.assertRegex(css, r'\.action-drop-placeholder\s*\{[^}]*background:\s*var\(--action-card-background\)')
        self.assertIn('cell.setAttribute("data-label"', script)
        self.assertIn('event.key === "ArrowRight"', script)
        self.assertIn("@media (max-width: 900px)", css)
        self.assertIn('content: attr(data-label)', css)
        self.assertIn('<header class="app-header">', html)
        self.assertNotIn('class="sidebar"', html)
        self.assertRegex(css, r"\.workspace\s*\{[^}]*\bwidth:\s*100%")
        self.assertNotIn("grid-template-columns: 208px", css)
        self.assertNotIn('class="scope-bar"', html)
        self.assertLess(html.index('id="panel-groups"'), html.index('id="available-group-select"'))
        self.assertLess(html.index('id="panel-groups"'), html.index('id="monitor-group"'))
        self.assertIn('id="version" type="hidden"', html)
        self.assertIn('id="groups-status-body"', html)

    def _check_typography_distinguishes_headings_help_and_field_values(self):
        root = Path(__file__).resolve().parents[1]
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        for token in ("--weight-heading: 700", "--weight-section: 650", "--weight-label: 600",
                      "--weight-value: 500", "--weight-support: 400"):
            self.assertIn(token, css)
        self.assertRegex(css, r'h1\s*\{[^}]*font-weight:\s*var\(--weight-heading\)')
        self.assertRegex(css, r'label\s*\{[^}]*font-weight:\s*var\(--weight-label\)')
        self.assertRegex(css, r'select\s*\{[^}]*font-size:\s*14px;\s*font-weight:\s*var\(--weight-value\)')
        self.assertRegex(css, r'textarea::placeholder\s*\{[^}]*font-weight:\s*var\(--weight-support\)')
        self.assertIn('.group-row > div:first-child > p {', css)
        self.assertNotIn('.scope-id', css)

    def _check_record_and_rule_emphasis_are_distinct(self):
        root = Path(__file__).resolve().parents[1]
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        self.assertIn('box-shadow: inset 4px 0 0 var(--text)', css)
        self.assertIn('#records-table tr.record td:first-child { padding-left: 14px;', css)
        self.assertIn('#records-table tr.record td:first-child { padding-left: 0; }', css)
        self.assertIn('#records-table tr.record[aria-expanded="true"] { box-shadow: inset 4px', css)
        self.assertNotIn('.rule-card::before', css)
        current = css.split('.rule-current-config {', 1)[1].split('}', 1)[0]
        self.assertNotIn('border-left:', current)
        self.assertIn('background: var(--surface)', current)
        self.assertIn('.rule-action-number', css)

    def _check_tab_changes_slide_and_editors_report_unsaved_state(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        self.assertIn("slideTabPanel", script)
        self.assertIn("translate3d(${direction * 28}px, 0, 0)", script)
        for name in ("settings", "group", "rule"):
            self.assertIn(f'id="{name}-save-bar" class="save-bar"', (root / "views" / "management" / "index.html").read_text(encoding="utf-8"))
            self.assertIn(f"update{name.capitalize()}SaveState", script)
        self.assertIn('recordElement("button", "secondary record-detail-action", "撤销")', script)
        self.assertIn('.record-detail-heading .record-detail-action {', css)
        self.assertIn('id="notification-test" class="secondary" type="button">发送测试通知</button>',
                      (root / "views" / "management" / "index.html").read_text(encoding="utf-8"))
        self.assertIn('bridge.apiPost("notification-test", {})', script)

    def _check_notification_records_render_readable_chinese_summary(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        self.assertIn('el("notifications").addEventListener("click", () => showNotifications());', script)
        self.assertIn('bridge.apiGet("notifications", {limit: 50})', script)
        self.assertIn('submitted: "已提交", failed: "发送失败", unknown: "结果不明"', script)
        self.assertIn('row.label || "通知"', script)
        self.assertIn('row.summary', script)
        self.assertIn('还没有通知记录.', script)

    def _check_raw_record_copy_button_is_icon_only(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        self.assertIn('recordCopyButton(rawText, "复制原始记录")', script)
        self.assertIn('recordCopyButton(() => el("output").textContent, "复制排查输出")', script)
        self.assertIn("navigator.clipboard.writeText", script)
        self.assertIn("event.preventDefault();\n    event.stopPropagation();", script)
        self.assertIn(".record-raw-copy {", css)
        self.assertIn(".record-raw-copy-icon { width: 14px; height: 14px; }", css)
        self.assertIn('<div class="diagnostics-output"><pre id="output" aria-live="polite"></pre><span id="output-copy"></span></div>', html)
        self.assertIn(".diagnostics-output > #output-copy { position: absolute;", css)

    def _check_record_table_column_sizes_do_not_depend_on_details(self):
        root = Path(__file__).resolve().parents[1]
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        self.assertIn('#records-table { table-layout: fixed; }', css)
        for column in (2, 4, 5):
            self.assertRegex(css, rf'#records-table th:nth-child\({column}\)\s*\{{\s*width:\s*\d+px;')
        self.assertIn('scrollbar-gutter: stable', css)
        self.assertIn('#records-table th:last-child, #records-table tr.record td:last-child { padding-right: 14px; }', css)

    def _check_settings_save_and_monitor_status_presentation(self):
        root = Path(__file__).resolve().parents[1]
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('.settings-footer', css)
        self.assertNotIn('class="settings-footer"', html)
        save_bar = html.split('<div id="settings-save-bar" class="save-bar">', 1)[1].split('</div>', 1)[0]
        self.assertIn('id="settings-save"', save_bar)
        self.assertIn('id="settings-save-state"', save_bar)
        self.assertIn('id="settings-status" class="notice" aria-live="polite"', save_bar)
        self.assertLess(html.index('id="settings-save-bar"'), html.index('class="settings-jump"'))
        self.assertLess(html.index('id="group-save-bar"'), html.index('id="group-detail-name"'))
        self.assertLess(html.index('id="rule-save-bar"'), html.index('id="rule-group-picker"'))
        self.assertIn('id="live-status" class="badge live-status" data-tone="warning"', html)
        self.assertIn('<th>监控状态</th>', html)
        self.assertIn('<table id="groups-status-table"><colgroup>', html)
        self.assertIn('#groups-status-table col:nth-child(8) { width: 17%; }', css)
        status = css.split('.status-main {', 1)[1].split('}', 1)[0]
        self.assertNotIn('border-left:', status)
        self.assertNotIn('.status-main > strong::before', css)
        self.assertNotIn('.action-progress li::before', css)
        for tone in ('success', 'warning'):
            self.assertIn(f'.status-main[data-tone="{tone}"] > strong {{ color: var(--signal-{tone}-line); }}', css)

    def _check_live_badge_alignment_and_shared_corner_radius(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        actions = html.split('<div id="records-actions" class="records-actions" hidden>', 1)[1].split('</div>', 1)[0]
        self.assertIn('id="live-status" class="badge live-status"', actions)
        self.assertIn('id="refresh-group"', actions)
        self.assertIn('.records-actions { display: flex; align-items: center; gap: 10px; }', css)
        self.assertIn('el("records-actions").hidden = name !== "records"', script)
        self.assertIn('--radius: 15px;', css)
        self.assertIn('--radius-sm: var(--radius);', css)
        self.assertIn('--radius-lg: var(--radius);', css)
        self.assertRegex(css, r'\.monitor-badge, \.badge\s*\{[^}]*border-radius:\s*0;\s*font-size:\s*12px;')
        self.assertNotIn('setting-monitoring_enabled', html + script)
        self.assertNotIn('启用群消息监控', html)
        self.assertIn('setting-action_execution_enabled', html)
        self.assertIn('id="monitor-group"', html)

    def _check_button_colors_remain_distinct_from_surfaces(self):
        root = Path(__file__).resolve().parents[1]
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        button = css.split('\nbutton {', 1)[1].split('}', 1)[0]
        card = css.split('.rule-card, .status-panel {', 1)[1].split('}', 1)[0]
        self.assertIn('border-radius: var(--radius-lg)', button)
        self.assertIn('border-radius: var(--radius-lg)', card)
        self.assertIn('background: var(--button-bg)', button)
        self.assertIn('border: 1px solid var(--button-border)', button)
        self.assertIn('background: var(--button-hover-bg)', css)
        self.assertIn('background: var(--button-disabled-bg)', css)
        self.assertIn('.feedback-countdown circle {', css)
        self.assertIn('stroke-width: 3', css)
        self.assertIn('.primary { color: var(--primary-text); background: var(--primary)', css)
        self.assertIn('.tabs button {', css)
        self.assertIn('background: transparent', css.split('.feedback-close {', 1)[1].split('}', 1)[0])

        def contrast(a, b):
            def luminance(color):
                channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
                linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
                return sum(v * w for v, w in zip(linear, (0.2126, 0.7152, 0.0722)))
            high, low = sorted((luminance(a), luminance(b)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        for section in (css.split(':root {', 1)[1].split('}', 1)[0],
                        css.split(':root[data-theme="dark"] {', 1)[1].split('}', 1)[0]):
            tokens = dict(re.findall(r'(--[\w-]+):\s*(#[0-9a-fA-F]{6})\s*;', section))
            self.assertNotEqual(tokens['--button-bg'], tokens['--raised'])
            self.assertGreaterEqual(contrast(tokens['--text'], tokens['--button-bg']), 4.5)
            for surface in ('--button-bg', '--raised', '--surface'):
                self.assertGreaterEqual(contrast(tokens['--button-border'], tokens[surface]), 3)

    def _check_motion_asset_is_loaded_and_respects_reduced_motion(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        motion = (root / "views" / "management" / "motion.js").read_text(encoding="utf-8")
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        self.assertIn('src="./motion.js"', html)
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertIn("prefers-reduced-motion", (root / "views" / "management" / "app.js").read_text(encoding="utf-8"))
        self.assertNotIn('stat-', motion)
        self.assertNotIn("textContent =", motion)
        self.assertIn('.tabs button[aria-selected="true"]::after', css)
        self.assertIn('.tabs.has-glide button[aria-selected="true"]::after', css)
        script = (root / "views" / "management" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('behavior: "smooth"', script)
        self.assertEqual(script.count('behavior: prefersReducedMotion() ? "auto" : "smooth"'), 6)

    def _check_rule_and_group_hover_share_a_soft_animated_lift(self):
        root = Path(__file__).resolve().parents[1]
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        common = css.split('.rule-card, .group-row {', 1)[1].split('}', 1)[0]
        self.assertIn('transition: border-color var(--dur-base) var(--ease-out), box-shadow var(--dur-base) var(--ease-out), transform var(--dur-base) var(--ease-out)', common)
        self.assertIn('@media (hover: hover)', css)
        hover = css.split('.rule-card:hover:not(.is-editing), .group-row:hover:not(.is-editing) {', 1)[1].split('}', 1)[0]
        self.assertIn('border-color: var(--text)', hover)
        self.assertIn('box-shadow: var(--card-hover-shadow)', hover)
        self.assertIn('transform: translateY(-2px)', hover)
        self.assertNotIn('0 0 0 2px var(--text)', css)
        editing = css.split('.rule-card.is-editing, .group-row.is-editing {', 1)[1].split('}', 1)[0]
        self.assertIn('border-width: 1px', editing)
        self.assertIn('prefers-reduced-motion: reduce', css)

    def _check_neutral_theme_anchors_and_no_action_switch(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        css = (root / "views" / "management" / "style.css").read_text(encoding="utf-8")
        self.assertIn('id="setting-llm_no_action_reason_enabled" type="checkbox"', html)
        self.assertIn("记录判定理由", html)
        self.assertIn("包括命中规则执行动作, 未命中不执行动作", html)
        self.assertIn("模型无法确定需要人工复核的理由", html)
        self.assertIn("关闭后不请求或记录判定理由", html)
        self.assertIn("修改后对之后开始的判定生效", html)
        self.assertIn("不影响历史记录", html)
        self.assertNotIn("未违反规则时记录理由", html)
        self.assertNotIn("无动作", html)
        self.assertIn("--ground: #ffffff", css)
        self.assertIn("--ground: #1a1a1a", css)
        self.assertIn("--raised: #242424", css)
        self.assertNotIn("--green", css)
        self.assertIn('.monitor-badge[data-tone="success"]', css)
        self.assertIn('.monitor-badge[data-tone="warning"]', css)
        self.assertIn('--signal-success-bg: #b8e0c0', css)
        self.assertIn('--signal-success-ink: #14532d', css)
        self.assertIn('--signal-warning-bg: #f3d18a', css)
        self.assertIn('--signal-warning-ink: #663f00', css)
        for tone in ('success', 'warning'):
            self.assertRegex(css, rf'\.monitor-badge\[data-tone="{tone}"\][^{{]*\{{ color: var\(--signal-{tone}-line\);')
        self.assertIn('.badge.record-executed { font-weight: 500; }', css)
        self.assertNotIn('background:', css.split('.monitor-badge, .badge {', 1)[1].split('}', 1)[0])
        self.assertIn('--amber: var(--signal-warning-ink)', css)
        self.assertIn('--amber-bg: var(--signal-warning-bg)', css)
        reason_rule = css.split('.record-reason-fallback {', 1)[1].split('}', 1)[0]
        self.assertIn('color: var(--muted)', reason_rule)
        self.assertIn('font-style: italic', reason_rule)
        self.assertNotIn('font-family', reason_rule)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_record_status_rules_filters_and_sort(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_redesign_probe.mjs"),
                                 str(root / "views" / "management" / "app.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_group_selection_loads_restores_and_refreshes(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_selection_probe.mjs"),
                                 str(root / "views" / "management" / "app.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_rule_history_uses_scoped_request_and_text_rendering(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "views" / "management" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="history"', html)
        result = subprocess.run([shutil.which("node"), str(root / "tests" / "management_ui_probe.mjs"),
                                 str(root / "views" / "management" / "app.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

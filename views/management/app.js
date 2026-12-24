const bridge = window.AstrBotPluginView;
const el = (id) => document.getElementById(id);
function showFeedback(message, tone = "success") {
  const region = el("feedback-region");
  const toast = document.createElement("div");
  toast.className = "feedback-toast";
  toast.setAttribute("data-tone", tone);
  let content = typeof message === "string" ? message : String(message ?? "");
  if (content.endsWith(".") && !content.endsWith("..")) content = content.slice(0, -1);
  const text = document.createElement("span");
  text.className = "feedback-message";
  text.textContent = content;
  const timerBox = document.createElement("span");
  timerBox.className = "feedback-timer";
  const close = document.createElement("button");
  close.type = "button";
  close.className = "feedback-close";
  close.setAttribute("aria-label", "关闭提示");
  if (typeof document.createElementNS === "function") {
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("class", "feedback-close-icon");
    icon.setAttribute("viewBox", "0 0 16 16");
    icon.setAttribute("aria-hidden", "true");
    icon.setAttribute("focusable", "false");
    for (const [x1, y1, x2, y2] of [[4.5, 4.5, 11.5, 11.5], [11.5, 4.5, 4.5, 11.5]]) {
      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      for (const [name, value] of Object.entries({x1, y1, x2, y2})) line.setAttribute(name, String(value));
      icon.appendChild(line);
    }
    close.appendChild(icon);
  } else {
    close.textContent = "\u00d7";
  }
  const duration = tone === "success" ? 3000 : 6000;
  let remaining = duration;
  let startedAt = 0;
  let timer = null;
  let exitTimer = null;
  let countdown = null;
  let leaving = false;
  let manuallyClosed = false;
  let outline = null;
  if (typeof document.createElementNS === "function" && !prefersReducedMotion()) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const track = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    const arc = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    if (typeof arc.animate === "function") {
      svg.setAttribute("class", "feedback-countdown");
      svg.setAttribute("viewBox", "0 0 26 26");
      svg.setAttribute("aria-hidden", "true");
      svg.setAttribute("focusable", "false");
      for (const [name, value] of Object.entries({cx: "13", cy: "13", r: "11.5", pathLength: "100"})) {
        track.setAttribute(name, value);
        arc.setAttribute(name, value);
      }
      track.setAttribute("class", "feedback-countdown-track");
      arc.setAttribute("class", "feedback-countdown-arc");
      svg.appendChild(track);
      svg.appendChild(arc);
      timerBox.appendChild(svg);
      outline = arc;
    }
  }
  timerBox.appendChild(close);
  const resetCountdown = () => {
    if (!outline) return;
    countdown?.cancel();
    countdown = null;
    outline.style.strokeDashoffset = String(-100 * (1 - remaining / duration));
  };
  const pause = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
      remaining = Math.max(0, remaining - (performance.now() - startedAt));
      countdown?.pause();
    }
    if (leaving && !manuallyClosed && exitTimer !== null) {
      clearTimeout(exitTimer);
      exitTimer = null;
      leaving = false;
      remaining = Math.max(remaining, 1000);
      resetCountdown();
      toast.classList.remove("is-leaving");
      toast.classList.add("is-restored");
    }
  };
  const dismiss = (manual = false) => {
    if (leaving) {
      if (manual) manuallyClosed = true;
      return;
    }
    pause();
    leaving = true;
    manuallyClosed = manual;
    if (prefersReducedMotion()) {
      toast.remove();
      return;
    }
    toast.classList.add("is-leaving");
    exitTimer = setTimeout(() => {
      exitTimer = null;
      toast.remove();
    }, 180);
  };
  const schedule = () => {
    if (leaving || timer !== null || toast.matches?.(":hover, :focus-within")) return;
    startedAt = performance.now();
    if (outline) {
      resetCountdown();
      countdown = outline.animate([{strokeDashoffset: outline.style.strokeDashoffset}, {strokeDashoffset: "-100"}],
        {duration: remaining, easing: "linear", fill: "forwards"});
    }
    timer = setTimeout(() => {
      timer = null;
      remaining = 0;
      if (!toast.matches?.(":hover, :focus-within")) dismiss();
    }, remaining);
  };
  close.addEventListener("click", () => dismiss(true));
  toast.addEventListener("mouseenter", pause);
  toast.addEventListener("mouseleave", schedule);
  toast.addEventListener("focusin", pause);
  toast.addEventListener("focusout", () => queueMicrotask(schedule));
  toast.appendChild(text);
  toast.appendChild(timerBox);
  region.insertBefore(toast, region.children[0] || null);
  region.scrollTop = 0;
  schedule();
}
function feedbackError(error, prefix = "操作失败") {
  showFeedback(`${prefix}: ${error?.message || "未知错误"}`, "error");
}
window.SentinelOverview?.setFeedback(showFeedback);
let pending = null;
let revision = 0;
let auditCursor = 0;
let auditScope = "";
let outputRevision = 0;
let saving = false;
const ruleTogglesInFlight = new Set();
let recordsCursor = null;
let recordsRevision = 0;
let rulesRevision = 0;
let knownGroups = [];
let knownPlatforms = [];
let availableGroups = [];
let availableGroupsRevision = 0;
let availableGroupsLoading = false;
let availableGroupSaving = false;
let availableGroupNamePending = false;
let selectedScope = {platform_id: "", group_id: ""};
let recordsScope = {platform_id: "", group_id: ""};
let recordsStateRevision = 0;
let recordsScopeTouched = false;
let liveStarted = false;
let groupsLoaded = false;
let groupsLoadFailed = false;
let runtimeStatus = null;
let groupSummaries = new Map();
let groupSummaryFailures = new Set();
let allGroupsRevision = 0;
let allGroupsLoading = false;
let availableProviders = [];
let availableImageProviders = [];
let frameworkCaptionProvider = "";
let stateSave = Promise.resolve();
let stateRevision = 0;
let summaryRevision = 0;
let recordsSummaryRevision = 0;
let loadedRecords = [];
let currentFilter = "all";
let currentExecutionFilter = "all";
let recordSearch = "";
let searchTimer = null;
let recordSort = "time_desc";
const TAB_NAMES = ["status", "records", "rules", "groups", "settings"];
let activeTab = "status";
let tabInteracted = false;
let tabDataReady = false;
let tabSave = Promise.resolve();
let tabRevision = 0;
let actionFollow = null;
let refreshTimer = null;
let autoRefreshing = false;
let resyncPending = false;
let streamId = null;
let streamGeneration = 0;
let streamFailures = 0;
let streamLastSeen = 0;
let streamWatchdog = null;
let reconnectTimer = null;
let retryTimer = null;
let summaryTimer = null;
let liveMode = "connecting";
const recordNodes = new Map();
const streamChanges = new Map();
const expandedMessages = new Set();
let currentSettings = null;
let settingsLoadFailed = false;
let quickStartCompleted = null;
let quickStartStateFailed = false;
let quickStartSaving = false;
let quickStartSaveFailed = false;
let openGuideGroupAfterAdd = false;
let groupSettingsSaving = false;
let groupTemplateDraftInitialized = false;
let groupReasonDraftInitialized = false;
let settingsSaveQueue = Promise.resolve();
const groupDrafts = new Map();
const groupRows = new Map();
let expandedGroupKey = null;
const ruleDescriptions = [];
let groupListMessage = true;
const DEFAULT_NOTICE_TEMPLATE = "有消息触发了规则 {rule_id}, 但目标是管理员/机器人, {action} 无法执行";
let editingScope = null;
let expandedRuleCard = null;
let suspendedRuleDraft = false;
let ruleDetail = null;
let visibleRuleDetail = null;
let ruleDetailRevision = 0;
let historyRevision = 0;
const nameLookups = new Set();

const panelTransitions = new WeakMap();
const detailsTransitions = new WeakMap();
const disclosureTiming = {duration: 260, easing: "cubic-bezier(.4, 0, .2, 1)", fill: "both"};

function canAnimateDisclosure(element) {
  return !prefersReducedMotion() && element?.isConnected === true &&
    typeof element.animate === "function" && typeof element.getBoundingClientRect === "function" &&
    typeof window.getComputedStyle === "function";
}
function panelFrame(panel) {
  const style = window.getComputedStyle(panel);
  return {height: `${panel.getBoundingClientRect().height}px`, opacity: style.opacity,
    paddingTop: style.paddingTop, paddingBottom: style.paddingBottom,
    marginTop: style.marginTop, marginBottom: style.marginBottom,
    borderTopWidth: style.borderTopWidth, borderBottomWidth: style.borderBottomWidth};
}
function collapsedFrame() {
  return {height: "0px", opacity: "0", paddingTop: "0px", paddingBottom: "0px",
    marginTop: "0px", marginBottom: "0px", borderTopWidth: "0px", borderBottomWidth: "0px"};
}
function cancelPanelTransition(panel) {
  const state = panelTransitions.get(panel);
  if (!state) return null;
  panelTransitions.delete(panel);
  state.animation.cancel();
  panel.style.overflow = state.overflow;
  panel.style.minHeight = state.minHeight;
  panel.inert = state.inert;
  return state;
}
function setPanelVisibility(panel, visible, {animate = true, force = false, onHidden = null, fromFrame = null} = {}) {
  const active = panelTransitions.get(panel);
  if (active?.visible === visible && !force) return;
  if (!active && !force && panel.hidden === !visible) return;
  const previousFrame = fromFrame || (active && canAnimateDisclosure(panel) ? panelFrame(panel) : null);
  cancelPanelTransition(panel);
  if (visible) panel.hidden = false;
  const finishImmediately = () => {
    panel.hidden = !visible;
    if (!visible) onHidden?.();
  };
  if (!animate || !canAnimateDisclosure(panel)) { finishImmediately(); return; }
  const naturalFrame = panelFrame(panel);
  if (!parseFloat(naturalFrame.height)) { finishImmediately(); return; }
  if (fromFrame && !active && Math.abs(parseFloat(fromFrame.height) - parseFloat(naturalFrame.height)) < 1) return;
  const state = {visible, overflow: panel.style.overflow, minHeight: panel.style.minHeight, inert: panel.inert};
  panel.style.overflow = "hidden";
  panel.style.minHeight = "0";
  panel.inert = visible ? state.inert : true;
  const start = previousFrame || (visible ? collapsedFrame() : naturalFrame);
  const end = visible ? naturalFrame : collapsedFrame();
  state.animation = panel.animate([start, end], disclosureTiming);
  panelTransitions.set(panel, state);
  state.animation.onfinish = () => {
    if (panelTransitions.get(panel) !== state) return;
    cancelPanelTransition(panel);
    panel.hidden = !visible;
    if (!visible) onHidden?.();
  };
}
function updateVisiblePanel(panel, update) {
  const before = canAnimateDisclosure(panel) && !panel.hidden ? panelFrame(panel) : null;
  update();
  if (before) setPanelVisibility(panel, true, {force: true, fromFrame: before});
}
function fadeInContent(node) {
  if (canAnimateDisclosure(node) && (!node.getClientRects || node.getClientRects().length)) node.animate([{opacity: 0}, {opacity: 1}],
    {duration: 180, easing: "ease-out"});
}
const tabTransitions = new WeakMap();
function slideTabPanel(panel, direction) {
  if (!direction || !canAnimateDisclosure(panel)) return;
  const previous = tabTransitions.get(panel);
  if (previous) previous.cancel();
  const animation = panel.animate([
    {opacity: 0, transform: `translate3d(${direction * 28}px, 0, 0)`},
    {opacity: 1, transform: "translate3d(0, 0, 0)"},
  ], {duration: 240, easing: "cubic-bezier(.22, 1, .36, 1)"});
  tabTransitions.set(panel, animation);
  animation.onfinish = () => {
    if (tabTransitions.get(panel) === animation) tabTransitions.delete(panel);
  };
}
function loadingFadeDelay(node) {
  return canAnimateDisclosure(node) && (!node.getClientRects || node.getClientRects().length)
    ? new Promise((resolve) => setTimeout(resolve, 180)) : Promise.resolve();
}
function setDetailsOpen(details, open, animate = false) {
  const active = detailsTransitions.get(details);
  if (active?.open === open && animate) return;
  if (!active && Boolean(details.open) === open) {
    details.querySelector?.(":scope > summary")?.setAttribute("aria-expanded", String(open));
    return;
  }
  const start = canAnimateDisclosure(details) ? details.getBoundingClientRect().height : 0;
  if (active) {
    detailsTransitions.delete(details);
    active.animation.cancel();
    details.style.overflow = active.overflow;
    for (const [child, inert] of active.children) child.inert = inert;
  }
  const summary = details.querySelector?.(":scope > summary");
  summary?.setAttribute("aria-expanded", String(open));
  details.classList?.toggle?.("is-closing", false);
  if (!animate || !summary || !canAnimateDisclosure(details)) { details.open = open; return; }
  details.open = true;
  const style = window.getComputedStyle(details);
  const number = (value) => Number.parseFloat(value) || 0;
  const closedHeight = summary.getBoundingClientRect().height + number(style.paddingTop) + number(style.paddingBottom) +
    number(style.borderTopWidth) + number(style.borderBottomWidth) +
    number(window.getComputedStyle(summary).marginTop) + number(window.getComputedStyle(summary).marginBottom);
  const openHeight = details.getBoundingClientRect().height;
  if (!openHeight || Math.abs(openHeight - closedHeight) < 1) { details.open = open; return; }
  const state = {open, overflow: details.style.overflow,
    children: Array.from(details.children).filter((child) => child !== summary).map((child) => [child, child.inert])};
  details.style.overflow = "hidden";
  details.classList.toggle("is-closing", !open);
  for (const [child, inert] of state.children) child.inert = open ? inert : true;
  state.animation = details.animate([{height: `${start}px`}, {height: `${open ? openHeight : closedHeight}px`}], disclosureTiming);
  detailsTransitions.set(details, state);
  state.animation.onfinish = () => {
    if (detailsTransitions.get(details) !== state) return;
    detailsTransitions.delete(details);
    details.open = open;
    details.style.overflow = state.overflow;
    details.classList.toggle("is-closing", false);
    for (const [child, inert] of state.children) child.inert = inert;
    state.animation.cancel();
  };
}
document.addEventListener("click", (event) => {
  const summary = event.target?.closest?.("summary");
  const details = summary?.parentElement;
  if (!details || details.tagName !== "DETAILS" || event.defaultPrevented || event.button !== 0 ||
      event.target.closest?.("a, button, input, select, textarea")) return;
  event.preventDefault();
  setDetailsOpen(details, !(detailsTransitions.get(details)?.open ?? details.open), true);
});

function updateFilterSummary() {
  const active = currentFilter !== "all" || currentExecutionFilter !== "all" || recordSort !== "time_desc" || !recordsAll();
  el("filter-summary").textContent = active ? "筛选与排序 (已调整)" : "筛选与排序";
}
if (typeof window.matchMedia === "function") {
  const compactFilters = window.matchMedia("(max-width: 700px)");
  setDetailsOpen(el("filter-options"), !compactFilters.matches);
  compactFilters.addEventListener("change", (event) => { setDetailsOpen(el("filter-options"), !event.matches); });
}
function rememberTab(name) {
  tabInteracted = true;
  const currentRevision = ++tabRevision;
  tabSave = tabSave.catch(() => {}).then(async () => {
    try {
      await bridge.ready();
      if (currentRevision !== tabRevision) return;
      await bridge.apiPost("ui-state", {active_tab: name});
    } catch {
      if (currentRevision === tabRevision) showFeedback("无法保存上次打开的页面.", "error");
    }
  });
}
function selectTab(name, {remember = true, updateData = true} = {}) {
  if (!TAB_NAMES.includes(name)) return;
  const previousTab = activeTab;
  if (name !== "rules") stopActionFollow();
  if (name !== "groups") openGuideGroupAfterAdd = false;
  activeTab = name;
  if (remember) rememberTab(name);
  const titles = {
    records: ["判定记录", "查看判定和执行结果, 可按群筛选."],
    rules: ["群规则", "管理所选群的规则和处理动作."],
    groups: ["群管理", "管理各群的监控, 名称和处理方式."],
    status: ["总览", "查看待复核事项, 服务状态和群情况."],
    settings: ["设置", "管理监控, 判定和群规守卫问答."],
  };
  el("page-title").textContent = titles[name][0];
  el("page-description").textContent = titles[name][1];
  el("live-status").hidden = name !== "records";
  el("refresh-group").hidden = name !== "records";
  el("records-actions").hidden = name !== "records";
  el("new-rule").hidden = name !== "rules";
  el("overview-customize").hidden = name !== "status";
  el("group-picker").hidden = name !== "rules";
  for (const tab of TAB_NAMES) {
    el(`tab-${tab}`).setAttribute("aria-selected", String(tab === name));
    el(`panel-${tab}`).hidden = tab !== name;
  }
  el("tab-loading").hidden = true;
  el("page-content").hidden = false;
  slideTabPanel(el(`panel-${name}`), Math.sign(TAB_NAMES.indexOf(name) - TAB_NAMES.indexOf(previousTab)));
  window.SentinelOverview?.setActive(name === "status");
  if (updateData && tabDataReady) {
    ensureLive();
    if (name === "records" && previousTab !== "records") refreshVisibleRecords();
    if (name === "status") { loadSummary(); loadAllGroupSummaries(); }
    if (name === "groups" && groupsLoaded) refreshGroupCounts();
  }
}
el("records-execution-filter").addEventListener("change", () => {
  currentExecutionFilter = el("records-execution-filter").value;
  updateFilterSummary();
  loadedRecords.sort(compareRecords);
  renderRecords(loadedRecords);
});
el("records-search").addEventListener("input", () => {
  if (searchTimer !== null) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    searchTimer = null;
    recordSearch = el("records-search").value.trim().toLocaleLowerCase();
    renderRecords(loadedRecords);
  }, 200);
});
el("records-sort").addEventListener("change", () => {
  recordSort = el("records-sort").value;
  updateFilterSummary();
  loadedRecords.sort(compareRecords);
  renderRecords(loadedRecords);
});
for (const tab of TAB_NAMES) {
  el(`tab-${tab}`).addEventListener("click", () => selectTab(tab));
  el(`tab-${tab}`).addEventListener("keydown", (event) => {
    const tabs = TAB_NAMES;
    const index = tabs.indexOf(tab);
    const next = event.key === "ArrowRight" || event.key === "ArrowDown" ? (index + 1) % tabs.length :
      event.key === "ArrowLeft" || event.key === "ArrowUp" ? (index + tabs.length - 1) % tabs.length :
      event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : -1;
    if (next < 0) return;
    event.preventDefault();
    selectTab(tabs[next]);
    el(`tab-${tabs[next]}`).focus();
  });
}
el("records-decision-filter").addEventListener("change", () => {
  currentFilter = el("records-decision-filter").value;
  updateFilterSummary();
  loadedRecords.sort(compareRecords);
  renderRecords(loadedRecords);
});

function updateFilterCounts(summary) {
  const counts = summary?.status_counts || {};
  for (const [id, label, value] of [
    ["decision-option-all", "全部", summary?.total_messages],
    ["execution-option-all", "全部", summary?.total_messages],
    ["decision-option-no_action", "未违反规则", summary ? (counts.no_action || 0) : null],
    ["decision-option-skipped", "跳过", summary ? (counts.skipped || 0) : null],
  ]) {
    const option = document.getElementById(id);
    if (option) option.textContent = value == null ? label : `${label} (${value})`;
  }
}

function group() {
  return {...selectedScope};
}
function allGroups() { return !selectedScope.platform_id && !selectedScope.group_id; }
function recordsAll() { return !recordsScope.platform_id && !recordsScope.group_id; }
function recordsScopeParams() { return recordsAll() ? {all_groups: "true"} : {...recordsScope}; }
function recordScope(row) {
  return {platform_id: row.platform_id ?? recordsScope.platform_id, group_id: row.group_id ?? recordsScope.group_id};
}
function rowInRecordsScope(row) {
  return recordsAll() || ((row.platform_id ?? recordsScope.platform_id) === recordsScope.platform_id
    && (row.group_id ?? recordsScope.group_id) === recordsScope.group_id);
}
function recordKey(row) { const scope = recordScope(row); return JSON.stringify([scope.platform_id, scope.group_id, row.message_id]); }
function clearPreview() {
  revision += 1;
  pending = null;
  if (!saving) el("save-status").textContent = "";
  updateRuleSaveState();
}
function actionModeLabel(mode, globalMode = currentSettings?.default_action_mode) {
  if (mode === "inherit") return `全局(${globalMode === "auto" ? "自动" : globalMode === "confirm" ? "人工确认" : "不可用"})`;
  return mode === "auto" ? "自动" : mode === "confirm" ? "人工确认" : "执行方式未知";
}
const modeReasonText = {rule: "规则设置为人工确认", peer_tie: "同级规则命中, 统一人工确认",
  review: "人工复核后按规则处理"};
const inflightExecution = new Set();
function recordRuleKey(row, ruleId) {
  const scope = recordScope(row);
  return `r:${JSON.stringify([scope.platform_id, scope.group_id, row.message_id, ruleId])}`;
}
function ruleConfirmSummary(result) {
  const items = Array.isArray(result?.actions) ? result.actions : null;
  if (!items || typeof result.stopped !== "boolean" || !Number.isSafeInteger(result.remaining)) return null;
  const done = items.filter((item) => item?.status === "succeeded").length;
  const checking = items.filter((item) => item?.status === "unknown" || item?.status === "review").length;
  if (result.remaining > 0) return [`已执行 ${done} 项, 其余需复核, 请查看记录.`, "warning"];
  if (checking) return [`已执行 ${done} 项, 另有 ${checking} 项需复核, 请查看记录.`, "warning"];
  if (done > 0 && done === items.length) return [`本规则的 ${done} 项动作已执行.`, "success"];
  if (done > 0) return [`已执行 ${done} 项, 其余未执行, 请查看记录.`, "warning"];
  return ["本规则的动作均未执行, 请查看记录.", "error"];
}
function recordRuleControls(row, ruleId, count, messageId) {
  const scope = recordScope(row);
  const scopeKey = recordRuleKey(row, ruleId);
  const running = inflightExecution.has(scopeKey);
  const holder = recordElement("div", "record-rule-controls");
  const run = recordElement("button", "secondary record-detail-action", `确认本规则全部 (${count} 项)`);
  run.type = "button";
  run.disabled = running;
  if (running) run.title = "本规则的动作正在执行";
  run.setAttribute("aria-label", `确认规则 ${ruleId} 的全部 ${count} 项待确认动作`);
  run.addEventListener("click", async () => {
    run.disabled = true;
    inflightExecution.add(scopeKey);
    try {
      const result = await bridge.apiPost("execute-rule", {...scope, message_id: messageId, rule_id: ruleId});
      const summary = ruleConfirmSummary(result);
      if (!summary) throw new Error("invalid result");
      showFeedback(...summary);
      inflightExecution.delete(scopeKey);
      refreshVisibleRecords();
      window.SentinelOverview?.onEvent();
    } catch (error) {
      inflightExecution.delete(scopeKey);
      run.disabled = false;
      feedbackError(error, "规则确认失败");
    }
  });
  const giveUp = recordElement("button", "secondary record-detail-action", "放弃本规则剩余");
  giveUp.type = "button";
  giveUp.disabled = running;
  if (running) giveUp.title = "本规则的动作正在执行";
  giveUp.setAttribute("aria-label", `放弃规则 ${ruleId} 的剩余 ${count} 项待确认动作`);
  giveUp.addEventListener("click", () => {
    const warning = recordElement("p", "record-action-note record-rule-warning",
      "放弃后该规则的这些动作不会执行, 也不会调用平台, 且无法恢复. 原记录和操作审计仍会保留, 违规计数不受影响.");
    warning.setAttribute("role", "alert");
    const confirm = recordElement("button", "secondary record-detail-action record-rule-danger", "确认放弃");
    confirm.type = "button";
    const cancel = recordElement("button", "secondary record-detail-action", "取消");
    cancel.type = "button";
    holder.replaceChildren(warning, confirm, cancel);
    cancel.addEventListener("click", () => holder.replaceChildren(run, giveUp));
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      try {
        const result = await bridge.apiPost("review-close", {target: "rule_actions", ...scope, message_id: messageId, rule_id: ruleId});
        if (!Number.isSafeInteger(result?.closed) || !Number.isSafeInteger(result?.already_closed)) throw new Error("invalid result");
        showFeedback(result.closed ? "已放弃该规则的剩余动作, 未调用平台." : "该规则的动作已被处理.", result.closed ? "success" : "warning");
        refreshVisibleRecords();
        window.SentinelOverview?.onEvent();
      } catch (error) { confirm.disabled = false; feedbackError(error, "放弃失败"); }
    });
  });
  holder.appendChild(run);
  holder.appendChild(giveUp);
  return holder;
}
function showError(target, error) {
  target.textContent = `操作失败: ${error.message || "未知错误"}`;
}
/* Unsaved-change and validation state for the page editors. */
const invalidTitleFields = new WeakSet();
function setClass(node, name, enabled) {
  if (!node?.classList) return;
  if (typeof node.classList.toggle === "function") node.classList.toggle(name, enabled);
  else if (enabled) node.classList.add(name);
  else node.classList.remove(name);
}
function paintSaveState(state, {dirty, invalid, saved = "没有未保存的修改"}) {
  state?.setAttribute?.("data-tone", invalid ? "error" : dirty ? "warning" : "idle");
  if (state) state.textContent = invalid ? `有 ${invalid} 项填写有误` : dirty ? "有未保存的修改" : saved;
}
function readFormState(root) {
  if (!root || typeof root.querySelectorAll !== "function") return "";
  const values = [];
  for (const field of root.querySelectorAll("input, select, textarea")) {
    if (field.type === "hidden") continue;
    values.push([field.id || field.name || `${field.tagName}:${values.length}`,
      field.type === "checkbox" ? (field.checked ? "1" : "0") : (field.value ?? "")]);
  }
  return JSON.stringify(values);
}
function markFieldInvalid(field, invalid, message = "") {
  if (!field) return;
  setClass(field, "is-invalid", invalid);
  if (field.tagName === "SELECT") {
    const trigger = field.parentNode?.querySelector?.(".custom-select-trigger");
    if (trigger) setClass(trigger, "is-invalid", invalid);
  }
  if (typeof field.setAttribute !== "function") return;
  if (!invalid) {
    field.removeAttribute("aria-invalid");
    if (invalidTitleFields.has(field)) { field.removeAttribute("title"); invalidTitleFields.delete(field); }
    return;
  }
  field.setAttribute("aria-invalid", "true");
  if (message) { field.title = message; invalidTitleFields.add(field); }
}
function clearFieldInvalid(event) {
  const field = event.target;
  if (!field?.classList?.contains?.("is-invalid")) return;
  markFieldInvalid(field, false);
}
function fieldLabelText(field) {
  return field?.closest?.("label")?.firstChild?.textContent?.trim() || "";
}
for (const id of ["rule", "version", "priority", "text", "enabled", "rule-execution-mode"]) {
  const onChange = () => {
    clearPreview();
    if (id === "rule") {
      outputRevision += 1;
      auditCursor = 0;
      auditScope = "";
      el("audit-next").disabled = true;
      el("output").textContent = "";
    }
  };
  el(id).addEventListener("input", onChange);
  el(id).addEventListener("change", onChange);
}
async function restoreUiState() {
  try {
    const saved = await bridge.apiGet("ui-state");
    if (!stateRevision && saved && typeof saved.platform_id === "string" && typeof saved.group_id === "string") {
      selectedScope = {platform_id: saved.platform_id, group_id: saved.group_id};
    }
    if (!recordsScopeTouched && saved && typeof saved.records_platform_id === "string" && typeof saved.records_group_id === "string"
        && (!saved.records_platform_id === !saved.records_group_id)) {
      recordsScope = {platform_id: saved.records_platform_id, group_id: saved.records_group_id};
    }
    if (!tabInteracted) {
      const tab = TAB_NAMES.includes(saved?.active_tab) ? saved.active_tab : "status";
      selectTab(tab, {remember: false, updateData: false});
    }
  } catch {
    if (!tabInteracted) selectTab("status", {remember: false, updateData: false});
    el("selection-status").textContent = "无法读取上次选择.";
  }
}
await bridge.ready();
const uiStateRead = restoreUiState();
async function refreshStatus() {
 try {
  const status = await bridge.apiGet("status");
  runtimeStatus = status;
  const startErrors = {
    model_not_configured: "监控未启动: 请先选择默认判定模型.",
    invalid_configuration: "监控未启动: 插件配置不合法, 请检查设置.",
    lock_in_use: "监控未启动: 队列锁已被占用, 请检查是否有另一个实例运行.",
    start_failed: "监控未启动: 启动失败, 请查看 AstrBot 日志."
  };
  const running = status.monitoring === "dry_run";
  const backendLabel = ({llm: "普通 LLM", none: "未选择"})[status.backend] || status.backend || "未选择";
   el("status").setAttribute("data-tone", running ? "success" : "warning");
    el("status").textContent = running ? "服务已启动" : "服务未启动";
   el("status-main").setAttribute("data-tone", running ? "success" : "warning");
    el("status-label").textContent = running ? "已启动" : "未启动";
   el("status-backend").textContent = backendLabel;
    el("status-execution").textContent = status.action_execution_available ? "总开关已开启" : status.action_execution_enabled ? "不可用" : "未开启";
   el("status-detail").textContent = running
     ? "消息处理服务已启动, 不代表模型或平台可用. 真实动作仍受各群和规则设置约束."
     : status.start_error || status.monitoring === "invalid_configuration"
       ? startErrors[status.start_error || "invalid_configuration"] || "消息处理服务未启动, 请查看 AstrBot 日志."
       : "消息处理服务未启动, 请检查设置.";
  } catch (error) { runtimeStatus = null; showError(el("status-detail"), error); el("status").setAttribute("data-tone", "warning"); el("status").textContent = "状态不可用"; el("status-label").textContent = "状态不可用"; el("status-main").setAttribute("data-tone", "warning"); el("status-backend").textContent = "-"; el("status-execution").textContent = "-"; }
  renderGroupList();
  renderAllGroupStatus();
  if (currentSettings) updateGroupSettingsHints();
}
const statusRead = refreshStatus();
el("status-settings").addEventListener("click", () => selectTab("settings"));
el("overview-records").addEventListener("click", () => selectTab("records"));
async function showQuery(endpoint, params) {
  const requestRevision = ++outputRevision;
  el("audit-next").disabled = true;
  el("output").textContent = "";
  try {
    const data = await bridge.apiGet(endpoint, params);
    if (requestRevision === outputRevision) el("output").textContent = JSON.stringify(data, null, 2);
  } catch (error) { if (requestRevision === outputRevision) showError(el("output"), error); }
}
const notificationStatusText = {submitted: "已提交", failed: "发送失败", unknown: "结果不明"};
function notificationLine(row) {
  const time = String(row.created_at || "").slice(0, 16).replace("T", " ");
  const label = row.label || "通知";
  const status = notificationStatusText[row.status] || "结果不明";
  const summary = typeof row.summary === "string" ? row.summary.trim() : "";
  return summary ? `${time}  ${label}  ${status}\n${summary}` : `${time}  ${label}  ${status}`;
}
async function showNotifications() {
  const requestRevision = ++outputRevision;
  el("audit-next").disabled = true;
  el("output").textContent = "正在读取通知记录…";
  try {
    const data = await bridge.apiGet("notifications", {limit: 50});
    if (requestRevision !== outputRevision) return;
    const rows = Array.isArray(data) ? data : [];
    el("output").textContent = rows.length ? rows.map(notificationLine).join("\n\n") : "还没有通知记录.";
  } catch (error) { if (requestRevision === outputRevision) showError(el("output"), error); }
}
el("platforms").addEventListener("click", () => showQuery("platforms"));
el("load").addEventListener("click", () => showQuery("rules", group()));
el("history").addEventListener("click", async () => {
  const requestRevision = ++outputRevision;
  el("audit-next").disabled = true;
  el("output").textContent = "";
  try {
    const scope = {...group(), rule_id: el("rule").value.trim()};
    if (!scope.platform_id || !scope.group_id || !scope.rule_id) throw new Error("请填写平台, 群和规则标识");
    const history = await bridge.apiGet("rules/history", scope);
    if (requestRevision === outputRevision) el("output").textContent = JSON.stringify({scope, history}, null, 2);
  } catch (error) { if (requestRevision === outputRevision) showError(el("output"), error); }
});
async function loadAudit(reset) {
  const requestRevision = ++outputRevision;
  const current = group();
  const scope = JSON.stringify(current);
  if (reset || scope !== auditScope) auditCursor = 0;
  auditScope = scope;
  el("audit-next").disabled = true;
  el("output").textContent = "";
  try {
    const rows = await bridge.apiGet("audit", {...current, limit: 50, after_id: auditCursor});
    if (requestRevision !== outputRevision) return;
    el("output").textContent = JSON.stringify(rows, null, 2);
    if (rows.length) auditCursor = rows[rows.length - 1].id;
    el("audit-next").disabled = rows.length < 50;
  } catch (error) { if (requestRevision === outputRevision) showError(el("output"), error); }
}
el("audit").addEventListener("click", () => loadAudit(true));
el("audit-next").addEventListener("click", () => loadAudit(false));
function localTimeFor(value) {
  const timestamp = String(value ?? "");
  const date = new Date(typeof value === "number" ? value : timestamp);
  const pad = (part) => String(part).padStart(2, "0");
  return Number.isNaN(date.getTime()) ? timestamp || "-" :
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}
function compactTime(value) {
  const full = localTimeFor(value);
  return /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(full) ? full.slice(5, 16) : full;
}
const durationUnits = [[86400, "天"], [3600, "小时"], [60, "分钟"], [1, "秒"]];
function defaultDurationUnit(seconds) {
  return Number.isSafeInteger(seconds) && seconds > 0
    ? durationUnits.find(([unit]) => seconds % unit === 0)[0] : 1;
}
function formatConfiguredDuration(seconds, unit) {
  if (!Number.isSafeInteger(seconds) || seconds <= 0) return "-";
  const selected = durationUnits.find(([size]) => size === unit && seconds % size === 0);
  return selected ? `${seconds / selected[0]}${selected[1]}` : formatDuration(seconds);
}
function formatDuration(seconds) {
  if (!Number.isSafeInteger(seconds) || seconds <= 0) return "-";
  let rest = seconds;
  const parts = [];
  for (const [unit, label] of durationUnits) {
    const count = Math.floor(rest / unit);
    if (count) parts.push(`${count}${label}`);
    rest %= unit;
  }
  return parts.join(" ");
}
const recordStatuses = {proposed: ["拟执行", "warning"], no_action: ["未违反规则", "muted"],
  skipped: ["跳过", "muted"], review: ["需复核", "warning"], failed: ["失败", "error"],
  timed_out: ["超时", "error"], rejected: ["已拒绝", "warning"], started: ["处理中", "muted"]};
function recordStatus(row) {
  if (row.status !== "proposed") return recordStatuses[row.status] || [String(row.status ?? "-"), "muted"];
  if (allProtectedTargetFailures(row)) return ["全部失败", "error"];
  if (row.execution_summary) {
    const labels = {succeeded: ["全部成功", "success"], partial_failed: ["部分失败", "warning"],
      failed: ["全部失败", "error"], blocked: ["全部无法执行", "warning"], unknown: ["结果不明", "warning"],
      pending_confirm: ["待确认", "warning"], executing: ["执行中", "warning"], inactive: ["拟执行", "warning"],
      dismissed: ["已放弃", "muted"], partial_dismissed: ["部分已放弃", "warning"]};
    return labels[row.execution_summary] || ["状态未知", "warning"];
  }
  const execution = row.execution;
  if (!execution || execution.status === "inactive") return ["拟执行", "warning"];
  if (execution.action === "recall") {
    if (execution.status === "succeeded") return ["已撤回", "success"];
    if (execution.status === "blocked" && execution.reason_code === "recall_expired") return ["已超时不可撤回", "warning"];
    if (execution.status === "blocked" && execution.reason_code === "protected_target") return ["无法撤回", "warning"];
    if (execution.status === "failed") return ["撤回失败", "error"];
  }
  if (execution.status === "failed" && String(execution.platform_code) === "40103004") return ["无法执行", "warning"];
  const labels = {pending_auto: ["待执行", "warning"], pending_confirm: ["待确认", "warning"],
    pending_retry: ["执行中", "warning"], executing: ["执行中", "warning"], succeeded: ["已禁言", "success"],
    blocked: ["无法执行", "warning"], permission_denied: ["无法执行", "warning"], denied: ["无法执行", "warning"],
    unsupported: ["无法执行", "warning"], failed: ["执行失败", "error"], unknown: ["结果不明", "warning"],
    review: ["需复核", "warning"], dismissed: ["已放弃", "muted"]};
  return labels[execution.status] || ["状态未知", "warning"];
}
function recordRules(decision, status) {
  if (status === "no_action") return {text: "-", title: ""};
  const proposal = decision.proposal || {};
  const entries = proposal.rule_id ? [{rule_id: proposal.rule_id, version: proposal.rule_version}]
    : Array.isArray(decision.rules) ? decision.rules.filter((rule) => rule && typeof rule.rule_id === "string" && rule.rule_id) : [];
  if (!entries.length) return {text: "-", title: ""};
  const format = (rule, shorten) => {
    const chars = Array.from(String(rule.rule_id));
    const id = shorten && chars.length > 24 ? `${chars.slice(0, 21).join("")}...` : chars.join("");
    return id;
  };
  const shown = entries.length > 2 ? `${format(entries[0], true)} 等 ${entries.length} 条` : entries.map((rule) => format(rule, true)).join(", ");
  return {text: shown, title: entries.map((rule) => format(rule, false)).join(", ")};
}
function recordDecision(row) {
  let detail;
  try { detail = JSON.parse(row.detail); } catch { detail = {}; }
  if (!detail || typeof detail !== "object" || Array.isArray(detail)) detail = {};
  const decision = detail.decision && typeof detail.decision === "object" ? detail.decision : detail;
  return {detail, decision, proposal: decision.proposal || {}};
}
const actionNames = {mute: "禁言", reply: "发言", recall: "撤回"};
const actionStatusNames = {inactive: "未执行", pending_auto: "待执行", pending_confirm: "待确认",
  pending_retry: "等待重试", executing: "执行中", succeeded: "已执行", blocked: "无法执行",
  permission_denied: "权限不足", denied: "权限不足", unsupported: "不支持", failed: "执行失败",
  unknown: "结果不明", review: "需复核", dismissed: "已放弃"};
function recordExecutions(row) {
  const items = Array.isArray(row.executions) && row.executions.length ? row.executions : row.execution ? [row.execution] : [];
  return items.filter((item) => item && typeof item === "object" && !Array.isArray(item));
}
function isProtectedTargetFailure(execution) {
  return ["blocked", "failed"].includes(execution?.status) &&
    (execution.reason_code === "protected_target" || (!execution.reason_code && String(execution.platform_code) === "40103004"));
}
function allProtectedTargetFailures(row) {
  if (row.execution_summary && !["blocked", "failed", "partial_failed"].includes(row.execution_summary)) return false;
  const executions = recordExecutions(row);
  return executions.length > 0 && executions.every(isProtectedTargetFailure);
}
function recordActions(row, decision, proposal) {
  const executions = recordExecutions(row);
  if (executions.length) {
    const actions = executions.map((execution) => ({kind: execution.action || (executions.length === 1 ? proposal.action : ""),
      duration: execution.duration_seconds ?? proposal.duration_seconds, mode: execution.mode, execution})).filter((action) => typeof action.kind === "string" && action.kind);
    if (actions.length) return actions;
  }
  if (proposal.action) return [{kind: proposal.action, duration: proposal.duration_seconds, mode: proposal.mode}];
  const rules = Array.isArray(decision.rules) ? decision.rules : [];
  const rule = rules.find((item) => item && item.rule_id === proposal.rule_id &&
    Number.isSafeInteger(proposal.rule_version) && item.version === proposal.rule_version);
  return Array.isArray(rule?.actions) ? rule.actions.filter((item) => item && typeof item.type === "string")
    .map((item) => ({kind: item.type, duration: proposal.duration_seconds, mode: item.mode})) : [];
}
function describeRecordAction(action) {
  const name = Object.hasOwn(actionNames, action.kind) ? actionNames[action.kind] : String(action.kind);
  const duration = action.kind === "mute" ? formatDuration(action.duration) : "-";
  return duration === "-" ? name : `${name} ${duration}`;
}
const failureStates = new Set(["blocked", "permission_denied", "denied", "unsupported", "failed", "unknown", "review"]);
function executionFailureReason(execution) {
  const reasons = {protected_target: "目标是管理员或机器人", permission_denied: "机器人权限不足或核验失败",
    recall_expired: "消息已超过可撤回时间", invalid_message: "消息标识无效", quote_expired: "引用消息已过期",
    group_not_monitored: "本群监控未开启", rule_disabled: "规则已停用", rule_version_changed: "规则配置已变化",
    rule_scope_mismatch: "规则与当前群不匹配", action_not_allowed: "规则不再允许此动作", invalid_duration: "禁言时长无效或超过上限",
    invalid_reply_options: "发言的引用或自动 @ 设置无效, 未发送",
     duration_not_in_rule: "禁言时长不在规则设置中", intent_expired: "动作已过期", invalid_expiry: "动作到期时间无效",
     cumulative_mute_held: "已计入违规, 未执行 QQ 禁言", cumulative_not_counted: "该消息不在本次累计范围内",
     invalid_cumulative_count: "计数已撤销或与执行记录不符", already_muted: "成员已被禁言, 未更改现有禁言",
     mute_status_unavailable: "无法确认 QQ 禁言状态, 未执行禁言", earlier_mute_unresolved: "前一次禁言结果尚未确认",
     mute_status_changed: "禁言状态已变化, 未再次设置",
     mute_limit_reached: "剩余禁言已达到 QQ 的 30 天上限, 未延长"};
  let reason = Object.hasOwn(reasons, execution.reason_code) ? reasons[execution.reason_code] : "";
  if (!reason && String(execution.platform_code) === "40103004") reason = "目标是管理员或机器人";
  if (!reason && execution.status === "unsupported") reason = "当前版本不支持该动作";
  if (!reason && ["permission_denied", "denied"].includes(execution.status)) reason = "机器人权限不足或核验失败";
  if (!reason && execution.status === "unknown") reason = "执行结果不明, 请人工核查";
  if (!reason && execution.status === "review") reason = "执行前检查未通过, 需要人工复核";
  if (!reason && execution.status === "inactive") reason = "动作未执行";
  if (!reason) reason = "未提供具体原因";
  return reason;
}
const failureReasonText = {decision_error: "模型判定失败", decision_timeout: "模型判定超时", context_length_exceeded: "内容超过模型处理限制",
  evaluation_audit_unavailable: "无法保存判定记录", rule_snapshot_too_large: "规则信息超出记录大小限制",
  invalid_message_snapshot: "消息信息不完整", invalid_decider_result: "模型判定结果无效",
  invalid_decider_status: "模型判定状态无效", audit_detail_invalid_or_too_large: "判定记录无效或超出大小限制",
  invalid_assessment: "模型返回的规则判定无效", invalid_assessment_fields: "模型返回的规则判定不完整",
  invalid_parameters: "模型返回的数据未通过校验", invalid_severity: "模型返回的严重级别无效",
  invalid_duration: "禁言时长无效或超过上限", unknown_rule: "模型选择的规则不存在",
  uncertain_assessment: "模型无法确定是否违规, 需要人工复核",
  incomplete_or_duplicate_assessment: "模型返回的规则判定不完整或重复, 需要人工复核",
  invalid_rule_identity: "模型返回的规则标识无效, 需要人工复核",
  decision_model_removed: "原判定模型已移除, 需要人工复核",
  rule_snapshot_changed: "判定期间规则已变化", rule_snapshot_changed_at_commit: "判定期间规则已变化"};
function recordFailureReason(row, detail, decision, actions) {
  const label = recordStatus(row)[0];
  if (!["全部失败", "部分失败", "全部无法执行", "无法执行", "无法撤回", "已超时不可撤回",
    "执行失败", "撤回失败", "失败", "已拒绝", "超时", "结果不明", "需复核"].includes(label)) return "";
  const failures = actions.filter((action) => action.execution &&
    (failureStates.has(action.execution.status) || (label === "部分失败" && action.execution.status === "inactive")));
  if (failures.length) return failures.map((action) => `${describeRecordAction(action)}: ${executionFailureReason(action.execution)}`).join("\n");
  if (row.execution && failureStates.has(row.execution.status)) return executionFailureReason(row.execution);
  const value = detail.review_reason || decision.review_reason || detail.reason_code || decision.reason_code ||
    decision.validation || (typeof row.detail === "string" && !row.detail.startsWith("{") ? row.detail : "");
  return Object.hasOwn(failureReasonText, value) ? failureReasonText[value] : value && !/^[a-z0-9_]+$/.test(String(value))
    ? String(value) : "暂无具体原因, 请查看原始记录.";
}
async function copyText(text) {
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* Fall back to a hidden textarea. */ }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const copied = document.execCommand("copy");
    area.remove();
    return copied;
  } catch {
    return false;
  }
}
function recordCopyButton(text, label) {
  const button = recordElement("button", "record-raw-copy");
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.title = label;
  if (typeof document.createElementNS === "function") {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    for (const [name, value] of Object.entries({
      class: "record-raw-copy-icon", viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
      "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round",
      "aria-hidden": "true", focusable: "false",
    })) svg.setAttribute(name, value);
    const front = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    for (const [name, value] of Object.entries({width: "14", height: "14", x: "8", y: "8", rx: "2"})) {
      front.setAttribute(name, value);
    }
    const back = document.createElementNS("http://www.w3.org/2000/svg", "path");
    back.setAttribute("d", "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2");
    svg.appendChild(front);
    svg.appendChild(back);
    button.appendChild(svg);
  } else {
    button.textContent = "复制";
  }
  button.addEventListener("click", async (event) => {
    event.preventDefault();
    event.stopPropagation();
    const value = typeof text === "function" ? String(text() ?? "") : text;
    if (!value.trim()) { showFeedback("没有可复制的内容.", "error"); return; }
    const copied = await copyText(value);
    showFeedback(copied ? "已复制" : "复制失败, 请手动选择文本.", copied ? "success" : "error");
  });
  return button;
}
el("output-copy").appendChild(recordCopyButton(() => el("output").textContent, "复制排查输出"));
function violationOwner(count, scope) {
  const ids = Array.isArray(count.rule_ids) && count.rule_ids.length ? count.rule_ids : [count.rule_id].filter(Boolean);
  if (ids.length > 1) {
    const shared = countGroupsFor(currentSettings, scope).find((item) => ids.some((id) => item.rule_ids.includes(id)));
    if (shared) return shared.name || `共享组 (${shared.rule_ids.join(", ")})`;
  }
  return String(count.rule_id || ids[0] || "-");
}
function closureTime(value) {
  return localTimeFor(typeof value === "number" && value > 1e14 ? value / 1000 : value);
}
const closureKindText = {checked: "已标记核查", dismissed: "已放弃执行", applied: "已按规则处理"};
function recordElement(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = String(text);
  return node;
}
function addRecordDetail(container, title, value, fallback = false) {
  const section = recordElement("section", "record-detail-section");
  section.appendChild(recordElement("h3", "", title));
  section.appendChild(recordElement("p", fallback ? "record-detail-value record-reason-fallback" : "record-detail-value", value));
  container.appendChild(section);
}
function rejectedCallText(call) {
  if (!call || typeof call !== "object") return "无法读取模型建议.";
  const parts = [];
  if (typeof call.rule_id === "string" && call.rule_id) parts.push(`规则「${call.rule_id}」`);
  if (typeof call.action === "string" && call.action) parts.push(`动作: ${actionNames[call.action] || call.action}`);
  const duration = call.duration_seconds;
  if (duration && typeof duration === "object") {
    const types = {int: "整数", float: "小数", str: "字符串", bool: "布尔值", NoneType: "空值", list: "列表", dict: "对象"};
    const type = types[duration.type] || duration.type || "未知类型";
    if (Object.hasOwn(duration, "value")) {
      const value = String(duration.value);
      const seconds = duration.type === "int" || duration.type === "float" || (duration.type === "str" && /^\d+$/.test(value));
      parts.push(`时长: ${value}${seconds ? " 秒" : ""} (${type})`);
    }
    else if (Number.isSafeInteger(duration.digits)) parts.push(`时长: 超出范围的 ${duration.digits} 位整数`);
    else parts.push(`时长类型: ${type}`);
  } else if (typeof duration === "string" || typeof duration === "number") {
    parts.push(`时长: ${String(duration)}`);
  }
  if (Number.isSafeInteger(call.max_duration_seconds)) parts.push(`上限: ${call.max_duration_seconds} 秒`);
  if (typeof call.severity === "string" && call.severity) parts.push(`严重级别: ${call.severity}`);
  if (typeof call.reason === "string" && call.reason.trim()) parts.push(`模型理由: ${call.reason.trim()}`);
  return parts.length ? parts.join("; ") : "模型建议未通过校验, 未记录可读字段.";
}
function errorDetailText(error) {
  if (!error || typeof error !== "object") return "";
  const parts = [];
  if (typeof error.type === "string" && error.type) parts.push(`错误: ${error.type}`);
  for (const [key, label] of [["status_code", "状态码"], ["http_status", "HTTP"], ["status", "状态"], ["code", "错误码"], ["error_code", "错误码"], ["retry_after", "重试等待"], ["cause", "底层错误"]]) {
    if (Object.hasOwn(error, key) && error[key] !== "" && error[key] != null) parts.push(`${label}: ${String(error[key])}`);
  }
  return parts.join("; ");
}
function decisionBucket(row) {
  if (row.status === "no_action" || row.status === "skipped") return row.status;
  const labels = {"全部成功": "succeeded", "部分失败": "partial_failed", "全部失败": "failed", "全部无法执行": "blocked", "拟执行": "proposed", "已禁言": "succeeded", "已撤回": "recalled", "无法执行": "blocked", "无法撤回": "recall_blocked", "已超时不可撤回": "recall_expired", "执行失败": "failed", "撤回失败": "recall_failed",
    "结果不明": "unknown", "待确认": "pending_confirm", "已放弃": "dismissed", "部分已放弃": "partial_dismissed"};
  return row.status === "proposed" ? labels[recordStatus(row)[0]] || "other" : "other";
}
function executionBucket(row) {
  if (allProtectedTargetFailures(row)) return "failed";
  if (row.execution_summary) return row.execution_summary === "inactive" ? "none" : row.execution_summary;
  const execution = row.execution;
  if (!execution || execution.status === "inactive") return "none";
  if (execution.action === "recall") {
    if (execution.status === "succeeded") return "recalled";
    if (execution.status === "failed") return "recall_failed";
    if (execution.status === "blocked") return execution.reason_code === "recall_expired" ? "recall_expired" : "recall_blocked";
  }
  if (execution.status === "failed" && String(execution.platform_code) === "40103004") return "blocked";
  if (["blocked", "permission_denied", "denied", "unsupported"].includes(execution.status)) return "blocked";
  return execution.status;
}
const skipReasonText = {
  image_judging_disabled: "本群未开启图片判定, 图片消息未处理.",
  image_too_many: "图片数量超过上限, 未处理.",
  image_url_rejected: "图片地址不合法, 未处理.",
  image_fetch_failed: "图片下载失败或超时, 未处理.",
  image_too_large: "图片超过大小限制, 未处理.",
  image_unsupported_format: "图片格式无法识别, 未处理.",
  image_caption_failed: "图片描述失败, 未处理.",
  image_caption_empty: "图片描述为空, 未处理.",
  image_model_unconfigured: "未配置图片模型, 未处理.",
  invalid_image_reference: "图片地址不合法或本地图片已失效, 未处理.",
  invalid_text: "消息文本无效, 未处理.",
  invalid_message_chain: "消息结构无法识别, 未处理.",
  invalid_message_identity: "消息标识不完整, 未处理.",
  invalid_text_component_types: "消息组件类型无法识别, 未处理.",
  not_verified_qq_group: "群标识未通过校验, 未处理.",
  session_identity_unverified: "会话标识未通过校验, 未处理.",
  sender_identity_unverified: "无法确认发送者身份, 未处理.",
  bot_message: "机器人发送的消息, 未处理.",
  bot_identity_unverified: "无法确认发送者不是机器人, 未处理.",
  command_classification_unknown: "无法确认是否为管理命令, 未处理.",
  management_command_or_unknown: "管理命令或类型未知, 未处理.",
  unsupported_platform: "不支持的平台, 未处理.",
  queue_full: "等待队列已满, 未处理.",
  empty_text: "消息没有文本内容, 未处理.",
  message_too_long: "消息超过长度上限, 未处理.",
  rate_limited: "触发频率限制, 未处理.",
  no_enabled_rule: "本群没有启用的规则, 未处理.",
  framework_session_denied: "框架会话未启用, 未处理.",
  group_not_allowed: "群不在监控名单中, 未处理.",
  group_blocked: "群在监控黑名单中, 未处理.",
  invalid_list_mode: "群名单模式无效, 未处理.",
  settings_changed_reload_required: "监控设置已变化, 需要重新加载, 未处理.",
  self_message: "机器人自己发送的消息, 未处理.",
};
const contextReviewText = {
  chat_context_unavailable: "这条消息的上下文快照已失效或不可用, 需要人工复核.",
  context_evidence_insufficient: "上下文证据不足, 需要人工复核.",
};
function reasonRecordingDisabled(decision) {
  return decision.decision_reason_enabled === false || decision.no_action_reason_enabled === false;
}
function recordReason(row, detail, decision, proposal) {
  const supplied = proposal.reason || decision.reason;
  if (typeof supplied === "string" && supplied.trim()) return {text: supplied, fallback: false};
  const disabled = reasonRecordingDisabled(decision);
  if (row.status === "no_action") return {text: disabled
    ? "未违反规则, 已关闭判定理由记录." : "未违反规则, 模型未提供具体理由.", fallback: true};
  if (row.status === "proposed" && disabled) return {text: "模型判定命中规则, 已关闭判定理由记录.", fallback: true};
  const value = String(detail.review_reason || decision.review_reason || detail.reason_code || decision.reason_code ||
    decision.validation || (typeof row.detail === "string" && !row.detail.startsWith("{") ? row.detail : ""));
  if (row.status === "review" && disabled && value === "uncertain_assessment") {
    return {text: "模型无法确定是否违规, 需要人工复核. 已关闭判定理由记录.", fallback: true};
  }
  const nonText = row.status === "skipped" && value === "non_text_or_unknown";
  const removedModel = row.status === "review" && value === "decision_model_removed";
  const contextReview = row.status === "review" && Object.hasOwn(contextReviewText, value) ? contextReviewText[value] : "";
  const skipped = row.status === "skipped" && Object.hasOwn(skipReasonText, value) ? skipReasonText[value] : "";
  const failureText = Object.hasOwn(failureReasonText, value) ? failureReasonText[value] : value;
  return {text: nonText ? "消息包含非文本内容或类型无法识别." : removedModel ? "原判定模型已移除, 需要人工复核." : contextReview || skipped || failureText,
    fallback: nonText || removedModel || Boolean(contextReview || skipped || Object.hasOwn(failureReasonText, value))};
}
function matchesRecord(row) {
  if (currentFilter !== "all" && decisionBucket(row) !== currentFilter) return false;
  if (currentExecutionFilter !== "all" && executionBucket(row) !== currentExecutionFilter) return false;
  if (!recordSearch) return true;
  const {detail, decision, proposal} = recordDecision(row);
  const ruleIds = Array.isArray(decision.rules) ? decision.rules.map((item) => item?.rule_id || "") : [];
  const reason = recordReason(row, detail, decision, proposal).text;
  const scope = recordScope(row);
  const item = knownGroups.find((candidate) => groupKey(candidate) === groupKey(scope));
  return [row.message_id, proposal.rule_id, ...ruleIds, reason, scope.platform_id, scope.group_id, item && groupName(item)].some((value) => String(value ?? "").toLocaleLowerCase().includes(recordSearch));
}
function compareRecords(left, right) {
  const latency = (row) => {
    const value = recordDecision(row).decision.model_latency_ms;
    return typeof value === "number" && Number.isFinite(value) ? value : null;
  };
  const time = (row) => { const value = Date.parse(row.created_at); return Number.isFinite(value) ? value : null; };
  const a = recordSort.startsWith("latency_") ? latency(left) : time(left);
  const b = recordSort.startsWith("latency_") ? latency(right) : time(right);
  if (a === null && b !== null) return 1;
  if (b === null && a !== null) return -1;
  return (a !== null && b !== null ? (a - b) * (recordSort.endsWith("_asc") ? 1 : -1) : 0) || right.id - left.id;
}
function renderRecords(rows, append = false, update = false) {
  const body = el("records-body");
  if (!append && !update) { body.textContent = ""; recordNodes.clear(); }
  for (const row of rows) {
    const key = recordKey(row);
    const old = recordNodes.get(key);
    if (!matchesRecord(row)) {
      if (update && old) { old[0].remove(); old[1].remove(); recordNodes.delete(key); }
      continue;
    }
    const {detail, decision, proposal} = recordDecision(row);
    const rules = recordRules(decision, row.status);
    const execution = row.execution;
    const noticeLabels = {pending: "等待发送提示", sending: "正在发送提示", pending_retry: "等待重试提示",
      succeeded: "已发送提示", failed: "提示发送失败", unknown: "提示发送结果不明", inactive: "提示未发送", review: "提示需人工核查"};
    const downgradeLabels = {passive_expired: "被动回复已过期, 已保留引用", reference_rejected: "引用被拒, 已改为不引用发送", markdown_rejected: "已降级为纯文本"};
    const executions = recordExecutions(row);
    const actions = recordActions(row, decision, proposal);
    const failureReason = recordFailureReason(row, detail, decision, actions);
    const {text: fullReason, fallback: fallbackReason} = recordReason(row, detail, decision, proposal);
    const reason = fullReason ? fullReason.slice(0, 100) : "-";
    const latency = typeof decision.model_latency_ms === "number" ? `${decision.model_latency_ms} ms` : "-";
    const tr = document.createElement("tr");
    tr.className = "record";
    tr.tabIndex = 0;
    tr.setAttribute("aria-expanded", "false");
    const timestamp = String(row.created_at ?? "");
    const localTime = localTimeFor(timestamp);
    const messageId = String(row.message_id ?? "-");
    const rowScope = recordScope(row);
    const rowGroup = knownGroups.find((candidate) => groupKey(candidate) === groupKey(rowScope));
    const groupLabel = groupName(rowGroup || rowScope);
    tr.setAttribute("aria-label", recordsAll() ? `查看 ${groupLabel} 的消息 ${messageId} 的详情` : `查看消息 ${messageId} 的详情`);
    for (const [index, value] of [compactTime(timestamp), row.status, reason, rules.text, latency].entries()) {
      const cell = document.createElement("td");
      cell.setAttribute("data-label", ["时间", "结果", "理由摘要", "规则 ID", "模型延迟"][index]);
      if (index === 1) {
        const badge = document.createElement("span");
        const [label, tone] = recordStatus(row);
        badge.className = failureReason ? "badge has-reason" : "badge";
        if (row.status === "proposed" && tone === "success") badge.className += " record-executed";
        if (label === "拟执行") badge.className += " record-planned";
        if (["待确认", "待执行", "执行中", "处理中"].includes(label)) badge.className += " record-pending";
        badge.setAttribute("data-tone", tone);
        if (failureReason) { badge.title = failureReason; badge.setAttribute("aria-label", `${label}: ${failureReason}`); }
        badge.textContent = label;
        cell.appendChild(badge);
      } else {
        cell.textContent = String(value ?? "-");
        if (index === 2 && fallbackReason) cell.className = "record-reason-fallback";
      }
      if (index === 4) cell.className = "number";
      if (index === 0) cell.title = localTime;
      if (index === 0 && recordsAll()) {
        const label = recordElement("span", "record-group", groupLabel);
        cell.appendChild(label);
      }
      if (index === 3) cell.title = rules.title;
      tr.appendChild(cell);
    }
    const detailRow = document.createElement("tr");
    detailRow.hidden = !expandedMessages.has(key);
    const cell = document.createElement("td");
    cell.className = "record-detail-cell";
    cell.colSpan = 5;
    const content = recordElement("div", "record-details");
    const info = recordElement("div", "record-detail-info");
    addRecordDetail(info, "消息标识", messageId);
    const originalSection = recordElement("section", "record-detail-section");
    originalSection.appendChild(recordElement("h3", "", "消息原文"));
    const original = recordElement("p", "record-detail-value", "展开后读取.");
    originalSection.appendChild(original);
    const originalImages = recordElement("div", "record-images");
    originalImages.hidden = true;
    originalSection.appendChild(originalImages);
    info.appendChild(originalSection);
    const explainedByActions = actions.some((action) => action.execution &&
      (failureStates.has(action.execution.status) || (recordStatus(row)[0] === "部分失败" && action.execution.status === "inactive")));
    if (failureReason && !explainedByActions) addRecordDetail(info, "结果说明", failureReason);
    if (decision.rejected_call && typeof decision.rejected_call === "object") {
      addRecordDetail(info, "模型建议", rejectedCallText(decision.rejected_call));
    }
    const attempts = decision.generation_attempts;
    if (Number.isInteger(attempts) && attempts > 1) {
      const reasons = Array.isArray(decision.generation_reasons)
        ? decision.generation_reasons.map((code) => failureReasonText[code] || String(code)).join("; ") : "";
      const skipped = decision.retry_skipped === "time_budget" ? ", 判定时间不足未继续" : "";
      addRecordDetail(info, "重新生成", `模型输出未通过校验, 共生成 ${attempts} 次${reasons ? " (" + reasons + ")" : ""}${skipped}.`);
    }
    const errorDetail = errorDetailText(decision.error);
    if (errorDetail) addRecordDetail(info, "错误详情", errorDetail);
    const truncated = decision.detail_truncated || detail.detail_truncated;
    if (truncated) {
      addRecordDetail(info, "记录完整性", typeof truncated === "string"
        ? "部分诊断字段因大小限制未保存: " + truncated
        : "部分诊断字段因大小限制未保存.");
    }
    addRecordDetail(info, "判定理由", fullReason || "暂无理由.", fallbackReason);
    addRecordDetail(info, "相关规则", rules.title || "暂无规则信息.");
    const context = decision.chat_context;
    if (context?.status === "used" && Number.isInteger(context.count) && Number.isInteger(context.chars)) {
      addRecordDetail(info, "群聊上下文", `使用 ${context.count} 条先前文字摘录, 共 ${context.chars} 字符${context.limited ? ", 受条数或长度限制" : ""}.`);
    } else if (context?.status === "empty") {
      addRecordDetail(info, "群聊上下文", "没有可用的前文.");
    } else if (context?.status === "unavailable") {
      addRecordDetail(info, "群聊上下文", "快照不可用, 未发送上下文判定请求.");
    }
    content.appendChild(info);
    const process = recordElement("div", "record-detail-process");
    const actionSection = recordElement("section", "record-detail-section");
    actionSection.appendChild(recordElement("h3", "", "处理动作"));
    const actionList = recordElement("ol", "record-action-list");
    const pendingByRule = new Map();
    for (const action of actions) {
      if (action.mode !== "confirm" || action.execution?.status !== "pending_confirm") continue;
      const id = action.execution?.rule_id;
      if (typeof id === "string" && id) pendingByRule.set(id, (pendingByRule.get(id) || 0) + 1);
    }
    const grouped = new Set();
    for (const [index, action] of actions.entries()) {
      const groupRule = action.execution?.rule_id;
      if (typeof groupRule === "string" && groupRule && pendingByRule.has(groupRule) && !grouped.has(groupRule)) {
        grouped.add(groupRule);
        const group = recordElement("li", "record-action-group");
        const head = recordElement("div", "record-rule-head");
        head.appendChild(recordElement("strong", "record-rule-id", `规则: ${groupRule}`));
        head.appendChild(recordElement("span", "record-detail-muted", `${pendingByRule.get(groupRule)} 项待确认`));
        group.appendChild(head);
        group.appendChild(recordRuleControls(row, groupRule, pendingByRule.get(groupRule), messageId));
        actionList.appendChild(group);
      }
      const item = recordElement("li", "record-action");
      const heading = recordElement("div", "record-action-heading");
      heading.appendChild(recordElement("strong", "", `${index + 1}. ${describeRecordAction(action)}`));
      const state = action.execution?.status;
      const protectedFailure = isProtectedTargetFailure(action.execution);
      const planned = row.status === "proposed" && (!action.execution || (state === "inactive" && recordStatus(row)[0] === "拟执行"));
      const statusText = planned ? "拟执行" : protectedFailure ? "执行失败" : action.execution && Object.hasOwn(actionStatusNames, state) ? actionStatusNames[state]
        : action.execution ? "执行状态未知" : "无执行记录";
      const status = recordElement("span", state === "succeeded" ? "badge record-executed" : planned ? "badge record-planned" : "badge", statusText);
      status.setAttribute("data-tone", state === "succeeded" ? "success" : state === "failed" || protectedFailure ? "error"
        : planned || failureStates.has(state) || state === "pending_confirm" ? "warning" : "muted");
      heading.appendChild(status);
      if (action.mode === "confirm" || action.mode === "auto") heading.appendChild(recordElement("span", "record-detail-muted", action.mode === "confirm" ? "人工确认" : "自动"));
      item.appendChild(heading);
      const modeReason = action.execution?.mode_reason;
      if (action.mode === "confirm" && Object.hasOwn(modeReasonText, modeReason)) {
        item.appendChild(recordElement("p", "record-action-note record-action-mode-reason", `确认原因: ${modeReasonText[modeReason]}`));
      }
      const closure = action.execution?.closure;
      if (state === "dismissed" || closure?.kind === "dismissed") {
        item.appendChild(recordElement("p", "record-action-note", `已放弃执行, 未调用平台${closure?.closed_by ? ` / 操作人: ${closure.closed_by}` : ""}${closure?.closed_at ? ` / ${closureTime(closure.closed_at)}` : ""}`));
      } else if (closure?.kind === "checked") {
        item.appendChild(recordElement("p", "record-action-note", `已标记核查${closure.closed_by ? ` / 操作人: ${closure.closed_by}` : ""}${closure.closed_at ? ` / ${closureTime(closure.closed_at)}` : ""}`));
      }
      if (failureStates.has(state)) item.appendChild(recordElement("p", "record-action-note", `原因: ${executionFailureReason(action.execution)}`));
      if (action.kind === "mute" && state === "succeeded" && action.execution.expires_at) {
        const applied = action.execution.history?.findLast((attempt) => attempt.status === "succeeded");
        item.appendChild(recordElement("p", "record-action-note", `到期时间: ${localTimeFor(applied?.expires_at || action.execution.expires_at)}`));
      }
      const notice = action.execution?.notice;
      if (notice) {
        const parts = [noticeLabels[notice.status] || "提示状态未知"];
        if (notice.sent_quoted != null) parts.push(notice.sent_quoted ? "已引用触发消息" : "未引用触发消息");
        if (notice.downgrade_reason) parts.push(downgradeLabels[notice.downgrade_reason] || "已降级");
        item.appendChild(recordElement("p", "record-action-note", `失败提示: ${parts.join(" / ")}`));
      }
      if (action.mode === "confirm" && state === "pending_confirm") {
         const cumulative = action.execution.reason_code === "cumulative_mute_on_confirmation";
         const running = inflightExecution.has(`a:${action.execution.id}`) || inflightExecution.has(recordRuleKey(row, action.rule_id));
         const progress = recordElement("ol", "action-progress");
         for (const [label, stage] of [["判定完成", "done"], [running ? "执行中" : "待确认", "current"], [cumulative ? "确认时计入并计算禁言时长" : "执行结果尚未产生", "future"]]) {
          const step = recordElement("li", "", label);
          step.setAttribute("data-state", stage);
          progress.appendChild(step);
        }
        item.appendChild(progress);
        if (running) {
          item.appendChild(recordElement("p", "record-action-note", "动作正在执行, 请稍候."));
        } else {
          const button = recordElement("button", "secondary", cumulative ? "确认并尝试禁言" : `执行${Object.hasOwn(actionNames, action.kind) ? actionNames[action.kind] : action.kind}`);
          button.type = "button";
          button.addEventListener("click", async () => {
            button.disabled = true;
            inflightExecution.add(`a:${action.execution.id}`);
            try {
              const result = await bridge.apiPost("execute-action", {intent_id: action.execution.id});
              const feedback = {succeeded: ["动作已执行.", "success"], failed: ["动作执行失败, 请查看记录.", "error"],
                blocked: ["动作无法执行, 请查看记录.", "error"], permission_denied: ["权限不足, 动作未执行.", "error"],
                unknown: ["执行结果不明, 请核查后再操作.", "warning"], review: ["动作需复核, 请查看记录.", "warning"],
                not_claimed: ["动作未执行, 请查看记录.", "warning"]};
              const [message, tone] = feedback[result?.status] || ["执行状态未知, 请查看记录.", "warning"];
              showFeedback(message, tone);
              inflightExecution.delete(`a:${action.execution.id}`);
              refreshVisibleRecords();
              window.SentinelOverview?.onEvent();
            } catch (error) {
              inflightExecution.delete(`a:${action.execution.id}`);
              button.disabled = false;
              feedbackError(error);
            }
          });
          item.appendChild(button);
        }
      }
      actionList.appendChild(item);
    }
    actionSection.appendChild(actions.length ? actionList : recordElement("p", "record-detail-muted", "暂无动作信息."));
    process.appendChild(actionSection);
    const countUnits = (Array.isArray(row.violation_counts) ? row.violation_counts : row.violation_count ? [row.violation_count] : [])
      .filter((count) => count && typeof count === "object" && Number.isSafeInteger(count.ordinal));
    if (countUnits.length) {
      const section = recordElement("section", "record-detail-section");
      const heading = recordElement("div", "record-detail-heading");
      heading.appendChild(recordElement("h3", "", "违规累计"));
      section.appendChild(heading);
      const many = countUnits.length > 1;
      for (const count of countUnits) {
        const owner = violationOwner(count, rowScope);
        const unit = recordElement("div", many ? "record-count-unit" : "record-count-unit is-single");
        const head = many ? recordElement("div", "record-detail-heading record-count-unit-head") : heading;
        if (many) head.appendChild(recordElement("strong", "record-count-owner", `计数归属: ${owner}`));
        const note = recordElement("p", "");
        const audit = recordElement("p", "record-detail-muted");
        const revoke = recordElement("button", "secondary record-detail-action", "撤销");
        const showCount = (current) => {
          const revoked = current.revoked_at_us != null;
          note.textContent = `${revoked ? "已撤销 / " : ""}${many ? "" : `归属: ${owner} / `}计入时第 ${current.ordinal} 次 / 计算时长 ${formatDuration(current.duration_seconds)}`;
          revoke.hidden = revoked;
          audit.hidden = !revoked;
          if (revoked) audit.textContent = `撤销: ${localTimeFor(current.revoked_at_us / 1000)} / ${current.revoked_by}`;
        };
        revoke.type = "button";
        revoke.setAttribute("aria-label", many ? `撤销 ${owner} 的违规计数` : "撤销本次违规计数");
        revoke.addEventListener("click", async () => {
          revoke.disabled = true;
          try {
            const body = {...recordScope(row), message_id: messageId};
            if (count.id !== undefined && count.id !== null) body.count_id = count.id;
            const result = await bridge.apiPost("revoke-violation-count", body);
            showCount(result);
            showFeedback("已撤销本次计数, 不会解除禁言.", "success");
          } catch (error) { revoke.disabled = false; feedbackError(error, "撤销计数失败"); }
        });
        head.appendChild(revoke);
        showCount(count);
        if (many) unit.appendChild(head);
        for (const child of [note, audit]) unit.appendChild(child);
        section.appendChild(unit);
      }
      process.appendChild(section);
    }
    const events = Array.isArray(row.events) ? row.events : [];
    const timeline = recordElement("section", "record-detail-section");
    timeline.appendChild(recordElement("h3", "", "判定过程"));
    const eventList = recordElement("ol", "record-timeline");
    for (const event of events) {
      const item = recordElement("li", "", `${localTimeFor(event.created_at)}  ${recordStatuses[event.status]?.[0] || event.status}`);
      if (Number.isSafeInteger(event.id)) {
        const details = recordElement("details", "record-raw record-event-raw");
        details.appendChild(recordElement("summary", "", "查看此步详情"));
        const pre = recordElement("pre", "", "展开后读取.");
        details.appendChild(pre);
        let loading = false, loaded = false;
        details.addEventListener("toggle", async () => {
          if (!details.open || loading || loaded) return;
          loading = true;
          pre.textContent = "正在读取...";
          try {
            const result = await bridge.apiGet("event-detail", {...rowScope, message_id: messageId, event_id: event.id});
            if (result && typeof result === "object" && result.available !== false) {
              pre.textContent = JSON.stringify(result, null, 2);
              loaded = true;
            } else {
              pre.textContent = "该步骤记录已清理或不可用.";
            }
          } catch {
            pre.textContent = "读取此步详情失败.";
          } finally {
            loading = false;
          }
        });
        item.appendChild(details);
      }
      eventList.appendChild(item);
      const closure = event.closure;
      if (closure && typeof closure === "object") {
        const kindText = Object.hasOwn(closureKindText, closure.kind) ? closureKindText[closure.kind] : "已完成处理";
        const ruleText = closure.rule_id ? ` / 规则: ${closure.rule_id}` : "";
        eventList.appendChild(recordElement("li", "record-timeline-review",
          `${localTimeFor(closure.closed_at)}  人工复核: ${kindText}${ruleText}${closure.closed_by ? ` / 操作人: ${closure.closed_by}` : ""}`));
      }
    }
    timeline.appendChild(events.length ? eventList : recordElement("p", "record-detail-muted", "暂无过程记录."));
    process.appendChild(timeline);
    content.appendChild(process);
    let latestDetail = row.detail;
    try { latestDetail = JSON.parse(row.detail); } catch { /* Keep non-JSON details as text. */ }
    const latest = {id: row.id, message_id: row.message_id, status: row.status, created_at: row.created_at,
      attempt_id: row.attempt_id ?? null, detail: latestDetail, execution: row.execution ?? null,
      executions: Array.isArray(row.executions) ? row.executions : executions, events};
    const raw = recordElement("details", "record-raw");
    const rawText = JSON.stringify(latest, null, 2);
    const rawSummary = recordElement("summary", "", "查看原始记录");
    rawSummary.appendChild(recordCopyButton(rawText, "复制原始记录"));
    raw.appendChild(rawSummary);
    raw.appendChild(recordElement("pre", "", rawText));
    content.appendChild(raw);
    cell.appendChild(content);
    detailRow.appendChild(cell);
    tr.setAttribute("aria-expanded", String(!detailRow.hidden));
    let contentLoading = false;
    let contentLoaded = false;
    const contentScope = recordScope(row);
    const selectedAtRender = JSON.stringify(recordsScope);
    const loadOriginal = async () => {
      if (contentLoading || contentLoaded || !expandedMessages.has(key)) return;
      contentLoading = true;
      updateVisiblePanel(content, () => { original.textContent = "正在读取消息原文..."; original.classList.add("is-loading"); });
      fadeInContent(original);
      const loadingFade = loadingFadeDelay(content);
      try {
        const result = await bridge.apiGet("message-content", {...contentScope, message_id: messageId});
        await loadingFade;
        if (!expandedMessages.has(key) || selectedAtRender !== JSON.stringify(recordsScope) || detailRow.isConnected === false) return;
        updateVisiblePanel(content, () => {
          original.classList.remove("is-loading");
          original.textContent = typeof result?.content === "string" ? result.content : "原文不可用或已过期.";
          originalImages.textContent = "";
          const images = Array.isArray(result?.images) ? result.images : [];
          for (const [index, source] of images.entries()) {
            if (typeof source !== "string" || !source.startsWith("data:image/")) continue;
            const image = document.createElement("img");
            image.src = source;
            image.alt = `消息图片 ${index + 1}`;
            image.loading = "lazy";
            const button = document.createElement("button");
            button.type = "button";
            button.className = "record-image-button";
            button.setAttribute("aria-label", `查看${image.alt}`);
            button.appendChild(image);
            button.addEventListener("click", () => openImageViewer(source, image.alt, button));
            originalImages.appendChild(button);
          }
          originalImages.hidden = originalImages.childElementCount === 0;
        });
        fadeInContent(original);
        contentLoaded = true;
      } catch {
        await loadingFade;
        if (expandedMessages.has(key) && detailRow.isConnected !== false) {
          updateVisiblePanel(content, () => { original.classList.remove("is-loading"); original.textContent = "无法读取消息原文."; });
          fadeInContent(original);
        }
      } finally { contentLoading = false; }
    };
    const toggle = () => {
      const expanded = !expandedMessages.has(key);
      if (expanded) {
        expandedMessages.add(key);
        detailRow.hidden = false;
        setPanelVisibility(content, true, {force: true});
        void loadOriginal();
      } else {
        expandedMessages.delete(key);
        contentLoaded = false;
        setPanelVisibility(content, false, {onHidden: () => {
          detailRow.hidden = true;
          original.classList.remove("is-loading");
          original.textContent = "展开后读取.";
        }});
      }
      tr.setAttribute("aria-expanded", String(expanded));
    };
    tr.addEventListener("click", toggle);
    if (!detailRow.hidden) void loadOriginal();
    tr.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(); }
    });
    if (update) {
      if (old) { old[0].remove(); old[1].remove(); }
      const index = loadedRecords.findIndex((item) => recordKey(item) === key);
      const following = loadedRecords.slice(index + 1).map((item) => recordNodes.get(recordKey(item))).find(Boolean);
      const anchor = following ? following[0] : null;
      body.insertBefore(tr, anchor);
      body.insertBefore(detailRow, anchor);
    } else { body.appendChild(tr); body.appendChild(detailRow); }
    recordNodes.set(key, [tr, detailRow]);
  }
  const count = loadedRecords.filter(matchesRecord).length;
  el("records-match-count").textContent = `匹配 ${count} 条`;
  el("records-empty").hidden = count > 0;
  el("records-empty").textContent = loadedRecords.length || recordSearch || currentFilter !== "all" || currentExecutionFilter !== "all" ? "没有匹配的记录" : recordsAll() ? "还没有判定记录." : "该群还没有判定记录.";
  const latest = loadedRecords.filter(matchesRecord).slice().sort((left, right) => {
    const a = Date.parse(left.created_at), b = Date.parse(right.created_at);
    return (Number.isFinite(a) && Number.isFinite(b) ? b - a : 0) || right.id - left.id;
  }).slice(0, 10);
  const latencies = latest.map((row) => recordDecision(row).decision.model_latency_ms)
    .filter((value) => typeof value === "number" && Number.isFinite(value) && value >= 0);
  el("stat-latency").textContent = latencies.length ? `${Math.round(latencies.reduce((sum, value) => sum + value, 0) / latencies.length)} ms` : "—";
}
async function loadRecords(reset) {
  const requestRevision = ++recordsRevision;
  const current = recordsScopeParams();
  if (reset) { recordsCursor = null; loadedRecords = []; }
  el("records-next").disabled = true;
  el("records-status").textContent = "正在读取记录...";
  fadeInContent(el("records-status"));
  const loadingFade = loadingFadeDelay(el("records-status"));
  try {
    const rows = await bridge.apiGet("messages", {...current, limit: 50, ...(recordsCursor === null ? {} : {before_id: recordsCursor})});
    await loadingFade;
    if (requestRevision !== recordsRevision) return;
    for (const row of rows) {
      const index = loadedRecords.findIndex((item) => recordKey(item) === recordKey(row));
      if (index === -1) loadedRecords.push(row);
      else if (loadedRecords[index].id < row.id) loadedRecords[index] = row;
    }
    loadedRecords.sort(compareRecords);
    renderRecords(loadedRecords);
    if (reset) fadeInContent(el("records-body"));
    if (rows.length) recordsCursor = rows[rows.length - 1].id;
    el("records-next").disabled = rows.length < 50;
    el("records-status").textContent = rows.length ? `已加载 ${loadedRecords.length} 条消息.` : "没有更多消息.";
  } catch (error) { await loadingFade; if (requestRevision === recordsRevision) { showError(el("records-status"), error); fadeInContent(el("records-status")); } }
}
el("records-next").addEventListener("click", () => loadRecords(false));
async function loadRecordsSummary() {
  const current = recordsScopeParams();
  const requestRevision = ++recordsSummaryRevision;
  try {
    const summary = await bridge.apiGet("summary", current);
    if (requestRevision !== recordsSummaryRevision) return;
    el("stat-messages").textContent = String(summary.recent_24h.messages);
    el("stat-proposed").textContent = String(summary.recent_24h.proposed);
    el("stat-no-action").textContent = String(summary.recent_24h.no_action);
    updateFilterCounts(summary);
    el("summary-status").textContent = summary.truncated ? `统计仅覆盖最近 ${summary.limit} 条消息.` : "";
  } catch (error) {
    if (requestRevision === recordsSummaryRevision) {
      for (const id of ["stat-messages", "stat-proposed", "stat-no-action"]) el(id).textContent = "—";
      showError(el("summary-status"), error);
    }
  }
}
async function loadSummary() {
  const requestRevision = ++summaryRevision;
  try {
    const summary = await bridge.apiGet("summary", {all_groups: "true"});
    if (requestRevision !== summaryRevision) return;
     el("overview-messages").textContent = String(summary.recent_24h.messages);
     el("overview-proposed").textContent = String(summary.recent_24h.proposed);
     el("overview-no-action").textContent = String(summary.recent_24h.no_action);
     el("overview-failed").textContent = Number.isSafeInteger(summary.recent_24h.failed) ? String(summary.recent_24h.failed) : "—";
     el("overview-review").textContent = Number.isSafeInteger(summary.recent_24h.review) ? String(summary.recent_24h.review) : "—";
     el("overview-summary-status").textContent = summary.truncated ? `统计仅覆盖最近 ${summary.limit} 条消息.` : "";
  } catch (error) {
    if (requestRevision === summaryRevision) {
      for (const id of ["overview-messages", "overview-proposed", "overview-no-action", "overview-failed", "overview-review"]) el(id).textContent = "—";
      el("overview-summary-status").textContent = "近期统计不可用.";
    }
  }
}
function scheduleRefresh() {
  if (refreshTimer !== null) clearTimeout(refreshTimer);
  refreshTimer = null;
  if (liveMode !== "polling" || document.hidden) return;
  refreshTimer = setTimeout(async () => {
    refreshTimer = null;
    try {
      if (activeTab === "status") await Promise.all([window.SentinelOverview?.refresh(), loadSummary(), loadAllGroupSummaries()]);
      else await Promise.all([window.SentinelOverview?.refresh(), activeTab === "records" ? refreshVisibleRecords() : null]);
    } finally { scheduleRefresh(); }
  }, 5000);
  if (typeof refreshTimer?.unref === "function") refreshTimer.unref();
}
async function refreshVisibleRecords() {
  if (autoRefreshing || document.hidden || activeTab !== "records") return;
  const current = recordsScopeParams();
  autoRefreshing = true;
  streamChanges.clear();
  const requestRevision = ++recordsRevision;
  const target = Math.max(loadedRecords.length, 50);
  const refreshed = [];
  let cursor = null;
  const previousCursor = recordsCursor;
  const previousRecords = loadedRecords.slice();
  let lastPage = [];
  try {
    do {
      lastPage = await bridge.apiGet("messages", {...current, limit: 50, ...(cursor === null ? {} : {before_id: cursor})});
      if (requestRevision !== recordsRevision) return;
      for (const row of lastPage) {
        const existing = refreshed.findIndex((item) => recordKey(item) === recordKey(row));
        if (existing < 0) refreshed.push(row); else refreshed[existing] = row;
      }
      if (lastPage.length) cursor = lastPage[lastPage.length - 1].id;
    } while (lastPage.length === 50 && (previousCursor === null ? refreshed.length < target : cursor > previousCursor));
    if (requestRevision !== recordsRevision) return;
    for (const row of previousRecords) {
      const index = refreshed.findIndex((item) => recordKey(item) === recordKey(row));
      if (index < 0) refreshed.push(row);
      else if (refreshed[index].id < row.id) refreshed[index] = row;
    }
    for (const row of streamChanges.values()) {
      const index = refreshed.findIndex((item) => recordKey(item) === recordKey(row));
      if (index < 0) refreshed.push(row);
      else if (refreshed[index].id <= row.id) refreshed[index] = row;
    }
    streamChanges.clear();
    loadedRecords = refreshed.sort(compareRecords);
    recordsCursor = cursor;
    renderRecords(loadedRecords);
    el("records-next").disabled = lastPage.length < 50;
    el("records-status").textContent = `已加载 ${loadedRecords.length} 条消息.`;
    await loadRecordsSummary();
  } catch (error) { if (requestRevision === recordsRevision) showError(el("records-status"), error); }
  finally {
    autoRefreshing = false;
    if (resyncPending) { resyncPending = false; refreshVisibleRecords(); }
  }
}
function stopLive() {
  streamGeneration++;
  for (const timer of [refreshTimer, streamWatchdog, reconnectTimer, retryTimer, summaryTimer]) if (timer !== null) clearTimeout(timer);
  refreshTimer = streamWatchdog = reconnectTimer = retryTimer = summaryTimer = null;
  liveStarted = false;
  const id = streamId;
  streamId = null;
  if (id !== null && bridge.unsubscribeSSE) bridge.unsubscribeSSE(id).catch(() => {});
}
function ensureLive() {
  if (liveStarted || reconnectTimer !== null || retryTimer !== null || liveMode === "polling") return;
  startLive();
}
function resyncVisible() {
  window.SentinelOverview?.refresh();
  if (activeTab === "records") refreshVisibleRecords();
}
function liveState(mode) {
  liveMode = mode;
  el("live-status").textContent = mode === "connected" ? "实时 · 已连接" : mode === "polling" ? "已断开, 使用轮询" : "实时 · 重连中";
  el("live-status").setAttribute("data-tone", mode === "connected" ? "success" : "warning");
  window.SentinelOverview?.setLiveState(mode);
}
function failLive(generation) {
  if (generation !== streamGeneration) return;
  stopLive();
  streamFailures++;
  if (streamFailures >= 2) {
    liveState("polling");
    scheduleRefresh();
    retryTimer = setTimeout(() => { streamFailures = 1; startLive(true); }, 60000);
  } else {
    liveState("connecting");
    reconnectTimer = setTimeout(() => startLive(), 0);
  }
}
function checkLive(generation) {
  if (generation !== streamGeneration) return;
  if (Date.now() - streamLastSeen > 45000) { failLive(generation); return; }
  streamWatchdog = setTimeout(() => checkLive(generation), 10000);
  if (typeof streamWatchdog?.unref === "function") streamWatchdog.unref();
}
function startLive(retry = false) {
  stopLive();
  if (document.hidden) return;
  liveStarted = true;
  liveState(retry ? "polling" : "connecting");
  if (retry) scheduleRefresh();
  const generation = streamGeneration;
  const connectedAt = Date.now();
  streamLastSeen = connectedAt;
  streamWatchdog = setTimeout(() => checkLive(generation), 10000);
  if (typeof streamWatchdog?.unref === "function") streamWatchdog.unref();
  if (typeof bridge.subscribeSSE !== "function") { failLive(generation); return; }
  bridge.subscribeSSE("events", {
    onOpen() { if (generation === streamGeneration && !retry) { liveState("connected"); resyncVisible(); } },
    onError() { failLive(generation); },
    // AstrBot forwards a normal stream end through onClose; older bridges skip
    // it, where the heartbeat watchdog below still notices the silence.
    onClose() { failLive(generation); },
    onMessage(event) {
      if (generation !== streamGeneration) return;
      streamLastSeen = Date.now();
      if (retry && liveMode === "polling") { liveState("connected"); scheduleRefresh(); resyncVisible(); }
      if (Date.now() - connectedAt >= 45000) streamFailures = 0;
      if (event.eventType === "ping") return;
      if (event.eventType === "resync") {
        window.SentinelOverview?.refresh();
        if (activeTab === "status") { loadSummary(); loadAllGroupSummaries(); return; }
        if (activeTab !== "records") return;
        if (autoRefreshing) resyncPending = true; else refreshVisibleRecords();
        return;
      }
      const row = event.parsed;
      if (!row || typeof row.message_id !== "string" || !Number.isSafeInteger(row.id)) return;
      window.SentinelOverview?.onEvent();
      if (activeTab === "status") {
        if (summaryTimer === null) summaryTimer = setTimeout(() => { summaryTimer = null; loadSummary(); loadAllGroupSummaries(); }, 1000);
        return;
      }
      if (activeTab !== "records" || !rowInRecordsScope(row)) return;
      const key = recordKey(row);
      const index = loadedRecords.findIndex((item) => recordKey(item) === key);
      if (index >= 0 && (loadedRecords[index].id > row.id || (loadedRecords[index].id === row.id &&
          JSON.stringify(loadedRecords[index].execution ?? null) === JSON.stringify(row.execution ?? null) &&
          JSON.stringify(loadedRecords[index].executions ?? null) === JSON.stringify(row.executions ?? null) &&
          loadedRecords[index].execution_summary === row.execution_summary))) return;
      if (index >= 0) loadedRecords.splice(index, 1);
      loadedRecords.push(row);
      loadedRecords.sort(compareRecords);
      if (autoRefreshing) streamChanges.set(key, row);
      renderRecords([row], false, true);
      el("records-status").textContent = `已加载 ${loadedRecords.length} 条消息.`;
      if (summaryTimer === null) summaryTimer = setTimeout(() => { summaryTimer = null; loadRecordsSummary(); }, 1000);
    },
  }, {all_groups: "true"}).then((id) => {
    if (generation !== streamGeneration) { bridge.unsubscribeSSE(id).catch(() => {}); return; }
    streamId = id;
  }).catch(() => failLive(generation));
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { stopLive(); recordsRevision++; recordsSummaryRevision++; summaryRevision++; }
  else { streamFailures = 0; startLive(); refreshVisibleRecords(); }
});
window.addEventListener("pagehide", stopLive);
el("overflow").addEventListener("click", () => showQuery("audit", {platform_id: "__rule_sentinel_system__", group_id: "__ingress_overflow__", limit: 50}));
el("notifications").addEventListener("click", () => showNotifications());
let actionRows = [];
let actionSequence = 0;
let actionDrag = null;
const actionAnimations = new WeakMap();
function prefersReducedMotion() {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
function actionPositions() {
  return new Map(actionRows.filter((item) => typeof item.row.getBoundingClientRect === "function")
    .map((item) => [item.row, item.row.getBoundingClientRect().top + (window.scrollY || 0)]));
}
function animateActionOrder(before, synchronized = false) {
  if (prefersReducedMotion()) return [];
  const animations = [];
  for (const item of actionRows) {
    const top = before.get(item.row);
    if (top === undefined || typeof item.row.animate !== "function") continue;
    actionAnimations.get(item.row)?.cancel();
    const distance = top - item.row.getBoundingClientRect().top - (window.scrollY || 0);
    if (Math.abs(distance) < 1) continue;
    const animation = item.row.animate(
      [{transform: `translateY(${distance}px)`}, {transform: "translateY(0)"}],
      synchronized ? {duration: 320, easing: "linear", fill: "both"} : {duration: 220, easing: "cubic-bezier(.2, .8, .2, 1)"});
    if (synchronized) { animation.pause(); animation.currentTime = 0; }
    actionAnimations.set(item.row, animation);
    animations.push(animation);
  }
  return animations;
}
function stopActionFollow(finish = false) {
  const follow = actionFollow;
  if (!follow) return;
  actionFollow = null;
  window.cancelAnimationFrame?.(follow.frame);
  if (finish) window.scrollTo?.({top: follow.destination, behavior: "instant"});
  for (const animation of follow.animations) animation.cancel();
}
function updateActionColor(row, type, template, duration, mappingRows) {
  const levels = type.value === "mute" && duration.value === "strict"
    ? mappingRows.map(({levelInput}) => levelInput.value.normalize("NFC").trim()).filter(Boolean).sort() : [];
  const text = type.value === "reply" ? template.value.normalize("NFC") : "";
  const key = JSON.stringify([type.value, levels, text]);
  let hash = 2166136261;
  for (let index = 0; index < key.length; index++) hash = Math.imul(hash ^ key.charCodeAt(index), 16777619);
  const ranges = {reply: [205, 80], mute: [4, 74], recall: [108, 74]};
  const [base, span] = Object.hasOwn(ranges, type.value) ? ranges[type.value] : [0, 360];
  row.style.setProperty("--action-hue", String(base + (hash >>> 0) % span));
}
function updateActionOrder() {
  actionRows.forEach((item, index) => {
    const number = index + 1;
    item.number.textContent = String(number);
    item.row.setAttribute("aria-label", `第 ${number} 个处理动作`);
    item.handle.setAttribute("aria-label", `动作 ${number} 排序, 可拖动或按方向键`);
    item.handle.disabled = actionRows.length < 2;
    item.up.setAttribute("aria-label", `上移动作 ${number}`);
    item.up.setAttribute("aria-disabled", String(index === 0));
    item.down.setAttribute("aria-label", `下移动作 ${number}`);
    item.down.setAttribute("aria-disabled", String(index === actionRows.length - 1));
  });
}
function actionScrollPadding() {
  const style = window.getComputedStyle?.(document.documentElement);
  return {top: parseFloat(style?.scrollPaddingTop) || 0, bottom: parseFloat(style?.scrollPaddingBottom) || 0};
}
function reserveActionFollowSpace(target, padding) {
  const scroll = document.scrollingElement;
  if (!scroll || !target?.getBoundingClientRect || !window.getComputedStyle) return;
  const panel = el("panel-rules");
  const bounds = target.getBoundingClientRect();
  const style = window.getComputedStyle(target);
  const marginTop = parseFloat(style.scrollMarginTop) || 0;
  const marginBottom = parseFloat(style.scrollMarginBottom) || 0;
  const center = (bounds.top + bounds.bottom + marginBottom - marginTop) / 2;
  const viewportCenter = (window.innerHeight + padding.top - padding.bottom) / 2;
  const desired = (window.scrollY || 0) + center - viewportCenter;
  const needed = Math.ceil(desired - (scroll.scrollHeight - window.innerHeight));
  if (needed > 0) panel.style.paddingBottom = `${(parseFloat(panel.style.paddingBottom) || 0) + needed}px`;
}
function actionFollowTarget(control, card, padding) {
  const available = window.innerHeight - padding.top - padding.bottom;
  return card && card.getBoundingClientRect?.().height <= available ? card : control;
}
function actionFollowDestination(target, padding) {
  const bounds = target.getBoundingClientRect();
  const style = window.getComputedStyle(target);
  const marginTop = parseFloat(style.scrollMarginTop) || 0;
  const marginBottom = parseFloat(style.scrollMarginBottom) || 0;
  const center = (bounds.top + bounds.bottom + marginBottom - marginTop) / 2;
  const viewportCenter = (window.innerHeight + padding.top - padding.bottom) / 2;
  return Math.max(0, Math.min((window.scrollY || 0) + center - viewportCenter,
    document.scrollingElement.scrollHeight - window.innerHeight));
}
function followActionControl(control, card = null) {
  control?.focus?.({preventScroll: true});
  const padding = actionScrollPadding();
  const target = actionFollowTarget(control, card, padding);
  if (card) reserveActionFollowSpace(target, padding);
  target?.scrollIntoView?.({behavior: prefersReducedMotion() ? "auto" : "smooth", block: card ? "center" : "nearest", inline: "nearest"});
}
function followActionSmoothly(item, control, before, startScroll) {
  if (prefersReducedMotion() || !document.scrollingElement || !window.getComputedStyle ||
      !window.scrollTo || !window.requestAnimationFrame) return false;
  control?.focus?.({preventScroll: true});
  window.scrollTo({top: startScroll, behavior: "instant"});
  const padding = actionScrollPadding();
  const target = actionFollowTarget(control, item.row, padding);
  reserveActionFollowSpace(target, padding);
  const destination = actionFollowDestination(target, padding);
  const follow = {frame: null, destination, animations: animateActionOrder(before, true)};
  actionFollow = follow;
  let started = null;
  function advance(time) {
    if (actionFollow !== follow) return;
    if (started === null) started = time;
    const progress = Math.min(1, (time - started) / 320);
    const eased = progress * progress * (3 - 2 * progress);
    for (const animation of follow.animations) animation.currentTime = eased * 320;
    window.scrollTo({top: startScroll + (destination - startScroll) * eased, behavior: "instant"});
    if (progress < 1) follow.frame = window.requestAnimationFrame(advance);
    else stopActionFollow();
  }
  follow.frame = window.requestAnimationFrame(advance);
  return true;
}
function moveAction(item, target, control, centerCard = false) {
  const from = actionRows.indexOf(item);
  if (from < 0 || target < 0 || target >= actionRows.length || from === target) return false;
  const before = actionPositions();
  const startScroll = window.scrollY || 0;
  stopActionFollow();
  for (const entry of actionRows) actionAnimations.get(entry.row)?.cancel();
  actionRows.splice(from, 1);
  actionRows.splice(target, 0, item);
  el("action-list").insertBefore(item.row, actionRows[target + 1]?.row || null);
  updateActionOrder();
  clearPreview();
  el("action-order-status").textContent = `动作 ${from + 1} 已移动到第 ${target + 1} 位.`;
  if (!centerCard || !followActionSmoothly(item, control, before, startScroll)) {
    followActionControl(control, centerCard ? item.row : null);
    animateActionOrder(before);
  }
  return true;
}
function cancelActionDrag() {
  const drag = actionDrag;
  if (!drag) return null;
  actionDrag = null;
  if (drag.frame !== null) window.cancelAnimationFrame?.(drag.frame);
  drag.marker?.remove();
  drag.ghost?.remove();
  drag.item.row.classList?.remove("is-dragging");
  drag.handle.classList?.remove("is-dragging");
  try {
    if (drag.handle.hasPointerCapture?.(drag.pointerId)) drag.handle.releasePointerCapture(drag.pointerId);
  } catch { /* The pointer may already have been released. */ }
  return drag;
}
function placeActionMarker(drag) {
  const others = actionRows.filter((item) => item !== drag.item);
  const index = others.findIndex((item) => {
    const bounds = item.row.getBoundingClientRect();
    return drag.y < bounds.top + bounds.height / 2;
  });
  drag.target = index < 0 ? others.length : index;
  if (drag.target === actionRows.indexOf(drag.item)) {
    if (drag.marker.parentNode) {
      const before = actionPositions();
      drag.marker.remove();
      animateActionOrder(before);
    }
    return;
  }
  const next = others[drag.target]?.row || null;
  if (drag.marker.parentNode === el("action-list") && drag.marker.nextElementSibling === next) return;
  const before = actionPositions();
  el("action-list").insertBefore(drag.marker, next);
  animateActionOrder(before);
}
function scrollActionDrag(drag) {
  if (actionDrag !== drag || !drag.started) return;
  const edge = Math.min(80, window.innerHeight / 4);
  const distance = drag.y < edge ? -Math.ceil(18 * (edge - drag.y) / edge)
    : drag.y > window.innerHeight - edge ? Math.ceil(18 * (drag.y - window.innerHeight + edge) / edge) : 0;
  if (distance) { window.scrollBy(0, Math.max(-18, Math.min(18, distance))); placeActionMarker(drag); }
  drag.frame = window.requestAnimationFrame(scrollActionDrag.bind(null, drag));
}
function startActionDrag(event, item) {
  if (actionDrag || actionRows.length < 2 || event.isPrimary === false || (event.pointerType !== "touch" && event.button !== 0)) return;
  stopActionFollow();
  actionDrag = {item, handle: item.handle, pointerId: event.pointerId, startX: event.clientX, startY: event.clientY,
    x: event.clientX, y: event.clientY, target: actionRows.indexOf(item), started: false, marker: null, ghost: null, frame: null};
  try { item.handle.setPointerCapture(event.pointerId); } catch { /* Window listeners handle the drag. */ }
  item.handle.focus?.({preventScroll: true});
  event.preventDefault();
}
function updateActionDrag(event) {
  const drag = actionDrag;
  if (!drag || drag.pointerId !== event.pointerId) return;
  drag.x = event.clientX;
  drag.y = event.clientY;
  if (!drag.started) {
    if (Math.hypot(drag.x - drag.startX, drag.y - drag.startY) < 6) return;
    drag.started = true;
    drag.item.row.classList.add("is-dragging");
    drag.handle.classList.add("is-dragging");
    drag.marker = document.createElement("div");
    drag.marker.className = "action-drop-placeholder";
    drag.marker.style.setProperty("--action-hue", drag.item.row.style.getPropertyValue("--action-hue"));
    drag.marker.textContent = "放在此处";
    drag.marker.setAttribute("aria-hidden", "true");
    drag.ghost = document.createElement("div");
    drag.ghost.className = "action-drag-preview";
    drag.ghost.textContent = `动作 ${actionRows.indexOf(drag.item) + 1}: ${Object.hasOwn(actionNames, drag.item.type.value) ? actionNames[drag.item.type.value] : "处理动作"}`;
    drag.ghost.setAttribute("aria-hidden", "true");
    document.body.appendChild(drag.ghost);
    if (typeof window.requestAnimationFrame === "function") drag.frame = window.requestAnimationFrame(scrollActionDrag.bind(null, drag));
  }
  drag.ghost.style.left = `${Math.max(8, Math.min(drag.x + 12, window.innerWidth - 248))}px`;
  drag.ghost.style.top = `${Math.max(8, Math.min(drag.y + 12, window.innerHeight - 56))}px`;
  placeActionMarker(drag);
  event.preventDefault();
}
function finishActionDrag(event) {
  if (!actionDrag || actionDrag.pointerId !== event.pointerId) return;
  const drag = cancelActionDrag();
  if (drag.started && !moveAction(drag.item, drag.target, drag.handle)) followActionControl(drag.handle);
}
window.addEventListener("pointermove", updateActionDrag, {passive: false});
window.addEventListener("pointerup", finishActionDrag);
window.addEventListener("pointercancel", (event) => { if (actionDrag?.pointerId === event.pointerId) cancelActionDrag(); });
window.addEventListener("wheel", () => stopActionFollow(), {passive: true});
window.addEventListener("touchstart", () => stopActionFollow(), {passive: true});
window.addEventListener("blur", () => cancelActionDrag());
window.addEventListener("pagehide", () => { stopActionFollow(true); cancelActionDrag(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) { stopActionFollow(true); cancelActionDrag(); } });
window.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && actionDrag) {
    const drag = cancelActionDrag();
    el("action-order-status").textContent = "已取消排序.";
    drag.handle.focus?.({preventScroll: true});
    event.preventDefault();
  }
});
const replyOptions = [
  {key: "quote", label: "引用触发消息", on: "引用", off: "不引用"},
  {key: "mention_sender", label: "@ 发言人", on: "自动 @", off: "不自动 @"},
];
function replyOptionLabel(option, value) {
  if (typeof value === "boolean") return value ? option.on : option.off;
  const globalValue = currentSettings?.[`reply_${option.key}`];
  return `全局(${typeof globalValue === "boolean" ? replyOptionLabel(option, globalValue) : "不可用"})`;
}
function addAction(initial = {}) {
  const row = document.createElement("div");
  row.className = "form-panel";
  row.setAttribute("role", "listitem");
  const type = document.createElement("select");
  const actionId = ++actionSequence;
  type.id = `action-type-${actionId}`;
  type.className = "action-type";
  for (const [value, label] of [["", "请选择动作"], ["reply", "发言"], ["mute", "禁言"], ["recall", "撤回"]]) addOption(type, value, label);
  type.value = initial.type || "";
  const templateLabel = document.createElement("label");
  templateLabel.textContent = "发言模板";
  const template = document.createElement("textarea");
  template.value = initial.template || "";
  template.maxLength = 2000;
  const templateHelp = document.createElement("span");
  templateHelp.className = "field-help";
  templateHelp.id = `action-template-help-${actionId}`;
  templateHelp.textContent = "填写机器人要发到群里的正文. {rule_id} 表示规则标识, {sender_id} 表示发言人的标识. 自动 @ 无需写入模板.";
  template.setAttribute("aria-describedby", templateHelp.id);
  templateLabel.appendChild(template);
  templateLabel.appendChild(templateHelp);
  const replyFields = document.createElement("div");
  replyFields.className = "reply-options";
  const replyControls = replyOptions.map((option) => {
    const label = document.createElement("label");
    const select = document.createElement("select");
    select.id = `action-reply-${option.key}-${actionId}`;
    label.setAttribute("for", select.id);
    label.textContent = option.label;
    const inherited = addOption(select, "", replyOptionLabel(option));
    addOption(select, "true", option.on);
    addOption(select, "false", option.off);
    select.value = typeof initial[option.key] === "boolean" ? String(initial[option.key]) : "";
    select.addEventListener("change", clearPreview);
    label.appendChild(select);
    replyFields.appendChild(label);
    return {option, select, inherited};
  });
  const durationLabel = document.createElement("label");
  durationLabel.textContent = "禁言时长模式";
  const duration = document.createElement("select");
   for (const [value, label] of [["strict", "严格映射"], ["autonomous", "模型提出时长"], ["cumulative", "按违规次数累计"]]) addOption(duration, value, label);
  duration.value = initial.duration_mode || "strict";
  durationLabel.appendChild(duration);
  const mappingLabel = document.createElement("div");
  mappingLabel.className = "severity-editor";
  const mappingTitle = document.createElement("strong");
  mappingTitle.textContent = "严重级别和禁言时长";
  const mappingHelp = document.createElement("p");
  mappingHelp.className = "field-help";
  mappingHelp.textContent = "模型按严重级别选择对应的禁言时长. 例如 low 表示轻微, high 表示严重; 也可自定义级别名称.";
  const mapping = document.createElement("div");
  mapping.className = "severity-list";
  const mappingRows = [];
  const updateColor = () => updateActionColor(row, type, template, duration, mappingRows);
  function addSeverity(level = "", seconds = "", savedUnit) {
    const entry = document.createElement("div");
    entry.className = "severity-row";
    const levelLabel = document.createElement("label");
    levelLabel.textContent = "级别名称";
    const levelInput = document.createElement("input");
    levelInput.value = level;
    levelInput.placeholder = "例如 low";
    levelLabel.appendChild(levelInput);
    const secondsLabel = document.createElement("label");
    secondsLabel.textContent = "禁言时长";
    const secondsInput = document.createElement("input");
    secondsInput.type = "number";
    secondsInput.min = "1";
    secondsInput.step = "1";
    const initialUnit = savedUnit ?? defaultDurationUnit(seconds);
    secondsInput.value = String(seconds === "" ? "" : seconds / initialUnit);
    secondsLabel.appendChild(secondsInput);
    const unitLabel = document.createElement("label");
    unitLabel.textContent = "单位";
    const unitInput = document.createElement("select");
    for (const [size, label] of durationUnits) addOption(unitInput, String(size), label);
    unitInput.value = String(initialUnit);
    unitLabel.appendChild(unitInput);
    const removeSeverity = document.createElement("button");
    removeSeverity.type = "button";
    removeSeverity.textContent = "删除级别";
    const record = {entry, levelInput, secondsInput, unitInput};
    removeSeverity.addEventListener("click", () => { mappingRows.splice(mappingRows.indexOf(record), 1); entry.remove(); clearPreview(); updateColor(); });
    for (const input of [levelInput, secondsInput, unitInput]) {
      input.addEventListener("input", clearPreview);
      input.addEventListener("change", () => { clearPreview(); if (input === levelInput) updateColor(); });
    }
    for (const child of [levelLabel, secondsLabel, unitLabel, removeSeverity]) entry.appendChild(child);
    mappingRows.push(record);
    mapping.appendChild(entry);
  }
  for (const [level, seconds] of Object.entries(initial.severity_seconds ?? {})) {
    addSeverity(level, seconds, Object.hasOwn(initial.severity_units || {}, level) ? initial.severity_units[level] : undefined);
  }
  const addSeverityButton = document.createElement("button");
  addSeverityButton.type = "button";
  addSeverityButton.textContent = "添加级别";
  addSeverityButton.addEventListener("click", () => { addSeverity(); clearPreview(); updateColor(); });
   for (const child of [mappingTitle, mapping, addSeverityButton, mappingHelp]) mappingLabel.appendChild(child);
   const cumulative = document.createElement("div");
   cumulative.className = "severity-editor cumulative-mute-fields";
  const windowField = document.createElement("div");
  windowField.className = "cumulative-window-field";
  const windowLabel = document.createElement("label");
  windowLabel.textContent = "统计窗口";
  const windowRow = document.createElement("div");
  windowRow.className = "cumulative-window-row";
  const windowDays = document.createElement("input");
  windowDays.id = `cumulative-window-${actionId}`;
  windowDays.type = "number";
  windowDays.min = "1"; windowDays.step = "1";
  windowLabel.setAttribute("for", windowDays.id);
  const windowUnit = document.createElement("select");
  windowUnit.setAttribute("aria-label", "统计窗口单位");
  for (const [seconds, label] of durationUnits) addOption(windowUnit, String(seconds), label);
  const initialWindow = initial.window_seconds;
  const initialUnit = initial.window_unit ?? (initialWindow ? defaultDurationUnit(initialWindow) : 86400);
  windowUnit.value = String(initialUnit);
  windowDays.value = initialWindow ? String(initialWindow / initialUnit) : "";
  const windowHelp = document.createElement("p");
  windowHelp.id = `cumulative-window-help-${actionId}`;
  windowHelp.className = "field-help";
  windowHelp.textContent = "只统计最近这段时间内计入的违规, 更早的不算.";
  windowDays.setAttribute("aria-describedby", windowHelp.id);
  windowUnit.setAttribute("aria-describedby", windowHelp.id);
  for (const node of [windowDays, windowUnit]) windowRow.appendChild(node);
  for (const node of [windowLabel, windowRow, windowHelp]) windowField.appendChild(node);
  const tiersTitle = document.createElement("strong");
  tiersTitle.textContent = "禁言阶梯";
  const tierList = document.createElement("div");
  tierList.className = "cumulative-tier-list";
  const tierRows = [];
  const cumulativeHelp = document.createElement("p");
  cumulativeHelp.className = "field-help";
  cumulativeHelp.id = `cumulative-tiers-help-${actionId}`;
  cumulativeHelp.textContent = "按违规次数依次设置时长, 后一档不能短于前一档. 超出档数后使用最后一档. 成员已有禁言时, 本次时长接在原到期时间后.";
  const addTierButton = document.createElement("button");
  addTierButton.type = "button";
  addTierButton.textContent = "添加档位";
  function refreshTierLabels() {
    tierRows.forEach(({label, unit, removeTier}, index) => {
      label.textContent = `第 ${index + 1} 次违规`;
      unit.setAttribute("aria-label", `第 ${index + 1} 档禁言单位`);
      removeTier.setAttribute("aria-label", `删除第 ${index + 1} 档`);
      removeTier.disabled = tierRows.length === 1;
    });
    addTierButton.disabled = tierRows.length >= 30;
  }
  let tierSequence = 0;
  function addTier(seconds, savedUnit) {
    const entry = document.createElement("div");
    entry.className = "cumulative-tier-row";
    const label = document.createElement("label");
    const amount = document.createElement("input");
    amount.id = `cumulative-tier-${actionId}-${++tierSequence}`;
    amount.type = "number";
    amount.min = amount.step = "1";
    amount.setAttribute("aria-describedby", cumulativeHelp.id);
    label.setAttribute("for", amount.id);
    const unit = document.createElement("select");
    for (const [size, text] of durationUnits) addOption(unit, String(size), text);
    const selectedUnit = savedUnit ?? (seconds === undefined ? 60 : defaultDurationUnit(seconds));
    unit.value = String(selectedUnit);
    amount.value = seconds === undefined ? "" : String(seconds / selectedUnit);
    const removeTier = document.createElement("button");
    removeTier.type = "button";
    removeTier.textContent = "删除";
    const tier = {label, amount, unit, removeTier};
    removeTier.addEventListener("click", () => {
      tierRows.splice(tierRows.indexOf(tier), 1);
      entry.remove();
      refreshTierLabels();
      clearPreview();
    });
    for (const control of [amount, unit]) control.addEventListener("input", clearPreview);
    for (const node of [label, amount, unit, removeTier]) entry.appendChild(node);
    tierList.appendChild(entry);
    tierRows.push(tier);
    refreshTierLabels();
  }
  (initial.tiers_seconds || []).forEach((seconds, index) => addTier(seconds, initial.tier_units?.[index]));
  if (!tierRows.length) addTier();
  addTierButton.addEventListener("click", () => { addTier(); clearPreview(); tierRows.at(-1).amount.focus(); });
  for (const node of [windowField, tiersTitle, tierList, addTierButton, cumulativeHelp]) cumulative.appendChild(node);
  const sharedCount = sharedCountControl();
  for (const node of [windowDays, windowUnit]) node.addEventListener("input", clearPreview);
  const remove = document.createElement("button");
  remove.type = "button"; remove.textContent = "删除动作";
  const updateVisibility = (animate = true) => {
    setPanelVisibility(templateLabel, type.value === "reply", {animate});
    setPanelVisibility(replyFields, type.value === "reply", {animate});
    setPanelVisibility(durationLabel, type.value === "mute", {animate});
    setPanelVisibility(mappingLabel, type.value === "mute" && duration.value === "strict", {animate});
    setPanelVisibility(cumulative, type.value === "mute" && duration.value === "cumulative", {animate});
    sharedCount.update(type.value === "mute", duration.value === "cumulative");
  };
  for (const field of [type, template, duration]) {
    field.addEventListener("input", clearPreview);
    field.addEventListener("change", () => { clearPreview(); updateVisibility(); updateColor(); });
  }
  const up = document.createElement("button");
  const down = document.createElement("button");
  up.type = down.type = "button";
  up.className = "action-move-up";
  down.className = "action-move-down";
  up.textContent = "上移"; down.textContent = "下移";
  const header = document.createElement("div");
  header.className = "action-row-header";
  const order = document.createElement("span");
  order.className = "action-order";
  const orderLabel = document.createElement("span");
  orderLabel.textContent = "动作";
  const number = document.createElement("strong");
  number.className = "action-order-number";
  const handle = document.createElement("button");
  handle.type = "button";
  handle.className = "action-drag-handle";
  handle.textContent = "拖动排序";
  handle.setAttribute("aria-describedby", "action-order-help");
  order.appendChild(orderLabel);
  order.appendChild(number);
  header.appendChild(order);
  header.appendChild(handle);
  const item = {row, type, template, replyControls, duration, mappingRows, windowDays, windowUnit, tierRows,
    initial, number, handle, up, down, updateVisibility};
  remove.addEventListener("click", () => { stopActionFollow(); cancelActionDrag(); actionRows = actionRows.filter((entry) => entry !== item); row.remove(); updateActionOrder(); clearPreview(); });
  up.addEventListener("click", () => { cancelActionDrag(); moveAction(item, actionRows.indexOf(item) - 1, up, true); });
  down.addEventListener("click", () => { cancelActionDrag(); moveAction(item, actionRows.indexOf(item) + 1, down, true); });
  handle.addEventListener("pointerdown", (event) => startActionDrag(event, item));
  handle.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    cancelActionDrag();
    moveAction(item, actionRows.indexOf(item) + (event.key === "ArrowUp" ? -1 : 1), handle, true);
  });
  row.appendChild(header);
  for (const child of [type, templateLabel, durationLabel, mappingLabel, replyFields, remove, up, down]) row.appendChild(child);
  const typeLabel = document.createElement("label");
  typeLabel.className = "action-type-label";
  typeLabel.setAttribute("for", type.id);
  typeLabel.textContent = "动作类型";
  row.appendChild(typeLabel);
  row.appendChild(cumulative);
  row.appendChild(sharedCount.node);
  el("action-list").appendChild(row);
  actionRows.push(item);
  updateActionOrder();
  updateVisibility(false);
  updateColor();
}
function setActions(actions) {
  stopActionFollow();
  cancelActionDrag();
  el("panel-rules").style.paddingBottom = "";
  actionRows = [];
  el("action-list").textContent = "";
  el("action-order-status").textContent = "";
  for (const action of actions) addAction(action);
}
function readActions() {
  return actionRows.map(({type, template, replyControls, duration, mappingRows, windowDays, windowUnit, tierRows, initial}) => {
    if (!["reply", "mute", "recall"].includes(type.value)) { type.focus?.(); throw new Error("请选择动作类型"); }
    const result = {type: type.value};
    if (type.value === "reply") {
      result.template = template.value;
      for (const {option, select} of replyControls) {
        if (select.value) result[option.key] = select.value === "true";
      }
    }
    if (type.value === "mute") {
       result.duration_mode = duration.value;
       if (duration.value === "cumulative") {
         const amount = Number(windowDays.value);
         const windowSize = Number(windowUnit.value);
         const seconds = amount * windowSize;
         if (!Number.isInteger(amount) || !Number.isSafeInteger(seconds) || seconds < 1 || seconds > 365 * 86400) {
           windowDays.focus?.();
           throw new Error("统计窗口须为 1 秒至 365 天, 请填写整数");
         }
         const values = [];
         const units = [];
         for (const tier of tierRows) {
           const amount = Number(tier.amount.value);
           const unit = Number(tier.unit.value);
           const total = amount * unit;
           if (!Number.isSafeInteger(amount) || amount < 1 || !Number.isSafeInteger(total) || total > 2592000) {
             tier.amount.focus?.();
             throw new Error("每档禁言时长须为正整数, 最长 30 天");
           }
           if (total < (values.at(-1) ?? 0)) {
             tier.amount.focus?.();
             throw new Error("后一档禁言时长不能短于前一档");
           }
           values.push(total);
           units.push(unit);
         }
         result.window_seconds = seconds;
         result.tiers_seconds = values;
         if (initial.window_unit !== undefined || initial.window_seconds !== seconds
             || windowSize !== defaultDurationUnit(seconds)) result.window_unit = windowSize;
         if (initial.tier_units || initial.tiers_seconds?.length !== values.length || values.some((seconds, index) =>
           initial.tiers_seconds[index] !== seconds || units[index] !== defaultDurationUnit(seconds))) result.tier_units = units;
         return result;
       }
      const mapping = {};
      if (duration.value === "strict") {
        const units = Object.create(null);
        if (!mappingRows.length) throw new Error("请至少添加一个严重级别");
        for (const {levelInput, secondsInput, unitInput} of mappingRows) {
          const level = levelInput.value;
          const amount = Number(secondsInput.value);
          const seconds = amount * Number(unitInput.value);
          if (!level.trim()) throw new Error("请填写级别名称");
          if (Object.hasOwn(mapping, level)) throw new Error("级别名称不能重复");
          if (!secondsInput.value.trim() || !Number.isSafeInteger(amount) || amount <= 0 || !Number.isSafeInteger(seconds) || seconds > 2592000) throw new Error("禁言时长须为正整数, 最长 30 天");
           Object.defineProperty(mapping, level, {value: seconds, enumerable: true});
          units[level] = Number(unitInput.value);
         }
        if (initial.severity_units || Object.entries(mapping).some(([level, seconds]) =>
          !Object.hasOwn(initial.severity_seconds || {}, level) ||
          initial.severity_seconds[level] !== seconds || units[level] !== defaultDurationUnit(seconds))) {
          result.severity_units = units;
        }
      }
      result.severity_seconds = mapping;
    }
    return result;
  });
}
el("add-action").addEventListener("click", () => { stopActionFollow(); cancelActionDrag(); clearPreview(); addAction(); });
el("preview").addEventListener("click", async () => {
  if (saving) return;
  stopActionFollow();
  el("panel-rules").style.paddingBottom = "";
  clearPreview();
  const saveRevision = revision;
  saving = true;
  updateRuleSaveControls();
  try {
    const scope = editingScope ? JSON.parse(editingScope) : group();
    if (!scope.platform_id || !scope.group_id) throw new Error("请选择所属群");
    if (!allGroups() && JSON.stringify(group()) !== JSON.stringify(scope)) throw new Error("请返回原群编辑, 或重新选择当前群的规则");
    const version = Number(el("version").value);
    if (!Number.isSafeInteger(version) || version < 0) throw new Error("规则状态无效, 请刷新页面后重试");
    const priority = Number(el("priority").value);
    if (!Number.isInteger(priority) || priority < -2147483648 || priority > 2147483647) throw new Error("优先级必须是 32 位整数");
    const fields = {...scope, rule_id: el("rule").value.trim(), expected_version: version,
      text: el("text").value, priority, enabled: el("enabled").checked, execution_mode: el("rule-execution-mode").value, actions: readActions()};
    if (ruleTogglesInFlight.has(JSON.stringify([scope.platform_id, scope.group_id, fields.rule_id]))) throw new Error("规则状态正在保存, 请稍后重试");
    el("save-status").textContent = "正在保存规则...";
    const received = await bridge.apiPost("rules/preview", fields);
    if (revision !== saveRevision) return;
    pending = received;
    const saved = await bridge.apiPost("rules/confirm", received);
    const changedDuringConfirm = revision !== saveRevision;
    const sameDraft = () => editingScope === JSON.stringify(scope) && el("rule").value.trim() === fields.rule_id;
    if (!changedDuringConfirm || (sameDraft() && Number(el("version").value) === version)) {
      if (Number.isSafeInteger(saved.version)) {
        el("version").value = String(saved.version);
        setRuleIdLocked(fields.rule_id);
        el("rule-group-picker").hidden = true;
        el("new-rule-enabled").hidden = true;
        el("rule-form-title").textContent = "编辑规则";
        for (const action of actionRows) action.updateVisibility(false);
      }
      clearPreview();
      if (!changedDuringConfirm) captureRuleBaseline();
      const completedRevision = revision;
      const currentScope = allGroups() || JSON.stringify(group()) === JSON.stringify(scope);
      await Promise.all([currentScope ? loadCurrentRules() : Promise.resolve(), refreshGroupCounts()]);
      if ((changedDuringConfirm || revision !== completedRevision) && sameDraft()) {
        showFeedback("规则已保存, 新修改尚未保存.", "warning");
      } else showFeedback("规则已保存.");
    } else {
      await refreshGroupCounts();
      if (editingScope === JSON.stringify(scope) && el("rule").value.trim() === fields.rule_id) {
        showFeedback("规则已保存, 新修改尚未保存.", "warning");
      } else showFeedback("规则已保存.");
    }
  } catch (error) {
    if (revision === saveRevision) {
      const focused = document.activeElement;
      if (focused && focused !== document.body && typeof focused.setAttribute === "function" &&
          ["INPUT", "SELECT", "TEXTAREA"].includes(focused.tagName)) {
        markFieldInvalid(focused, true, error.message || "");
      }
      feedbackError(error, "保存失败");
    }
  } finally {
    if (el("save-status").textContent === "正在保存规则...") el("save-status").textContent = "";
    pending = null;
    saving = false;
    updateRuleSaveControls();
  }
});

function addOption(select, value, label) {
  const option = document.createElement("option");
  option.value = value;
  option.title = label;
  option.textContent = label;
  select.appendChild(option);
  return option;
}
function groupKey(item) { return JSON.stringify([item.platform_id, item.group_id]); }
function baseGroupName(item) { return item.alias?.trim() || item.platform_name?.trim() || "未命名群"; }
let readableGroupNames = new Map();
function updateReadableGroupNames() {
  const groupsByName = new Map();
  for (const item of knownGroups) {
    const name = baseGroupName(item);
    if (!groupsByName.has(name)) groupsByName.set(name, []);
    groupsByName.get(name).push(groupKey(item));
  }
  readableGroupNames = new Map();
  for (const [name, keys] of groupsByName) {
    keys.sort().forEach((key, index) => readableGroupNames.set(key, keys.length > 1 ? `${name} (${index + 1})` : name));
  }
}
function groupName(item) { return readableGroupNames.get(groupKey(item)) || baseGroupName(item); }
function updateGroupOptions() {
  const select = el("group-select");
  const current = group();
  updateReadableGroupNames();
  select.textContent = "";
  addOption(select, "", "所有群");
  for (const item of knownGroups) addOption(select, groupKey(item), groupName(item));
  select.value = knownGroups.some((item) => groupKey(item) === groupKey(current)) ? groupKey(current) : "";
  updateRecordsGroupOptions();
}
function updateRecordsGroupOptions() {
  const select = el("records-group-filter");
  select.textContent = "";
  addOption(select, "", "全部群");
  for (const item of knownGroups) addOption(select, groupKey(item), groupName(item));
  if (!recordsAll() && !knownGroups.some((item) => groupKey(item) === groupKey(recordsScope))) {
    addOption(select, groupKey(recordsScope), `未命名群 (${recordsScope.group_id})`);
  }
  select.value = recordsAll() ? "" : groupKey(recordsScope);
}
function currentGroupInfo() {
  const scope = group();
  return knownGroups.find((item) => item.platform_id === scope.platform_id && item.group_id === scope.group_id);
}
function updateGroupNameControls(resetAlias = true) {
  const scope = group();
  const item = currentGroupInfo();
  const selected = !!scope.platform_id && !!scope.group_id;
  if (resetAlias) el("group-alias").value = item?.alias || "";
  el("save-group-alias").disabled = !selected || nameLookups.has(JSON.stringify(["group-alias", scope.platform_id, scope.group_id]));
  el("get-group-name").disabled = !selected || nameLookups.has(JSON.stringify(["group-name", scope.platform_id, scope.group_id]));
  el("group-detail").hidden = !selected;
  el("group-detail-empty").hidden = selected;
  el("group-detail-name").textContent = selected ? groupName(item || scope) : "";
}
async function changeGroupName(endpoint, {automatic = false} = {}) {
  const scope = group();
  if (!scope.platform_id || !scope.group_id) return;
  const requestKey = JSON.stringify([endpoint, scope.platform_id, scope.group_id]);
  if (nameLookups.has(requestKey)) return;
  nameLookups.add(requestKey);
  const button = el(endpoint === "group-alias" ? "save-group-alias" : "get-group-name");
  const aliasDraft = el("group-alias").value;
  button.disabled = true;
  el("group-name-status").textContent = endpoint === "group-name" ? "正在获取群名..." : "正在保存备注...";
  try {
    const result = await bridge.apiPost(endpoint, endpoint === "group-alias" ? {...scope, name: aliasDraft} : scope);
    const index = knownGroups.findIndex((item) => item.platform_id === scope.platform_id && item.group_id === scope.group_id);
    const changedName = endpoint === "group-alias" ? {alias: result.alias} : {platform_name: result.platform_name};
    if (index < 0) knownGroups.push({...scope, rule_count: 0, ...changedName});
    else knownGroups[index] = {...knownGroups[index], ...changedName};
    if (JSON.stringify(group()) !== JSON.stringify(scope)) {
      updateReadableGroupNames();
      if (!automatic) showFeedback(endpoint === "group-alias" ? "备注已保存." : "群名已更新.");
      return;
    }
    const currentDraft = el("group-alias").value;
    updateGroupOptions();
    updateGroupNameControls();
    renderGroupList();
    renderAllGroupStatus();
    if (endpoint === "group-name" || currentDraft !== aliasDraft) el("group-alias").value = currentDraft;
    el("group-name-status").textContent = "";
    if (!automatic) showFeedback(endpoint === "group-alias" ? currentDraft !== aliasDraft
      ? "备注已保存, 新修改尚未保存." : "备注已保存." : "群名已更新.", currentDraft !== aliasDraft && endpoint === "group-alias" ? "warning" : "success");
  } catch {
    const message = endpoint === "group-alias" ? "备注保存失败." : "无法获取群名, 可填写群备注.";
    if (automatic && JSON.stringify(group()) === JSON.stringify(scope)) el("group-name-status").textContent = message;
    else if (!automatic) { el("group-name-status").textContent = ""; showFeedback(message, "error"); }
  } finally {
    nameLookups.delete(requestKey);
    updateGroupNameControls(false);
  }
}

function groupMonitoring(item) {
  if (!currentSettings || !Array.isArray(currentSettings.monitoring_groups)) return null;
  const listed = currentSettings.monitoring_groups.includes(`${item.platform_id}/${item.group_id}`);
  return currentSettings.monitoring_mode === "allowlist" ? listed : !listed;
}
function groupMonitoringState(item) {
  const allowed = groupMonitoring(item);
  if (allowed === null) return ["状态不可用", "muted"];
  if (!allowed) return ["已停用", "muted"];
  if (!runtimeStatus) return ["状态不可用", "muted"];
  return runtimeStatus.monitoring === "dry_run" ? ["允许监控", "success"] : ["监控未启动", "warning"];
}
function renderQuickStart() {
  if (quickStartCompleted === true) { el("quick-start").hidden = true; return; }
  const settings = currentSettings;
  const groups = knownGroups.filter((item) => !item.restored_only);
  const hasText = (value) => typeof value === "string" && value.trim().length > 0;
  const model = !settings ? null : settings.decision_backend === "llm" && hasText(settings.llm_provider_id);
  const group = !groupsLoaded || !settings || !Array.isArray(settings.monitoring_groups) ? null
    : groups.some((item) => groupMonitoring(item) === true);
  const validCount = (item) => Number.isSafeInteger(item.rule_count) && item.rule_count >= 0;
  const rules = !groupsLoaded ? null : groups.some((item) => validCount(item) && item.rule_count > 0)
    ? true : groups.every(validCount) ? false : null;
  const steps = [
    ["model", model, settingsLoadFailed],
    ["group", group, groupsLoadFailed || settingsLoadFailed || (!!settings && !Array.isArray(settings.monitoring_groups))],
    ["rule", rules, groupsLoadFailed || (groupsLoaded && rules === null)],
  ];
  for (const [name, done, unavailable] of steps) {
    const state = el(`quick-start-${name}-state`);
    const value = done === true ? "done" : done === false ? "pending" : "unknown";
    state.textContent = done === true ? "已完成" : done === false ? "未完成" : unavailable ? "状态不可用" : "读取中";
    state.setAttribute("data-state", value);
    state.closest?.("li")?.setAttribute("data-state", value);
  }
  const completed = steps.filter(([, done]) => done === true).length;
  el("quick-start").hidden = false;
  if (completed === steps.length && quickStartCompleted === false && !quickStartSaving && !quickStartSaveFailed) {
    quickStartSaving = true;
    bridge.apiPost("quick-start/complete", {}).then((result) => {
      if (result?.completed === true) quickStartCompleted = true;
      else quickStartSaveFailed = true;
    }).catch(() => { quickStartSaveFailed = true; }).finally(() => { quickStartSaving = false; renderQuickStart(); });
  }
  el("quick-start-progress").textContent = quickStartSaving ? "正在保存进度..." : quickStartSaveFailed
    ? "无法保存进度, 请刷新页面重试." : quickStartStateFailed ? "无法读取进度, 请刷新页面重试."
    : steps.every(([, done]) => done !== null) ? `已完成 ${completed} / ${steps.length}`
    : steps.some(([, done, unavailable]) => done === null && unavailable) ? "部分进度不可用" : "正在读取进度...";
}
function chooseGroup(item) {
  selectedScope = {platform_id: item.platform_id, group_id: item.group_id};
  updateGroupOptions();
  return selectCurrentGroup();
}
function renderGroupList(preserveClosing = false) {
  renderQuickStart();
  window.SentinelOverview?.setGroups(knownGroups.map((item) => ({...item, name: groupName(item)})));
  const container = el("groups-list");
  el("groups-count").textContent = groupsLoaded ? `${knownGroups.length} 个群` : "";
  const editor = el("group-detail-panel");
  const home = el("group-detail-home");
  if (!groupsLoaded || !knownGroups.length) {
    expandedGroupKey = null;
    cancelPanelTransition(editor);
    editor.hidden = false;
    if (editor.parentNode !== home) home.appendChild(editor);
    groupRows.clear();
    container.textContent = !groupsLoaded ? (groupsLoadFailed ? "群列表不可用." : "正在读取群列表...") : "还没有已知群, 可在下方添加.";
    groupListMessage = true;
    return;
  }
  if (groupListMessage) { container.textContent = ""; groupListMessage = false; }
  const selectedKey = groupKey(group());
  const keys = new Set(knownGroups.map(groupKey));
  if (expandedGroupKey !== selectedKey || !keys.has(expandedGroupKey)) expandedGroupKey = null;
  if (!expandedGroupKey && editor.parentNode !== home && !preserveClosing) {
    cancelPanelTransition(editor);
    editor.hidden = false;
    home.appendChild(editor);
  }
  for (const [key, entry] of groupRows) {
    if (keys.has(key)) continue;
    if (editor.parentNode === entry.row) home.appendChild(editor);
    entry.row.remove();
    groupRows.delete(key);
  }
  for (const [index, item] of knownGroups.entries()) {
    const key = groupKey(item);
    let entry = groupRows.get(key);
    if (!entry) {
      const row = document.createElement("div");
      const identity = document.createElement("div");
      const name = document.createElement("strong");
      const meta = document.createElement("p");
      identity.appendChild(name); identity.appendChild(meta);
      const state = document.createElement("span");
      state.className = "badge";
      const viewRules = document.createElement("button");
      viewRules.type = "button";
      viewRules.className = "secondary group-rules";
      viewRules.textContent = "查看群规则";
      viewRules.addEventListener("click", async () => {
        const chosen = knownGroups.find((group) => groupKey(group) === key);
        if (!chosen) return;
        await chooseGroup(chosen);
        if (groupKey(group()) === key) selectTab("rules");
      });
      const button = document.createElement("button");
      button.type = "button"; button.textContent = "配置";
      button.setAttribute("aria-controls", "group-detail-panel");
      button.addEventListener("click", () => {
        const chosen = knownGroups.find((group) => groupKey(group) === key);
        if (!chosen) return;
        if (expandedGroupKey === key) {
          expandedGroupKey = null;
          renderGroupList(true);
          setPanelVisibility(editor, false, {onHidden: () => {
            if (!expandedGroupKey && editor.parentNode === row) home.appendChild(editor);
          }});
          return;
        }
        expandedGroupKey = key;
        let result;
        if (key === groupKey(group())) renderGroupList();
        else result = chooseGroup(chosen);
        setPanelVisibility(editor, true, {force: true});
        row.scrollIntoView?.({behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start"});
        return result;
      });
      row.appendChild(identity); row.appendChild(state); row.appendChild(viewRules); row.appendChild(button);
      entry = {row, name, meta, state, button};
      groupRows.set(key, entry);
    }
    const expanded = key === expandedGroupKey;
    entry.row.className = expanded ? "group-row is-editing" : "group-row";
    entry.name.textContent = groupName(item);
    entry.meta.textContent = `${item.rule_count ?? 0} 条规则`;
    const allowed = groupMonitoring(item);
    entry.state.setAttribute("data-tone", allowed === true ? "success" : allowed === false ? "error" : "muted");
    entry.state.textContent = allowed === true ? "启用监控" : allowed === false ? "关闭监控" : "状态不可用";
    entry.state.title = groupMonitoringState(item)[0];
    entry.button.textContent = expanded ? "收起" : "配置";
    entry.button.setAttribute("aria-expanded", String(expanded));
    if (container.children[index] !== entry.row) container.insertBefore(entry.row, container.children[index] || null);
    if (expanded && editor.parentNode !== entry.row) {
      cancelPanelTransition(editor);
      entry.row.appendChild(editor);
    }
  }
}
async function refreshGroupCounts() {
  try {
    const groups = await bridge.apiGet("groups");
    if (!Array.isArray(groups)) return;
    const counts = new Map(groups.map((item) => [groupKey(item), item.rule_count]));
    for (const item of knownGroups) {
      if (counts.has(groupKey(item))) { item.rule_count = counts.get(groupKey(item)); delete item.restored_only; }
    }
    renderGroupList();
  } catch { /* Counts stay as last loaded. */ }
}
function renderAllGroupStatus() {
  const body = el("groups-status-body");
  body.textContent = "";
  const displayedGroups = knownGroups;
  el("status-groups-total").textContent = groupsLoaded ? String(displayedGroups.length) : "-";
  el("status-groups-enabled").textContent = groupsLoaded && currentSettings
    ? String(displayedGroups.filter((item) => groupMonitoring(item) === true).length) : "-";
  if (!groupsLoaded) { el("all-groups-status-message").textContent = groupsLoadFailed ? "群列表不可用." : "正在读取群列表..."; return; }
  if (!knownGroups.length) { el("all-groups-status-message").textContent = "还没有已知群."; return; }
  const truncated = displayedGroups.some((item) => groupSummaries.get(groupKey(item))?.truncated);
  el("all-groups-status-message").textContent = allGroupsLoading ? "正在读取统计..." : truncated ? "带 + 的统计仅覆盖该群最近的部分消息." : "";
  if (!allGroupsLoading && displayedGroups.some((item) => groupSummaryFailures.has(groupKey(item)))) el("all-groups-status-message").textContent += " 部分群统计不可用.";
  for (const item of displayedGroups) {
    const summary = groupSummaries.get(groupKey(item));
    const recent = summary?.recent_24h;
    const number = (value) => value == null ? "-" : `${value}${summary.truncated ? "+" : ""}`;
    const [monitorLabel, monitorTone] = groupMonitoringState(item);
    const values = [groupName(item), monitorLabel, number(recent?.messages), number(recent?.proposed),
      number(recent?.no_action), summary?.latency_p95_ms == null ? "-" : `${summary.latency_p95_ms} ms`, String(item.rule_count ?? "-"),
      item.last_activity ? localTimeFor(item.last_activity) : "-"];
    const row = document.createElement("tr");
    for (const [index, value] of values.entries()) {
      const cell = document.createElement("td");
      cell.setAttribute("data-label", ["群", "监控状态", "消息数", "拟执行", "未违反规则", "P95 延迟", "已保存规则", "最近活动"][index]);
      if (index === 1) {
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.setAttribute("data-tone", monitorTone);
        badge.textContent = value;
        cell.appendChild(badge);
      } else cell.textContent = value;
      if (index >= 2 && index <= 6) cell.className = "number";
      row.appendChild(cell);
    }
    body.appendChild(row);
  }
}
async function loadAllGroupSummaries() {
  const requestRevision = ++allGroupsRevision;
  if (!groupsLoaded || !knownGroups.length) { allGroupsLoading = false; renderAllGroupStatus(); return; }
  allGroupsLoading = true;
  renderAllGroupStatus();
  const items = [...knownGroups];
  let next = 0;
  const failed = new Set();
  const results = new Map();
  async function worker() {
    while (next < items.length) {
      const item = items[next++];
      try { results.set(groupKey(item), await bridge.apiGet("summary", {platform_id: item.platform_id, group_id: item.group_id})); }
      catch { failed.add(groupKey(item)); }
    }
  }
  await Promise.all(Array.from({length: Math.min(items.length, 6)}, worker));
  if (requestRevision !== allGroupsRevision) return;
  allGroupsLoading = false;
  groupSummaries = results;
  groupSummaryFailures = failed;
  renderAllGroupStatus();
}
el("refresh-all-groups").addEventListener("click", loadAllGroupSummaries);
el("save-group-alias").addEventListener("click", () => changeGroupName("group-alias"));
el("get-group-name").addEventListener("click", () => changeGroupName("group-name"));
const attemptedAutomaticNames = new Set();
function lookupMissingGroupName() {
  const scope = group();
  const item = currentGroupInfo();
  const key = JSON.stringify(scope);
  if (!scope.platform_id || !scope.group_id || item?.alias || item?.platform_name || attemptedAutomaticNames.has(key)) return;
  if (!knownPlatforms.some((platform) => platform.id === scope.platform_id)) return;
  attemptedAutomaticNames.add(key);
  changeGroupName("group-name", {automatic: true});
}
function rememberRecordsFilter() {
  const selection = {records_platform_id: recordsScope.platform_id, records_group_id: recordsScope.group_id};
  const currentRevision = ++recordsStateRevision;
  stateSave = stateSave.catch(() => {}).then(async () => {
    if (currentRevision !== recordsStateRevision) return;
    try {
      await bridge.apiPost("ui-state", selection);
    } catch {
      if (currentRevision === recordsStateRevision) showFeedback("无法保存群筛选.", "error");
    }
  });
}
function resetRecordsView() {
  recordsRevision += 1;
  recordsSummaryRevision += 1;
  loadedRecords = [];
  streamChanges.clear();
  recordNodes.clear();
  recordsCursor = null;
  el("records-next").disabled = true;
  el("records-body").textContent = "";
  el("records-match-count").textContent = "匹配 0 条";
  el("records-status").textContent = "";
  el("records-empty").hidden = true;
  el("summary-status").textContent = "";
  for (const id of ["stat-messages", "stat-proposed", "stat-no-action", "stat-latency"]) el(id).textContent = "—";
  updateFilterCounts(null);
}
function applyRecordsScope(next, {remember = true, clearExpanded = true} = {}) {
  recordsScope = {platform_id: next.platform_id, group_id: next.group_id};
  recordsScopeTouched = true;
  updateRecordsGroupOptions();
  updateFilterSummary();
  if (clearExpanded) expandedMessages.clear();
  resetRecordsView();
  if (remember) rememberRecordsFilter();
  return Promise.all([loadRecords(true), loadRecordsSummary()]);
}
el("records-group-filter").addEventListener("change", () => {
  const value = el("records-group-filter").value;
  let next = {platform_id: "", group_id: ""};
  if (value) {
    try { const [platform_id, group_id] = JSON.parse(value); next = {platform_id, group_id}; } catch { return; }
  }
  return applyRecordsScope(next);
});
let locatedTimer = null;
async function jumpToRecord(target) {
  if (!target || typeof target.message_id !== "string") return;
  const next = {platform_id: target.platform_id, group_id: target.group_id};
  const key = JSON.stringify([next.platform_id, next.group_id, target.message_id]);
  selectTab("records", {updateData: false});
  ensureLive();
  if (groupKey(next) !== groupKey(recordsScope)) await applyRecordsScope(next);
  else await refreshVisibleRecords();
  let guard = 0;
  while (!loadedRecords.some((row) => recordKey(row) === key) && !el("records-next").disabled && guard++ < 10) await loadRecords(false);
  const row = loadedRecords.find((item) => recordKey(item) === key);
  if (!row) {
    showFeedback("没有找到这条消息的判定记录, 它可能已被清理, 可继续加载更早的记录再查找.", "warning");
    return;
  }
  if (!matchesRecord(row)) {
    currentFilter = currentExecutionFilter = "all";
    recordSearch = "";
    el("records-search").value = "";
    el("records-decision-filter").value = "all";
    el("records-execution-filter").value = "all";
    updateFilterSummary();
    renderRecords(loadedRecords);
  }
  const nodes = recordNodes.get(key);
  if (!nodes) return;
  if (!expandedMessages.has(key)) nodes[0].click();
  nodes[0].scrollIntoView?.({behavior: prefersReducedMotion() ? "auto" : "smooth", block: "center"});
  nodes[0].focus?.({preventScroll: true});
  if (locatedTimer !== null) clearTimeout(locatedTimer);
  for (const stale of document.querySelectorAll?.("tr.record.is-located") || []) stale.classList.remove("is-located");
  nodes[0].classList.add("is-located");
  locatedTimer = setTimeout(() => { nodes[0].classList.remove("is-located"); locatedTimer = null; }, 2600);
}
window.SentinelOverview?.setJump(jumpToRecord);
function rememberGroup() {
  const selection = group();
  const currentRevision = ++stateRevision;
  stateSave = stateSave.catch(() => {}).then(async () => {
    if (currentRevision !== stateRevision) return;
    try {
      await bridge.apiPost("ui-state", selection);
      if (currentRevision === stateRevision) el("selection-status").textContent = "";
    } catch {
      if (currentRevision === stateRevision) showFeedback("无法保存上次选择.", "error");
    }
  });
}
function describeRuleAction(action) {
  const name = Object.hasOwn(actionNames, action.type) ? actionNames[action.type] : String(action.type ?? "未知动作");
  let extra = "";
  if (action.type === "mute") {
    if (action.duration_mode === "strict") {
      const levels = Object.entries(action.severity_seconds || {}).map(([level, seconds]) =>
        `${level}: ${formatConfiguredDuration(seconds, action.severity_units?.[level])}`);
      extra = ` (${levels.join(", ") || "未配置级别"})`;
     } else if (action.duration_mode === "cumulative") {
       const tiers = (action.tiers_seconds || []).map((seconds, index) => formatConfiguredDuration(seconds, action.tier_units?.[index]));
       extra = ` (${formatConfiguredDuration(action.window_seconds, action.window_unit)}内累计: ${tiers.join(" / ")})`;
     } else extra = action.duration_mode === "autonomous" ? " (模型提出时长)" : " (时长模式未知)";
   } else if (action.type === "reply") {
     const options = replyOptions.map((option) => replyOptionLabel(option, action[option.key]));
     extra = ` / ${options.join(" / ")} (${action.template ?? ""})`;
   }
  return `${name}${extra}`;
}
function detachedRuleDraft() {
  return editingScope !== null && !expandedRuleCard && !el("rule-form").hidden;
}
function setRuleIdLocked(ruleId) {
  const input = el("rule");
  input.value = ruleId;
  input.readOnly = true;
  input.hidden = true;
  const display = el("rule-id-value");
  display.textContent = ruleId;
  display.hidden = false;
}
function setRuleIdEditable() {
  const input = el("rule");
  input.value = "";
  input.readOnly = false;
  input.hidden = false;
  const display = el("rule-id-value");
  display.textContent = "";
  display.hidden = true;
}
function updateNewRuleButton() {
  const button = el("new-rule");
  const canCancel = detachedRuleDraft();
  const scope = group();
  button.textContent = canCancel ? "取消" : "新建规则";
  button.setAttribute("aria-expanded", String(canCancel));
  button.disabled = saving || (!canCancel && (allGroups() ? !groupsLoaded || !knownGroups.length : !scope.platform_id || !scope.group_id));
  button.title = button.disabled ? (saving ? "正在保存规则" : "请先添加群") : "";
}
function updateRuleSaveControls() {
  el("preview").disabled = saving;
  const buttons = document.querySelectorAll?.(".rule-edit, .rule-history-toggle") || (expandedRuleCard ? [expandedRuleCard.querySelector?.(".rule-edit")].filter(Boolean) : []);
  for (const button of buttons) button.disabled = saving;
  for (const toggle of document.querySelectorAll?.(".rule-state-toggle input") || []) {
    toggle.disabled = saving || ruleTogglesInFlight.has(toggle.ruleKey);
  }
  updateNewRuleButton();
}
function parkRuleEditor() {
  const form = el("rule-form");
  const transition = cancelPanelTransition(form);
  if (transition && !transition.visible) form.hidden = true;
  const parent = form.parentNode;
  const panel = el("panel-rules");
  if (expandedRuleCard === parent) expandedRuleCard = null;
  if (parent && parent !== panel) {
    parent.classList?.remove("is-editing");
    const button = parent.querySelector?.(".rule-edit");
    if (button) { button.setAttribute("aria-expanded", "false"); button.textContent = "编辑"; button.title = ""; }
    panel.insertBefore(form, el("current-rules"));
  }
  updateNewRuleButton();
}
function attachRuleEditor(card, button) {
  const form = el("rule-form");
  if (form.parentNode !== card) parkRuleEditor();
  expandedRuleCard = card;
  card.classList?.add("is-editing");
  button.setAttribute("aria-expanded", "true");
  button.textContent = "收起";
  button.title = "收起并放弃未保存的修改";
  if (form.parentNode !== card) card.appendChild(form);
  updateNewRuleButton();
}
function closeRuleEditor() {
  stopActionFollow();
  cancelActionDrag();
  el("panel-rules").style.paddingBottom = "";
  clearPreview();
  const form = el("rule-form");
  editingScope = null;
  suspendedRuleDraft = false;
  const parent = form.parentNode;
  if (expandedRuleCard === parent) expandedRuleCard = null;
  parent?.classList?.remove("is-editing");
  const button = parent?.querySelector?.(".rule-edit");
  if (button) { button.setAttribute("aria-expanded", "false"); button.textContent = "编辑"; button.title = ""; }
  updateNewRuleButton();
  setPanelVisibility(form, false, {onHidden: parkRuleEditor});
  el("save-status").textContent = "";
}
function resetRuleDetail() {
  ruleDetailRevision += 1;
  if (ruleDetail?.kind === "history") ruleDetail.setActive(false);
  if (visibleRuleDetail?.kind === "history") {
    cancelPanelTransition(visibleRuleDetail.panel);
    visibleRuleDetail.panel.hidden = true;
  }
  ruleDetail = null;
  visibleRuleDetail = null;
}
function selectRuleDetail(next) {
  const previous = ruleDetail;
  const discard = previous === next && previous?.kind === "edit";
  if (previous === next) next = null;
  const current = ++ruleDetailRevision;
  previous?.setActive(false, discard);
  ruleDetail = next;
  next?.setActive(true);
  const open = () => {
    if (current !== ruleDetailRevision) return;
    if (visibleRuleDetail?.panel === el("rule-form") && editingScope === null) parkRuleEditor();
    visibleRuleDetail = next;
    return next?.open();
  };
  const visible = visibleRuleDetail;
  if (visible && visible !== next && !visible.panel.hidden) {
    setPanelVisibility(visible.panel, false, {force: true, onHidden: open});
  } else if (visible === next && next) {
    return next.open();
  } else return open();
}
async function loadCurrentRules() {
  const grouped = allGroups();
  const scopes = grouped ? knownGroups.map((item) => ({platform_id: item.platform_id, group_id: item.group_id})) : [group()];
  const requestRevision = ++rulesRevision;
  const container = el("current-rules");
  const initialLoading = !container.children.length;
  if (initialLoading) { container.textContent = "正在读取规则..."; fadeInContent(container); }
  const loadingFade = initialLoading ? loadingFadeDelay(container) : Promise.resolve();
  try {
    const batches = scopes.map((scope) => ({scope, rules: null, error: null}));
    let next = 0;
    async function worker() {
      while (next < batches.length) {
        const batch = batches[next++];
        try { batch.rules = await bridge.apiGet("rules", batch.scope); }
        catch (error) { batch.error = error; }
      }
    }
    await Promise.all(Array.from({length: Math.min(batches.length, 6)}, worker));
    await loadingFade;
    if (requestRevision !== rulesRevision) return;
    const form = el("rule-form");
    const anchorBefore = !form.hidden && form.getClientRects?.().length ? form.getBoundingClientRect().top : null;
    const focused = form.contains?.(document.activeElement) ? document.activeElement : null;
    let selection = null;
    try {
      if (Number.isInteger(focused?.selectionStart) && Number.isInteger(focused?.selectionEnd)) {
        selection = [focused.selectionStart, focused.selectionEnd, focused.selectionDirection];
      }
    } catch { /* Some input types do not expose a text selection. */ }
    if (expandedRuleCard && form.parentNode === expandedRuleCard) {
      for (const {row} of actionRows) row.style.animation = "none";
    }
    resetRuleDetail();
    parkRuleEditor();
    ruleDescriptions.length = 0;
    const nextContainer = document.createElement("div");
    let editorDestination = null;
    if (!batches.length) nextContainer.textContent = groupsLoadFailed ? "群列表不可用." : "还没有已知群.";
    for (const batch of batches) {
      const current = batch.scope;
      let destination = nextContainer;
      if (grouped) {
        const section = document.createElement("section");
        section.className = "rule-group";
        const heading = document.createElement("h2");
        const info = knownGroups.find((item) => groupKey(item) === groupKey(current));
        heading.textContent = groupName(info || current);
        section.appendChild(heading);
        destination = document.createElement("div");
        destination.className = "rule-group-items";
        section.appendChild(destination);
        nextContainer.appendChild(section);
      }
      if (batch.error) { showError(destination, batch.error); continue; }
      const rules = batch.rules;
      if (!Array.isArray(rules)) { destination.textContent = "无法读取规则."; continue; }
      if (!rules.length) destination.textContent = "该群还没有规则.";
      for (const rule of rules) {
      const item = document.createElement("div");
      item.className = "rule-card";
      const content = document.createElement("div");
      const meta = document.createElement("div");
      meta.className = "rule-meta";
      const title = document.createElement("strong");
      title.textContent = rule.rule_id;
      const ruleKey = JSON.stringify([current.platform_id, current.group_id, rule.rule_id]);
      const toggleLabel = document.createElement("label");
      toggleLabel.className = "rule-state-toggle";
      const state = document.createElement("span");
      state.textContent = rule.enabled ? "已启用" : "已关闭";
      const toggle = document.createElement("input");
      toggle.type = "checkbox";
      toggle.checked = rule.enabled;
      toggle.ruleKey = ruleKey;
      toggle.disabled = saving || ruleTogglesInFlight.has(ruleKey);
      toggle.setAttribute("role", "switch");
      toggle.setAttribute("aria-label", `启用规则 ${rule.rule_id}`);
      toggle.addEventListener("change", async () => {
        if (saving || ruleTogglesInFlight.has(ruleKey)) { toggle.checked = rule.enabled; return; }
        const enabled = toggle.checked;
        const originalVersion = rule.version;
        ruleTogglesInFlight.add(ruleKey);
        toggle.disabled = true;
        el("rule-list-status").textContent = "正在更新规则状态...";
        try {
          const fields = {...current, rule_id: rule.rule_id, expected_version: originalVersion,
            text: rule.text, priority: rule.priority ?? 0, enabled, execution_mode: rule.execution_mode ?? "inherit", actions: rule.actions || []};
          const preview = await bridge.apiPost("rules/preview", fields);
          const saved = await bridge.apiPost("rules/confirm", preview);
          if (editingScope === JSON.stringify(current) && el("rule").value === rule.rule_id &&
              el("rule").readOnly && el("version").value === String(originalVersion) && Number.isSafeInteger(saved.version)) {
            el("version").value = String(saved.version);
            el("enabled").checked = enabled;
            clearPreview();
          }
          ruleTogglesInFlight.delete(ruleKey);
          if (allGroups() || JSON.stringify(group()) === JSON.stringify(current)) await loadCurrentRules();
          el("rule-list-status").textContent = "";
          showFeedback(enabled ? "规则已启用." : "规则已关闭.");
        } catch (error) {
          toggle.checked = rule.enabled;
          ruleTogglesInFlight.delete(ruleKey);
          if (allGroups() || JSON.stringify(group()) === JSON.stringify(current)) await loadCurrentRules();
          el("rule-list-status").textContent = "";
          feedbackError(error);
        } finally {
          ruleTogglesInFlight.delete(ruleKey);
          toggle.disabled = false;
        }
      });
      toggleLabel.appendChild(state);
      toggleLabel.appendChild(toggle);
      meta.appendChild(title);
      meta.appendChild(toggleLabel);
      const text = document.createElement("p");
      text.textContent = rule.text;
      const currentConfig = document.createElement("section");
      currentConfig.className = "rule-current-config";
      const configHeading = document.createElement("div");
      configHeading.className = "rule-current-heading";
      const configTitle = document.createElement("strong");
      configTitle.textContent = "当前配置";
      const priority = document.createElement("span");
      priority.textContent = `优先级: ${rule.priority ?? 0}`;
      const ruleMode = document.createElement("span");
      ruleMode.className = "rule-mode-label";
      const updateRuleMode = () => { ruleMode.textContent = `执行方式: ${actionModeLabel(rule.execution_mode)}`; };
      updateRuleMode(); ruleDescriptions.push(updateRuleMode);
      configHeading.appendChild(configTitle);
      configHeading.appendChild(priority);
      configHeading.appendChild(ruleMode);
      currentConfig.appendChild(configHeading);
      const actions = Array.isArray(rule.actions) ? rule.actions : [];
      if (actions.length) {
        const list = document.createElement("ol");
        list.className = "rule-current-actions";
        for (const [index, action] of actions.entries()) {
          const line = document.createElement("li");
          const number = document.createElement("span");
          number.className = "rule-action-number";
          number.textContent = String(index + 1);
          const description = document.createElement("span");
          line.appendChild(number);
          line.appendChild(description);
          const update = () => { description.textContent = describeRuleAction(action); };
          update(); ruleDescriptions.push(update);
          list.appendChild(line);
        }
        currentConfig.appendChild(list);
      } else {
        const empty = document.createElement("p");
        empty.textContent = "无处理动作";
        currentConfig.appendChild(empty);
      }
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "rule-edit";
      edit.textContent = "编辑";
      edit.disabled = saving;
      edit.setAttribute("aria-controls", "rule-form");
      edit.setAttribute("aria-expanded", "false");
      content.appendChild(meta);
      content.appendChild(text);
      content.appendChild(currentConfig);
      item.appendChild(content);
      const historyButton = document.createElement("button");
      historyButton.type = "button";
      historyButton.className = "rule-history-toggle";
      historyButton.textContent = "修改记录";
      historyButton.disabled = saving;
      historyButton.setAttribute("aria-expanded", "false");
      const historyPanel = document.createElement("div");
      historyPanel.className = "rule-history";
      historyPanel.hidden = true;
      let panelRevision = 0;
      const editDetail = {
        kind: "edit", panel: form,
        setActive(active, discard = false) {
          edit.setAttribute("aria-expanded", String(active));
          edit.textContent = active ? "收起" : "编辑";
          edit.title = active ? "收起并放弃未保存的修改" : "";
          item.classList?.toggle?.("is-editing", active);
          if (!active) {
            stopActionFollow();
            cancelActionDrag();
            el("panel-rules").style.paddingBottom = "";
            if (expandedRuleCard === item) expandedRuleCard = null;
            const ownsDraft = form.parentNode === item && editingScope === JSON.stringify(current) && el("rule").value === rule.rule_id;
            if (discard && ownsDraft) { clearPreview(); editingScope = null; suspendedRuleDraft = false; el("save-status").textContent = ""; }
            else if (ownsDraft) suspendedRuleDraft = true;
            updateNewRuleButton();
          }
        },
        open() {
          const resume = suspendedRuleDraft && editingScope === JSON.stringify(current) && el("rule").value === rule.rule_id && el("rule").readOnly;
          if (!resume) {
            clearPreview();
            el("rule-form-title").textContent = "编辑规则";
            el("save-status").textContent = "";
            setRuleIdLocked(rule.rule_id);
            editingScope = JSON.stringify(current);
            el("rule-group-picker").hidden = true;
            el("new-rule-enabled").hidden = true;
            el("version").value = String(rule.version);
            el("priority").value = String(rule.priority ?? 0);
            el("rule-execution-mode").value = ["auto", "confirm", "inherit"].includes(rule.execution_mode) ? rule.execution_mode : "inherit";
            el("text").value = rule.text;
            setActions(rule.actions || []);
            el("enabled").checked = rule.enabled;
            captureRuleBaseline();
          }
          suspendedRuleDraft = false;
          attachRuleEditor(item, edit);
          setPanelVisibility(form, true, {force: true});
          item.scrollIntoView({behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start"});
        },
      };
      const historyDetail = {
        kind: "history", panel: historyPanel,
        setActive(active) {
          historyButton.setAttribute("aria-expanded", String(active));
          if (!active) panelRevision += 1;
        },
        async open() {
          const requestRevision = ++panelRevision;
          const scopeRevision = historyRevision;
          historyPanel.textContent = "";
          const loading = document.createElement("p");
          loading.className = "history-loading is-loading";
          loading.textContent = "正在读取修改记录...";
          historyPanel.appendChild(loading);
          historyPanel.setAttribute("aria-busy", "true");
          setPanelVisibility(historyPanel, true, {force: true});
          const loadingFade = loadingFadeDelay(historyPanel);
          try {
            const history = await bridge.apiGet("rules/history", {...current, rule_id: rule.rule_id});
            await loadingFade;
            if (requestRevision !== panelRevision || scopeRevision !== historyRevision) return;
            updateVisiblePanel(historyPanel, () => {
              historyPanel.textContent = "";
              if (history.some((entry) => entry.version > rule.version)) { historyPanel.textContent = "规则已更新, 请刷新页面后查看修改记录."; return; }
              const older = history.slice().reverse();
              if (!older.length) { historyPanel.textContent = "暂无修改记录."; return; }
              const hint = document.createElement("p");
              hint.className = "history-hint";
              hint.textContent = "修改记录仅供查看, 判定使用当前配置.";
              historyPanel.appendChild(hint);
              for (const entry of older) {
                const section = document.createElement("section");
                section.className = "history-entry";
                const header = document.createElement("div");
                header.className = "history-entry-header";
                const heading = document.createElement("strong");
                heading.textContent = entry.version === history[0].version ? "创建规则" : "修改规则";
                const time = document.createElement("time");
                time.textContent = localTimeFor(entry.created_at);
                header.appendChild(heading);
                header.appendChild(time);
                const info = document.createElement("div");
                info.className = "history-entry-meta";
                for (const value of [`操作人: ${entry.modified_by || "-"}`, entry.enabled ? "已启用" : "已停用", `优先级: ${entry.priority ?? 0}`,
                  () => `执行方式: ${actionModeLabel(entry.execution_mode)}`]) {
                  const item = document.createElement("span");
                  if (typeof value === "function") { const update = () => { item.textContent = value(); }; update(); ruleDescriptions.push(update); }
                  else item.textContent = value;
                  info.appendChild(item);
                }
                const body = document.createElement("div");
                body.className = "history-entry-body";
                const textLabel = document.createElement("span");
                textLabel.className = "history-entry-label";
                textLabel.textContent = "规则内容";
                const text = document.createElement("p");
                text.className = "history-entry-text";
                text.textContent = entry.text;
                const actionLabel = document.createElement("span");
                actionLabel.className = "history-entry-label";
                actionLabel.textContent = "处理动作";
                const actions = document.createElement("ol");
                actions.className = "rule-current-actions history-entry-actions";
                if (Array.isArray(entry.actions) && entry.actions.length) {
                  for (const [index, action] of entry.actions.entries()) {
                    const line = document.createElement("li");
                    const number = document.createElement("span");
                    number.className = "rule-action-number";
                    number.textContent = String(index + 1);
                    const description = document.createElement("span");
                    const update = () => { description.textContent = describeRuleAction(action); };
                    update(); ruleDescriptions.push(update);
                    line.appendChild(number);
                    line.appendChild(description);
                    actions.appendChild(line);
                  }
                } else {
                  const empty = document.createElement("li");
                  empty.textContent = "未配置动作";
                  actions.appendChild(empty);
                }
                for (const child of [textLabel, text, actionLabel, actions]) body.appendChild(child);
                for (const child of [header, info, body]) section.appendChild(child);
                historyPanel.appendChild(section);
              }
            });
          } catch (error) {
            await loadingFade;
            if (requestRevision !== panelRevision || scopeRevision !== historyRevision) return;
            updateVisiblePanel(historyPanel, () => showError(historyPanel, error));
          }
          historyPanel.setAttribute("aria-busy", "false");
          const children = Array.from(historyPanel.children);
          if (children.length) children.forEach(fadeInContent); else fadeInContent(historyPanel);
        },
      };
      edit.addEventListener("click", () => selectRuleDetail(editDetail));
      historyButton.addEventListener("click", () => selectRuleDetail(historyDetail));
      item.appendChild(historyButton);
      item.appendChild(edit);
      item.appendChild(historyPanel);
      destination.appendChild(item);
      if ((!form.hidden || suspendedRuleDraft) && editingScope === JSON.stringify(current) && el("rule").readOnly && el("rule").value === rule.rule_id) {
        editorDestination = {item, edit, detail: editDetail};
      }
      }
    }
    container.textContent = "";
    if (nextContainer.children.length) {
      while (nextContainer.children.length) container.appendChild(nextContainer.children[0]);
    } else container.textContent = nextContainer.textContent;
    if (editorDestination) {
      if (suspendedRuleDraft) { form.hidden = true; editorDestination.item.appendChild(form); }
      else {
        attachRuleEditor(editorDestination.item, editorDestination.edit);
        ruleDetail = visibleRuleDetail = editorDestination.detail;
      }
    }
    if (anchorBefore !== null && !form.hidden && form.getClientRects?.().length) {
      const delta = form.getBoundingClientRect().top - anchorBefore;
      if (Math.abs(delta) > 1) window.scrollBy?.({top: delta, behavior: "instant"});
    }
    if (focused?.isConnected && !focused.disabled && document.activeElement !== focused) {
      focused.focus?.({preventScroll: true});
      if (selection) focused.setSelectionRange?.(...selection);
    }
    if (initialLoading) fadeInContent(container);
  } catch (error) {
    await loadingFade;
    if (requestRevision === rulesRevision) { parkRuleEditor(); showError(container, error); if (initialLoading) fadeInContent(container); }
  }
}
function selectCurrentGroup(remember = true) {
  stopActionFollow();
  cancelActionDrag();
  resetRuleDetail();
  parkRuleEditor();
  el("group-name-status").textContent = "";
  updateGroupNameControls();
  showGroupOverrides();
  renderGroupList();
  historyRevision += 1;
  clearPreview();
  if (remember && !el("rule-form").hidden) {
    el("save-status").textContent = allGroups() || editingScope === JSON.stringify(group())
      ? "草稿仍未保存." : "当前群已更改, 请返回原群后保存.";
  }
  outputRevision += 1;
  rulesRevision += 1;
  auditCursor = 0;
  auditScope = "";
  el("audit-next").disabled = true;
  el("output").textContent = "";
  el("current-rules").textContent = "";
  if (remember) el("rule-list-status").textContent = "";
  if (remember) rememberGroup();
  updateGroupMonitoring();
  if (!allGroups()) lookupMissingGroupName();
  renderAllGroupStatus();
  return loadCurrentRules();
}
el("group-select").addEventListener("change", () => {
  const item = knownGroups.find((entry) => groupKey(entry) === el("group-select").value);
  return item ? chooseGroup(item) : chooseGroup({platform_id: "", group_id: ""});
});
function renderAvailableGroups() {
  const select = el("available-group-select");
  const selected = select.value;
  const existing = new Set(knownGroups.map(groupKey));
  const items = availableGroups.filter((item) => !existing.has(groupKey(item)));
  const pendingName = "正在获取群名...";
  const displayName = (item) => item.name?.trim() || (availableGroupNamePending ? pendingName : "未命名群");
  const names = new Map();
  for (const item of items) {
    const name = displayName(item);
    if (!names.has(name)) names.set(name, []);
    names.get(name).push(groupKey(item));
  }
  select.textContent = "";
  addOption(select, "", availableGroupsLoading ? "正在读取群列表..." : items.length ? "请选择群" : "暂无可选群");
  for (const item of items) {
    const name = displayName(item);
    const duplicates = name === pendingName ? [groupKey(item)] : names.get(name).sort();
    addOption(select, groupKey(item), duplicates.length > 1 ? `${name} (${duplicates.indexOf(groupKey(item)) + 1})` : name);
  }
  select.value = items.some((item) => groupKey(item) === selected) ? selected : "";
  select.disabled = availableGroupsLoading || availableGroupSaving || !items.length;
  el("refresh-available-groups").disabled = availableGroupsLoading || availableGroupSaving;
  el("add-group").disabled = availableGroupsLoading || availableGroupSaving || !select.value;
}
async function loadAvailableGroups() {
  if (availableGroupSaving) return;
  const current = ++availableGroupsRevision;
  availableGroupsLoading = true;
  availableGroupNamePending = false;
  el("add-group-status").textContent = "正在读取群列表...";
  renderAvailableGroups();
  let result;
  try {
    result = await bridge.apiGet("available-groups");
    if (!Array.isArray(result?.groups)) throw new Error("invalid group list");
    if (current !== availableGroupsRevision) return;
    availableGroups = result.groups.filter((item) => typeof item?.platform_id === "string" &&
      typeof item?.group_id === "string" && typeof item?.name === "string");
    availableGroupsLoading = false;
    renderAvailableGroups();
  } catch {
    if (current !== availableGroupsRevision) return;
    availableGroupsLoading = false;
    availableGroups = [];
    renderAvailableGroups();
    el("add-group-status").textContent = "群列表读取失败, 请刷新重试.";
    return;
  }
  const remaining = () => availableGroups.filter((item) => !knownGroups.some((known) => groupKey(known) === groupKey(item)));
  const initial = remaining();
  const partial = result.history_available === false || result.truncated === true;
  const baseStatus = result.platforms_available === false
    ? "没有可用的 QQ 官方机器人, 请先连接机器人."
    : !initial.length
    ? partial ? "群列表不完整, 请刷新重试. 也可在目标群向机器人发送消息后刷新."
      : "暂无可选群. 请在目标群向机器人发送消息, 然后刷新."
    : partial ? "部分群列表暂不可用, 可刷新重试." : "请选择机器人收到过消息的群.";
  el("add-group-status").textContent = baseStatus;
  const unnamed = initial.filter((entry) => !entry.name);
  let failedNames = false;
  if (unnamed.length) {
    availableGroupNamePending = true;
    renderAvailableGroups();
    el("add-group-status").textContent = "正在获取群名...";
  }
  for (const item of unnamed) {
    if (current !== availableGroupsRevision) return;
    try {
      const response = await bridge.apiPost("available-group-name", {platform_id: item.platform_id, group_id: item.group_id});
      if (current !== availableGroupsRevision) return;
      if (typeof response?.name !== "string" || !response.name.trim()) throw new Error("name unavailable");
      item.name = response.name.trim();
      renderAvailableGroups();
    } catch {
      if (current !== availableGroupsRevision) return;
      failedNames = true;
    }
  }
  if (current !== availableGroupsRevision) return;
  availableGroupNamePending = false;
  renderAvailableGroups();
  el("add-group-status").textContent = failedNames && remaining().length
    ? partial ? "部分群列表或群名暂不可用, 可刷新重试." : "部分群名不可用, 添加后可设置群备注."
    : baseStatus;
}
el("add-group-panel").addEventListener("toggle", () => {
  if (el("add-group-panel").open) return loadAvailableGroups();
});
el("refresh-available-groups").addEventListener("click", loadAvailableGroups);
el("available-group-select").addEventListener("change", renderAvailableGroups);
el("add-group").addEventListener("click", async () => {
  const item = availableGroups.find((entry) => groupKey(entry) === el("available-group-select").value);
  if (!item || knownGroups.some((entry) => groupKey(entry) === groupKey(item))) return;
  const scope = {platform_id: item.platform_id, group_id: item.group_id};
  availableGroupSaving = true;
  renderAvailableGroups();
  try {
    const saved = await bridge.apiPost("group-register", scope);
    const existing = knownGroups.find((item) => groupKey(item) === groupKey(scope));
    if (existing) { Object.assign(existing, saved); delete existing.restored_only; }
    else knownGroups.push({...saved, rule_count: 0, last_activity: null});
    if (!groupsLoaded) {
      try {
        const all = await bridge.apiGet("groups");
        if (Array.isArray(all)) { knownGroups = all; groupsLoaded = true; groupsLoadFailed = false; }
        else groupsLoadFailed = true;
      } catch { groupsLoadFailed = true; }
    }
    updateGroupOptions();
    renderAvailableGroups();
    await chooseGroup(scope);
    if (openGuideGroupAfterAdd && activeTab === "groups") {
      openGuideGroupAfterAdd = false;
      groupRows.get(groupKey(scope))?.button.click();
      focusQuickStartTarget(el("monitor-group"));
    }
    if (!availableGroups.some((entry) => !knownGroups.some((known) => groupKey(known) === groupKey(entry)))) {
      el("add-group-status").textContent = "暂无可选群. 请在目标群向机器人发送消息, 然后刷新.";
    }
    showFeedback(groupsLoaded ? "群已添加." : "群已添加, 群列表不可用.", groupsLoaded ? "success" : "warning");
  } catch { showFeedback("无法添加群, 请重试.", "error"); }
  finally { availableGroupSaving = false; renderAvailableGroups(); }
});
el("refresh-group").addEventListener("click", () => {
  scheduleRefresh();
  resetRecordsView();
  return Promise.all([loadRecords(true), loadRecordsSummary()]);
});
el("new-rule").addEventListener("click", () => {
  if (detachedRuleDraft()) { closeRuleEditor(); return; }
  resetRuleDetail();
  parkRuleEditor();
  suspendedRuleDraft = false;
  clearPreview();
  el("rule-form-title").textContent = "新建规则";
  el("save-status").textContent = "";
  setRuleIdEditable();
  editingScope = JSON.stringify(group());
  el("rule-group-picker").hidden = !allGroups();
  el("rule-group").textContent = "";
  addOption(el("rule-group"), "", "请选择群");
  for (const item of knownGroups) addOption(el("rule-group"), groupKey(item), groupName(item));
  el("rule-group").value = "";
  el("new-rule-enabled").hidden = false;
  el("version").value = "0";
  el("priority").value = "0";
  el("rule-execution-mode").value = "inherit";
  el("text").value = "";
  setActions([]);
  el("enabled").checked = false;
  captureRuleBaseline();
  setPanelVisibility(el("rule-form"), true, {force: true});
  updateNewRuleButton();
  el("rule-form").scrollIntoView({behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start"});
});
el("rule-group").addEventListener("change", () => {
  const chosen = knownGroups.find((item) => groupKey(item) === el("rule-group").value);
  editingScope = JSON.stringify(chosen ? {platform_id: chosen.platform_id, group_id: chosen.group_id} : {platform_id: "", group_id: ""});
  clearPreview();
});
const settingKeys = ["action_execution_enabled", "monitoring_mode", "equal_priority_policy", "default_execution_mode", "default_action_mode", "message_retention_days", "audit_retention_days", "diagnostic_capture", "llm_reason_language", "context_messages", "llm_no_action_reason_enabled",
  "reply_quote", "reply_mention_sender", "protected_target_policy", "protected_target_template", "protected_target_quote",
  "llm_provider_id", "max_duration_seconds", "model_concurrency", "model_timeout_seconds",
  "global_rate_per_minute", "group_rate_per_minute", "model_failure_threshold", "model_cooldown_seconds",
  "queue_capacity_per_group", "ingress_capacity", "notification_interval_seconds",
  "image_judging_enabled", "image_understanding_mode", "image_provider_id", "image_caption_prompt",
  "image_max_count", "image_max_bytes_per_image", "image_max_total_bytes", "image_fetch_timeout_seconds"];
const numericSettings = new Set(["message_retention_days", "audit_retention_days", "context_messages", "max_duration_seconds", "model_concurrency", "model_timeout_seconds",
  "global_rate_per_minute", "group_rate_per_minute", "model_failure_threshold", "model_cooldown_seconds",
  "queue_capacity_per_group", "ingress_capacity", "notification_interval_seconds",
  "image_max_count", "image_max_bytes_per_image", "image_max_total_bytes", "image_fetch_timeout_seconds"]);
const booleanSettings = new Set(["action_execution_enabled", "protected_target_quote", "llm_no_action_reason_enabled",
  "reply_quote", "reply_mention_sender", "image_judging_enabled", "diagnostic_capture"]);
const byteSettings = new Set(["image_max_bytes_per_image", "image_max_total_bytes"]);
const MIB = 1048576;
let modelChoiceEdited = false;
const chatActionKeys = ["mute", "recall", "reply"];
const partialChatActions = {global: [], group: []};
const chatDetailKeys = ["reason", "target"];
const chatQueryKeys = ["status", "rules", "actions", ...chatDetailKeys];
const chatQueryField = (scope, item) => el(`${scope}-chat-query-${item.replace("_", "-")}`);
const defaultGroupChatItems = ["status", ...chatActionKeys];
const groupDraftFields = ["group-model-backend", "group-model", "group-execution", "group-reason-language-mode", "group-reason-language",
  "group-context-mode", "group-context-messages",
  "group-protected-policy", "group-protected-quote", "group-protected-template",
  "group-image-enabled", "group-image-model"];
const settingsBaselines = new WeakMap();
const groupSectionBaselines = new WeakMap();
let ruleBaseline = null;
function settingsSections() {
  return Array.from(document.querySelectorAll?.("#panel-settings .settings-section") || []);
}
function settingsFieldIssues() {
  const issues = new Map();
  const note = (field, message) => { if (field && !issues.has(field)) issues.set(field, message); };
  const invalidRecipient = (value) => [...value].length <= 512 && /^[^:\s]+:FriendMessage:\S.*$/u.test(value) &&
    !/[\u0000-\u001f\u007f]/u.test(value);
  for (const key of numericSettings) {
    const field = el(`setting-${key}`);
    if (!field) continue;
    const raw = String(field.value ?? "").trim();
    if (!raw) note(field, "数值不能为空");
    else if (!Number.isSafeInteger(Number(raw))) note(field, "数值必须为整数");
    else if (field.validity?.rangeUnderflow || field.validity?.rangeOverflow) note(field, "超出允许范围");
  }
  const single = el("setting-image_max_bytes_per_image");
  const total = el("setting-image_max_total_bytes");
  if (!issues.has(single) && !issues.has(total) && Number(total.value) < Number(single.value)) {
    note(total, "不能小于单张图片上限");
  }
  if (el("setting-image_judging_enabled").checked && !el("setting-image_provider_id").value) {
    note(el("setting-image_provider_id"), "开启图片判定后必须选择图片模型");
  }
  const targets = (el("setting-notification_targets").value ?? "").split(/\r?\n/)
    .map((value) => value.trim()).filter(Boolean);
  if (targets.length > maxNotificationTargets || !targets.every(invalidRecipient)) {
    note(el("setting-notification_targets"), "最多可填写 20 个有效的私聊会话标识");
  }
  const interval = el("setting-notification_interval_seconds");
  if (!issues.has(interval)) {
    if (targets.length && Number(interval.value) <= 0) note(interval, "已选择接收人时须大于 0");
    if (!targets.length && Number(interval.value) !== 0) note(interval, "未设置接收人时须为 0");
  }
  const template = el("setting-protected_target_template");
  if (formatNoticeExample(template.value) === null) {
    note(template, "变量只支持 {rule_id}, {sender_id} 和 {action}");
  } else if (el("setting-protected_target_policy").value === "group_message" && !String(template.value ?? "").trim()) {
    note(template, "在群里发言时请填写默认发言内容");
  }
  return issues;
}
function updateSettingsSaveState() {
  let dirty = 0;
  for (const section of settingsSections()) {
    const baseline = settingsBaselines.get(section);
    const changed = baseline !== undefined && readFormState(section) !== baseline;
    setClass(section, "has-unsaved-changes", changed);
    if (changed) dirty += 1;
  }
  const issues = settingsFieldIssues();
  for (const field of Array.from(document.querySelectorAll?.("#panel-settings .is-invalid") || [])) {
    if (!issues.has(field)) markFieldInvalid(field, false);
  }
  for (const [field, message] of issues) markFieldInvalid(field, true, message);
  paintSaveState(el("settings-save-state"), {dirty: dirty > 0, invalid: issues.size});
}
function resetSettingsBaseline() {
  for (const section of settingsSections()) settingsBaselines.set(section, readFormState(section));
  updateSettingsSaveState();
}
function groupSections() {
  return Array.from(document.querySelectorAll?.("#group-detail .config-subsection") || []);
}
function captureGroupBaseline() {
  for (const section of groupSections()) groupSectionBaselines.set(section, readFormState(section));
}
function groupFieldIssues() {
  const issues = new Map();
  const note = (field, message) => { if (field && !issues.has(field)) issues.set(field, message); };
  if (el("group-context-mode").value === "custom") {
    const context = el("group-context-messages");
    const raw = String(context.value ?? "").trim();
    if (!raw || !Number.isInteger(Number(raw)) || Number(raw) < 0 || Number(raw) > 100) {
      note(context, "须为 0 到 100 的整数");
    }
  }
  if (el("group-model-backend").value === "llm" && !String(el("group-model").value ?? "").trim()) {
    note(el("group-model"), "请填写本群模型名称");
  }
  const imageModel = String(el("group-image-model").value ?? "").trim() || currentSettings?.image_provider_id || "";
  if (el("group-image-enabled").value === "true" && !imageModel) {
    note(el("group-image-model"), "请选择本群图片模型或关闭本群图片判定");
  }
  if (el("group-template-override").checked) {
    const template = el("group-protected-template");
    const policy = el("group-protected-policy").value || currentSettings?.protected_target_policy || "exempt";
    if (formatNoticeExample(template.value) === null) {
      note(template, "发言内容的花括号或变量名称无效, 请使用列出的变量");
    } else if (policy === "group_message" && !String(template.value ?? "").trim()) {
      note(template, "在群里发言时请填写本群发言内容");
    }
  }
  return issues;
}
function updateGroupSaveState() {
  let dirty = 0;
  for (const section of groupSections()) {
    const baseline = groupSectionBaselines.get(section);
    const changed = baseline !== undefined && readFormState(section) !== baseline;
    setClass(section, "has-unsaved-changes", changed);
    if (changed) dirty += 1;
  }
  const issues = groupFieldIssues();
  for (const field of Array.from(document.querySelectorAll?.("#group-detail .is-invalid") || [])) {
    if (!issues.has(field)) markFieldInvalid(field, false);
  }
  for (const [field, message] of issues) markFieldInvalid(field, true, message);
  setClass(el("group-detail-panel"), "has-unsaved-changes", dirty > 0);
  paintSaveState(el("group-save-state"), {dirty: dirty > 0, invalid: issues.size});
}
function captureRuleBaseline() {
  ruleBaseline = readFormState(el("rule-form"));
  updateRuleSaveState();
}
function ruleFieldIssues() {
  const issues = new Map();
  const note = (field, message) => { if (field && !issues.has(field)) issues.set(field, message); };
  if (!el("rule").readOnly && !String(el("rule").value ?? "").trim()) note(el("rule"), "请填写规则标识");
  if (!String(el("text").value ?? "").trim()) note(el("text"), "请填写自然语言规则");
  const priority = String(el("priority").value ?? "").trim();
  if (!priority || !Number.isInteger(Number(priority))) note(el("priority"), "优先级必须是 32 位整数");
  return issues;
}
function updateRuleSaveState() {
  const form = el("rule-form");
  const dirty = ruleBaseline !== null && readFormState(form) !== ruleBaseline;
  const issues = ruleFieldIssues();
  for (const field of Array.from(form.querySelectorAll?.(".is-invalid") || [])) {
    if (!issues.has(field)) markFieldInvalid(field, false);
  }
  for (const [field, message] of issues) markFieldInvalid(field, true, message);
  setClass(form, "has-unsaved-changes", dirty && !form.hidden);
  paintSaveState(el("rule-save-state"), {dirty, invalid: issues.size});
}
function readChatQueryItems(scope) {
  return chatQueryKeys.flatMap(item => {
    const field = chatQueryField(scope, item);
    if (field.indeterminate) return item === "actions" ? partialChatActions[scope] : ["mute_target"];
    if (!field.checked) return [];
    return item === "actions" ? chatActionKeys : [item];
  });
}
function sameChatQueryItems(first, second) {
  return first.length === second.length && first.every(item => second.includes(item));
}
function updateChatQueryDependency(scope, readOnly = false) {
  const actions = chatQueryField(scope, "actions");
  const hasAction = actions.checked || actions.indeterminate;
  for (const item of chatDetailKeys) {
    const input = chatQueryField(scope, item);
    input.disabled = readOnly || !hasAction;
    if (!hasAction) input.checked = input.indeterminate = false;
  }
  el(`${scope}-chat-partial`).hidden = !actions.indeterminate;
  el(`${scope}-chat-mute-only`).hidden = !chatQueryField(scope, "target").indeterminate;
}
function showChatQueryItems(scope, items, readOnly = false) {
  for (const item of chatQueryKeys) {
    const input = chatQueryField(scope, item);
    input.checked = items.includes(item);
    input.disabled = readOnly;
  }
  const enabled = chatActionKeys.filter(key => items.includes(key));
  const actions = chatQueryField(scope, "actions");
  actions.checked = enabled.length === chatActionKeys.length;
  actions.indeterminate = enabled.length > 0 && !actions.checked;
  partialChatActions[scope] = enabled;
  const names = {mute: "禁言", recall: "撤回", reply: "规则发言"};
  el(`${scope}-chat-partial`).textContent = `当前仅公开${enabled.map(key => names[key]).join(", ")}. 勾选后公开全部动作.`;
  chatQueryField(scope, "target").indeterminate = items.includes("mute_target");
  updateChatQueryDependency(scope, readOnly);
}
function savedGroupChatItems(scope) {
  const overrides = currentSettings?.group_overrides?.[`${scope.platform_id}/${scope.group_id}`] || {};
  return overrides.chat_query_items ?? [
    ...defaultGroupChatItems, ...(overrides.chat_show_rules === true ? ["rules"] : []),
    ...(overrides.chat_show_mute_target === true ? ["mute_target"] : []),
  ];
}
function groupChatInherits(scope) {
  return currentSettings?.group_overrides?.[`${scope.platform_id}/${scope.group_id}`]?.chat_query_inherit !== false;
}
function showGroupChatQuery(scope, draft) {
  const ready = Array.isArray(currentSettings?.chat_query_items);
  const savedInherit = groupChatInherits(scope);
  const inherit = draft?.chatQueryInherit ?? savedInherit;
  const toggle = el("group-chat-inherit");
  toggle.disabled = !ready;
  toggle.checked = !ready || inherit;
  showChatQueryItems("group", draft?.chatQueryItems ?? savedGroupChatItems(scope), toggle.checked);
  const source = `当前按${savedInherit ? "全局" : "本群"}清单回答.`;
  const pending = inherit !== savedInherit ? ` 保存后改用${inherit ? "全局" : "本群"}清单.` : "";
  const local = inherit ? " 下方保留本群勾选项, 关闭开关后可编辑."
    : pending ? "" : " 修改后请保存群配置.";
  el("group-chat-source").textContent = ready ? source + pending + local : "问答设置暂不可用.";
  el("group-chat-open-global").hidden = !ready || !toggle.checked;
}
function rememberGroupDraft(chatChanges = {}) {
  const scope = group();
  if (!currentSettings || !scope.platform_id || !scope.group_id) return;
  const values = Object.fromEntries(groupDraftFields.map((id) => [id, el(id).value]));
  const key = groupKey(scope);
  groupDrafts.set(key, {...groupDrafts.get(key), ...values, customTemplate: el("group-template-override").checked,
    templateInitialized: groupTemplateDraftInitialized, reasonInitialized: groupReasonDraftInitialized,
    ...chatChanges});
  updateGroupSaveState();
}
function postSettings(endpoint, data) {
  const request = settingsSaveQueue.then(() => bridge.apiPost(endpoint, data));
  settingsSaveQueue = request.then(() => {}, () => {});
  return request;
}
function updateGroupMonitoring() {
  const scope = group();
  const toggle = el("monitor-group");
  updateNewRuleButton();
  toggle.disabled = !currentSettings || !scope.platform_id || !scope.group_id;
  if (toggle.disabled) { toggle.checked = false; el("group-monitor-help").textContent = ""; return; }
  toggle.checked = groupMonitoring(scope) === true;
  el("group-monitor-help").textContent = groupMonitoringState(scope)[0];
}
function updateGroupModelFields(animate = false) {
  const backend = el("group-model-backend").value;
  setPanelVisibility(el("group-model-label"), !!backend, {animate});
  el("group-model-name-help").textContent = backend === "llm" ? "填写 AstrBot 中已配置的模型提供商标识." : "";
  el("group-model-options").textContent = "";
  if (backend === "llm") for (const provider of availableProviders) addOption(el("group-model-options"), provider, provider);
}
function imageProviderLabel(item) {
  if (item.image_capability === "image") return `${item.id} (声明支持图片)`;
  if (item.image_capability === "no_image") return `${item.id} (声明不支持图片)`;
  if (item.image_capability === "unavailable") return `${item.id} (能力未知)`;
  return `${item.id} (未声明能力)`;
}
function imageCapabilityHint(model) {
  if (!model) return "开启图片判定前需要选择图片模型.";
  const info = availableImageProviders.find((item) => item.id === model);
  if (!info) return "该模型不在 AstrBot 的模型列表中, 无法确认图片能力.";
  if (info.image_capability === "unavailable") return "已读取到该模型, 但当前无法读取图片能力声明.";
  if (info.image_capability === "image") {
    return info.tool_capability === "tool_use"
      ? "该模型声明支持图片和工具调用."
      : "该模型声明支持图片, 但未声明工具调用; 直接读图判定可能失败, 建议使用先描述再判定.";
  }
  if (info.image_capability === "no_image") return "该模型声明不支持图片输入, 图片处理会失败.";
  return "该模型未声明模型能力, 无法确认是否支持图片.";
}
function updateImageProviderHints() {
  const model = el("setting-image_provider_id").value;
  let text = imageCapabilityHint(model);
  if (!model && frameworkCaptionProvider) text += ` AstrBot 已配置图片转述模型: ${frameworkCaptionProvider}.`;
  el("image-provider-help").textContent = text;
  setPanelVisibility(el("setting-image-caption-label"),
    el("setting-image_understanding_mode").value === "caption");
}
function imageInheritLabel() {
  const model = currentSettings?.image_provider_id || "";
  return `跟随全局(${model || "未选择"})`;
}
function updateGroupImageFields(animate = false) {
  const enabled = el("group-image-enabled").value || String(currentSettings?.image_judging_enabled === true);
  setPanelVisibility(el("group-image-model-label"), enabled === "true", {animate});
  const inherit = el("group-image-model").querySelector?.('option[value=""]');
  if (inherit) inherit.textContent = imageInheritLabel();
  const model = el("group-image-model").value || currentSettings?.image_provider_id || "";
  el("group-image-model-help").textContent = imageCapabilityHint(model);
}
function fillImageModelSelect(id, firstLabel, current) {
  const select = el(id);
  select.textContent = "";
  addOption(select, "", firstLabel);
  for (const item of availableImageProviders) addOption(select, item.id, imageProviderLabel(item));
  if (current && !availableImageProviders.some((item) => item.id === current)) {
    addOption(select, current, `${current} (不在模型列表)`);
  }
  select.value = current || "";
}
function renderImageProviderOptions() {
  fillImageModelSelect("setting-image_provider_id", "未选择",
    el("setting-image_provider_id").value || currentSettings?.image_provider_id || "");
  fillImageModelSelect("group-image-model", imageInheritLabel(), el("group-image-model").value);
  updateImageProviderHints();
  updateGroupImageFields();
}
function formatNoticeExample(template) {
  if (typeof template !== "string") return null;
  const values = {rule_id: "rule-1", sender_id: "member-1", action: "mute"};
  let result = "";
  for (let i = 0; i < template.length; i++) {
    const char = template[i];
    if (char === "{") {
      if (template[i + 1] === "{") { result += "{"; i++; continue; }
      const end = template.indexOf("}", i + 1);
      if (end < 0) return null;
      const rawField = template.slice(i + 1, end);
      const field = rawField.endsWith(":") ? rawField.slice(0, -1) : rawField;
      if (!Object.hasOwn(values, field)) return null;
      result += values[field];
      i = end;
    } else if (char === "}") {
      if (template[i + 1] !== "}") return null;
      result += "}";
      i++;
    } else result += char;
  }
  return result;
}
function renderNoticeExample(target, template) {
  const example = formatNoticeExample(template);
  el(target).textContent = !template?.trim() ? "尚未填写发言内容." : example === null
    ? "无法生成示例, 请检查花括号和变量名称." : example;
}
function updateGroupSettingsHints(animate = false) {
  const settings = currentSettings;
  if (!settings) return;
  const inheritedPolicy = settings.protected_target_policy === "group_message" ? "在群里发言" : "不发言";
  const inheritedQuote = settings.protected_target_quote === true ? "引用" : "不引用";
  const model = settings.decision_backend === "llm" ? settings.llm_provider_id || "未选择模型" : "未选择模型";
  const groupExecution = settings.default_execution_mode === "record" ? "只记录" : settings.default_execution_mode === "execute" ? "允许执行" : "不可用";
  el("group-model-inherit").textContent = `全局(${model})`;
  el("group-reason-language-inherit").textContent = `全局(${settings.llm_reason_language?.trim() || "自动选择"})`;
  setPanelVisibility(el("group-reason-language-label"), el("group-reason-language-mode").value === "custom", {animate});
  const inheritedContext = Number(settings.context_messages ?? 0);
  el("group-context-inherit").textContent = `全局(${inheritedContext ? `${inheritedContext} 条` : "关闭"})`;
  setPanelVisibility(el("group-context-label"), el("group-context-mode").value === "custom", {animate});
  const inheritedImage = settings.image_judging_enabled === true
    ? `已启用(${settings.image_provider_id || "未选择图片模型"})` : "未启用";
  el("group-image-inherit").textContent = `全局(${inheritedImage})`;
  updateGroupImageFields(animate);
  el("group-execution-inherit").textContent = `全局(${groupExecution})`;
  el("group-policy-inherit").textContent = `全局(${inheritedPolicy})`;
  el("group-quote-inherit").textContent = `全局(${inheritedQuote})`;
  const execution = el("group-execution").value || settings.default_execution_mode;
  let reason = "";
  if (execution === "record") reason = "按当前选择保存后, 本群只记录, 不执行规则动作.";
  else if (settings.action_execution_enabled !== true) reason = "全局真实执行未开启, 本群选择允许执行后仍只记录.";
  else if (groupMonitoring(group()) === false) reason = "本群监控未开启, 当前不会判定消息.";
  else if (!runtimeStatus) reason = "无法读取运行状态, 请查看运行状态.";
  else if (runtimeStatus.monitoring !== "dry_run") reason = "监控未启动, 请查看运行状态.";
  else if (runtimeStatus?.action_execution_available === false) reason = "真实执行当前不可用, 请查看运行状态.";
  el("group-execution-state").textContent = reason || "允许执行时, 按各规则的自动或人工确认设置处理.";
  const policy = el("group-protected-policy").value || settings.protected_target_policy || "exempt";
  el("group-protected-state").textContent = policy === "group_message"
    ? `满足上方条件时, 使用下方的发言内容和引用设置.${reason ? ` ${reason}` : ""}`
    : "选择不发言时不会在群里发言. 下方内容和引用设置只在选择在群里发言时使用.";
  const template = el("group-template-override").checked ? el("group-protected-template").value : settings.protected_target_template;
  setPanelVisibility(el("group-template-label"), el("group-template-override").checked, {animate});
  el("group-template-source").textContent = el("group-template-override").checked
    ? "群里发言使用下方本群内容, 不改变全局默认."
    : "群里发言使用设置中的全局默认内容.";
  renderNoticeExample("group-template-preview", template || "");
}
function showGroupOverrides() {
  const scope = group();
  const settings = currentSettings;
  const overrides = currentSettings?.group_overrides?.[`${scope.platform_id}/${scope.group_id}`] || {};
  const draft = groupDrafts.get(groupKey(scope));
  const model = settings?.decision_backend === "llm" ? settings.llm_provider_id : "";
  const execution = settings?.default_execution_mode === "record" ? "只记录" : "允许执行";
  el("group-defaults").textContent = settings ? `全局默认: ${model || "未选择模型"} / ${execution}` : "全局设置不可用.";
  el("group-settings-save").disabled = groupSettingsSaving || !settings || !scope.platform_id || !scope.group_id;
  el("group-model-backend").value = overrides.model?.backend || "";
  el("group-model").value = overrides.model?.model || "";
  const hasContext = Object.hasOwn(overrides, "context_messages");
  el("group-context-mode").value = hasContext ? "custom" : "";
  el("group-context-messages").value = String(hasContext ? overrides.context_messages : settings?.context_messages ?? 0);
  showGroupChatQuery(scope, null);
  el("group-image-enabled").value = Object.hasOwn(overrides, "image_enabled") ? String(overrides.image_enabled) : "";
  el("group-image-model").value = overrides.image_model?.model || "";
  groupReasonDraftInitialized = Object.hasOwn(overrides, "llm_reason_language");
  el("group-reason-language-mode").value = groupReasonDraftInitialized ? "custom" : "";
  el("group-reason-language").value = groupReasonDraftInitialized ? overrides.llm_reason_language : "";
  el("group-execution").value = overrides.execution_mode || "";
  el("group-protected-policy").value = overrides.protected_policy || "";
  el("group-protected-quote").value = Object.hasOwn(overrides, "protected_quote") ? String(overrides.protected_quote) : "";
  groupTemplateDraftInitialized = Object.hasOwn(overrides, "protected_template");
  el("group-template-override").checked = groupTemplateDraftInitialized;
  el("group-protected-template").value = overrides.protected_template || "";
  captureGroupBaseline();
  if (draft && Object.hasOwn(draft, "customTemplate")) {
    for (const id of groupDraftFields) el(id).value = draft[id];
    el("group-template-override").checked = draft.customTemplate;
    groupTemplateDraftInitialized = draft.templateInitialized;
    groupReasonDraftInitialized = draft.reasonInitialized;
  }
  showGroupChatQuery(scope, draft);
  el("group-settings-status").textContent = draft
    ? el("group-chat-inherit").checked && !Object.hasOwn(draft, "customTemplate") ? "本群问答草稿已保留." : ""
    : "";
  updateGroupModelFields();
  updateGroupSettingsHints();
  updateGroupSaveState();
}
const canShareCount = (rule) => rule?.actions?.some((action) => action.type === "mute" && action.duration_mode === "cumulative");
function sharedCountButton(text, handle) {
  const button = recordElement("button", "secondary", text);
  button.type = "button";
  button.addEventListener("click", handle);
  return button;
}
function countGroupsFor(settings, scope) {
  const overrides = settings?.group_overrides?.[`${scope.platform_id}/${scope.group_id}`] || {};
  const legacy = overrides.shared_violation_rules || [];
  return (overrides.shared_violation_groups || (legacy.length > 1 ? [{rule_ids: legacy}] : []))
    .map((item) => ({name: item.name || "", rule_ids: [...item.rule_ids].sort()}));
}
function sharedCountControl() {
  const section = recordElement("section", "shared-count-config");
  section.setAttribute("aria-label", "共享计数");
  const header = recordElement("div", "shared-count-heading");
  const summary = recordElement("div", "shared-count-summary");
  const editor = recordElement("div", "shared-count-editor");
  editor.hidden = true;
  let scope, ruleId, savedRule, cumulative;
  let baseline = [];
  let revision = 0;
  let busy = false;
  const toggle = sharedCountButton("编辑共享", () => editor.hidden ? open() : close());
  toggle.setAttribute("aria-expanded", "false");
  header.appendChild(recordElement("strong", "", "共享计数"));
  header.appendChild(toggle);
  for (const child of [header, summary, editor]) section.appendChild(child);
  function showSummary() {
    summary.textContent = "";
    const item = baseline.find((group) => group.rule_ids.includes(ruleId));
    if (!item) {
      const message = !cumulative ? "选择按违规次数累计后可配置共享计数." :
        !savedRule ? "先保存这条规则, 再设置共享计数." :
        currentSettings ? "单独计数" : "共享状态待读取";
      summary.appendChild(recordElement("p", "field-help", message));
      return;
    }
    if (item.name) summary.appendChild(recordElement("strong", "", item.name));
    summary.appendChild(recordElement("p", "field-help", cumulative ? `${item.rule_ids.length} 条规则同组` :
      "已保留分组, 选择按违规次数累计后生效."));
    summary.appendChild(memberList(item.rule_ids));
  }
  function memberList(ids, draggableRule) {
    const list = recordElement("ul", "shared-count-members");
    for (const id of ids) {
      const item = recordElement("li", id === ruleId ? "shared-count-current" : "", id === ruleId ? `${id} (当前)` : id);
      if (draggableRule) draggableRule(item, id);
      list.appendChild(item);
    }
    return list;
  }
  function close(restoreFocus = true) {
    revision += 1;
    editor.hidden = true;
    editor.textContent = "";
    toggle.textContent = "编辑共享";
    toggle.setAttribute("aria-expanded", "false");
    summary.hidden = false;
    if (restoreFocus && !section.hidden && !toggle.disabled) toggle.focus?.();
  }
  async function open() {
    const request = ++revision;
    toggle.textContent = "收起";
    toggle.setAttribute("aria-expanded", "true");
    editor.hidden = false;
    const loading = recordElement("p", "field-help", "正在读取共享计数...");
    loading.setAttribute("role", "status");
    editor.textContent = "";
    editor.appendChild(loading);
    try {
      const [rules, settings] = await Promise.all([bridge.apiGet("rules", scope), bridge.apiGet("settings")]);
      if (request !== revision) return;
      if (!Array.isArray(rules) || !settings || typeof settings.group_overrides !== "object") throw new Error("invalid data");
      baseline = countGroupsFor(settings, scope);
      showSummary();
      if (!rules.some((rule) => rule.rule_id === ruleId && canShareCount(rule))) {
        editor.textContent = "请先保存此规则的累计禁言动作.";
        return;
      }
      drawEditor(rules);
    } catch {
      if (request !== revision) return;
      editor.textContent = "";
      editor.appendChild(sharedCountButton("读取失败, 重试", open));
    }
  }
  function drawEditor(rules) {
    editor.textContent = "";
    summary.hidden = true;
    let groups = baseline.map((item) => ({name: item.name, rule_ids: [...item.rule_ids]}));
    const available = new Map(rules.filter(canShareCount).map((rule) => [rule.rule_id, rule]));
    const initialTarget = {name: "", rule_ids: [ruleId]};
    const newTarget = {name: "", rule_ids: []};
    const owner = (id) => groups.find((item) => item.rule_ids.includes(id));
    const defaultTarget = () => owner(ruleId) || (groups.length < 50 ? initialTarget : groups[0]) || null;
    let active = defaultTarget();
    let renameTarget = null;
    let previous = null;
    let released = new Set();
    let dragged = null;
    const selected = new Set();
    const board = recordElement("div", "shared-count-board");
    const searchLabel = recordElement("label", "", "搜索规则");
    const search = recordElement("input", "");
    search.type = "search";
    search.placeholder = "规则标识或内容";
    searchLabel.appendChild(search);
    const picker = recordElement("div", "shared-count-picker");
    const status = recordElement("p", "field-help");
    status.setAttribute("role", "status");
    const impact = recordElement("p", "field-help shared-count-impact");
    const selection = recordElement("p", "field-help");
    const targetInfo = recordElement("p", "shared-count-destination");
    const draftState = recordElement("p", "field-help");
    const groupTools = recordElement("div", "shared-count-group-tools");
    const selectionBar = recordElement("div", "shared-count-selection");
    const controls = recordElement("div", "shared-count-editor-actions");
    const newGroup = sharedCountButton("新建组", () => {
      active = active === newTarget ? defaultTarget() : newTarget;
      renameTarget = null;
      drawBoard();
    });
    const add = sharedCountButton("移入目标组", () => { move([...selected], active); focusSearch(); });
    const ungroup = sharedCountButton("改为单独计数", () => { move([...selected], null); focusSearch(); });
    const clearSelection = sharedCountButton("清除勾选", () => {
      selected.clear();
      drawPicker();
      focusSearch();
    });
    const undo = sharedCountButton("撤回上一步", () => {
      if (!previous || busy) return;
      groups = previous.groups.map(({item, ids}) => { item.rule_ids = ids; return item; });
      released = previous.released;
      active = previous.active;
      renameTarget = null;
      previous = null;
      status.textContent = "已撤回上一步分组操作.";
      drawBoard();
      focusSearch();
    });
    const save = sharedCountButton("保存分组", persist);
    save.className = "primary";
    const cancel = sharedCountButton("取消", () => close());
    const identify = (item) => item.name.trim() || (item.rule_ids.length > 3
      ? `${item.rule_ids.slice(0, 3).join(" / ")} 等 ${item.rule_ids.length} 条规则`
      : item.rule_ids.join(" / ")) || "待添加规则";
    const normalized = () => groups.map((item) => ({name: item.name.trim(), rule_ids: [...item.rule_ids].sort()}));
    const focusSearch = () => search.focus?.({preventScroll: true});
    const isNewTarget = (item) => item === initialTarget || item === newTarget;
    const targetName = (item) => item === initialTarget ? "与当前规则成组" : item === newTarget ? "新建共享组" : identify(item);
    function rememberMove() {
      previous = {groups: groups.map((item) => ({item, ids: [...item.rule_ids]})), released: new Set(released), active};
    }
    function refreshButtons() {
      const incomplete = groups.find((item) => item.rule_ids.length < 2);
      const dirty = JSON.stringify(normalized()) !== JSON.stringify(baseline);
      newGroup.disabled = busy || (active !== newTarget && (available.size < 2 || groups.length >= 50 || !!incomplete));
      newGroup.textContent = active === newTarget ? "取消新组" : "新建组";
      const movable = [...selected].filter((id) => available.has(id) && !active?.rule_ids.includes(id)).length;
      const canAdd = !!active && movable > 0 && (active !== newTarget || movable >= 2);
      const removable = [...selected].filter(owner).length;
      add.disabled = busy || !canAdd;
      ungroup.disabled = busy || !removable;
      add.textContent = active === newTarget ? "用所选规则成组" :
        active === initialTarget ? "与当前规则成组" : `移入目标组${canAdd ? ` (${movable})` : ""}`;
      ungroup.textContent = removable ? `改为单独计数 (${removable})` : "改为单独计数";
      targetInfo.textContent = active ? `移动目标: ${targetName(active)}` : "请选择移动目标";
      selection.textContent = available.size < 2 ? "至少需要两条使用累计禁言的规则才能成组." :
        selected.size ? `已选 ${selected.size} 条${active === newTarget && movable < 2
          ? ", 至少勾选两条累计规则" : ""}` : "勾选规则后可批量移动";
      clearSelection.hidden = !selected.size;
      clearSelection.disabled = busy;
      undo.hidden = !previous;
      undo.disabled = busy;
      save.disabled = busy || !!incomplete || !dirty;
      save.textContent = busy ? "正在保存..." : "保存分组";
      draftState.textContent = incomplete ? "新组还缺一条规则, 可继续拖入或撤回上一步." :
        dirty ? "分组有未保存的修改" : "分组与规则正文分开保存";
      toggle.textContent = dirty ? "放弃修改" : "收起";
      const leftovers = [...released].filter((id) => !owner(id) && baseline.some((item) => item.rule_ids.includes(id))).sort();
      impact.textContent = leftovers.length ? `保存后将单独计数: ${leftovers.join(" / ")}.` : "";
      cancel.disabled = busy;
      toggle.disabled = busy || !savedRule || !cumulative;
      search.disabled = busy;
    }
    function move(ids, target) {
      if (busy) return;
      const moving = ids.filter((id) => target ? available.has(id) && !target.rule_ids.includes(id) : owner(id));
      if (!moving.length) return;
      rememberMove();
      if (isNewTarget(target)) target = {name: "", rule_ids: [...target.rule_ids]};
      let dissolved = 0;
      groups = groups.filter((item) => {
        if (item === target) return true;
        const kept = item.rule_ids.filter((id) => !moving.includes(id));
        if (kept.length === item.rule_ids.length) return true;
        if (kept.length < 2) {
          if (item.rule_ids.length >= 2) { dissolved += 1; kept.forEach((id) => released.add(id)); }
          return false;
        }
        item.rule_ids = kept;
        return true;
      });
      if (target) {
        target.rule_ids = [...target.rule_ids, ...moving].sort();
        if (!groups.includes(target)) groups.push(target);
      } else moving.forEach((id) => released.add(id));
      active = target || (groups.includes(active) ? active : defaultTarget());
      if (!groups.includes(renameTarget)) renameTarget = null;
      for (const id of ids) selected.delete(id);
      status.textContent = `${moving.length} 条规则${target ? "已移入草稿分组" : "已改为单独计数"}.${
        dissolved ? ` 有 ${dissolved} 个原组不足两条规则, 已在草稿中解散.` : ""}`;
      drawBoard();
    }
    function draggableRule(element, id) {
      if (!available.has(id)) return;
      element.draggable = true;
      element.addEventListener("dragstart", (event) => {
        if (busy || !event.dataTransfer) { event.preventDefault(); return; }
        dragged = id;
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", id);
      });
      element.addEventListener("dragend", () => {
        dragged = null;
        for (const slot of board.querySelectorAll(".shared-count-drop-active")) slot.classList.remove("shared-count-drop-active");
      });
    }
    function dropZone(element, target) {
      const valid = () => !busy && dragged !== null &&
        (target ? available.has(dragged) && !target.rule_ids.includes(dragged) : !!owner(dragged));
      element.addEventListener("dragover", (event) => {
        if (!valid()) return;
        event.preventDefault();
        if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
        element.classList.add("shared-count-drop-active");
      });
      element.addEventListener("dragleave", (event) => {
        if (!element.contains(event.relatedTarget)) element.classList.remove("shared-count-drop-active");
      });
      element.addEventListener("drop", (event) => {
        if (!valid()) return;
        event.preventDefault();
        const id = dragged;
        dragged = null;
        move([id], target);
      });
    }
    function drawPicker(resetScroll = false) {
      const scroll = resetScroll ? 0 : picker.scrollTop;
      picker.textContent = "";
      const query = search.value.trim().toLowerCase();
      const options = new Map(available);
      for (const group of groups) for (const id of group.rule_ids) if (!options.has(id)) options.set(id, null);
      for (const [id, rule] of options) {
        if (query && !`${id} ${rule?.text || ""}`.toLowerCase().includes(query)) continue;
        const label = recordElement("label", "shared-count-option");
        const input = recordElement("input", "");
        input.type = "checkbox";
        input.checked = selected.has(id);
        input.disabled = busy;
        input.addEventListener("change", () => { if (input.checked) selected.add(id); else selected.delete(id); refreshButtons(); });
        const text = recordElement("span", "shared-count-option-copy");
        const name = recordElement("strong", "", id === ruleId ? `${id} (当前)` : id);
        const group = owner(id);
        text.appendChild(name);
        if (rule?.text) {
          const excerpt = rule.text.replace(/\s+/g, " ").trim();
          const description = recordElement("span", "field-help shared-count-description", excerpt);
          description.title = excerpt;
          text.appendChild(description);
        }
        const state = [group ? `同组: ${identify(group)}` : "单独计数",
          !rule ? "未使用累计禁言" : rule.enabled === false ? "规则已停用" : ""].filter(Boolean).join(" · ");
        label.appendChild(input);
        label.appendChild(text);
        label.appendChild(recordElement("span", "field-help shared-count-rule-state", state));
        draggableRule(text, id);
        picker.appendChild(label);
      }
      if (!picker.children.length) picker.appendChild(recordElement("p", "field-help shared-count-empty", "没有匹配的规则."));
      picker.scrollTop = scroll;
      refreshButtons();
    }
    function drawBoard() {
      const scroll = board.querySelector(".shared-count-lanes")?.scrollTop || 0;
      board.textContent = "";
      const offerInitial = !owner(ruleId) && groups.length < 50 && !groups.some((item) => item.rule_ids.length < 2);
      if (active === initialTarget && !offerInitial) active = owner(ruleId) || groups[0] || null;
      const targets = [owner(ruleId), ...groups].filter((item, index, all) => item && all.indexOf(item) === index);
      if (offerInitial) targets.unshift(initialTarget);
      if (active === newTarget) targets.unshift(newTarget);
      const lanes = recordElement("div", "shared-count-lanes");
      board.appendChild(lanes);
      for (const item of targets) {
        const lane = recordElement("div", "shared-count-lane");
        lane.classList.toggle("shared-count-target", item === active);
        const caption = item.name.trim() || (isNewTarget(item) ? targetName(item) :
          item.rule_ids.length >= 2 ? `${item.rule_ids.length} 条规则` : "再添加一条规则");
        const pick = sharedCountButton("", () => {
          if (active === item) return;
          active = item;
          renameTarget = null;
          drawBoard();
          board.querySelector('[aria-pressed="true"]')?.focus({preventScroll: true});
        });
        pick.className = "secondary shared-count-pick";
        pick.setAttribute("aria-label", `移动目标: ${targetName(item)}`);
        pick.setAttribute("aria-pressed", String(item === active));
        pick.disabled = busy;
        const heading = recordElement("strong", "", caption);
        pick.appendChild(heading);
        pick.appendChild(recordElement("span", "shared-count-pick-state", item === active ? "当前目标" : "选为目标"));
        lane.appendChild(pick);
        if (item.rule_ids.length) lane.appendChild(memberList(item.rule_ids, draggableRule));
        else lane.appendChild(recordElement("p", "field-help", "拖入或勾选至少两条累计规则."));
        dropZone(lane, item);
        lanes.appendChild(lane);
      }
      lanes.scrollTop = scroll;
      if (groups.length) {
        const solo = recordElement("div", "shared-count-lane shared-count-solo");
        solo.appendChild(recordElement("strong", "", "单独计数"));
        solo.appendChild(recordElement("span", "field-help", "拖到这里移出分组"));
        dropZone(solo, null);
        board.appendChild(solo);
      }
      drawGroupTools();
      drawPicker();
    }
    function drawGroupTools() {
      groupTools.textContent = "";
      if (!groups.includes(active)) return;
      const item = active;
      const rename = sharedCountButton(item === renameTarget ? "收起组名" : "编辑组名", () => {
        renameTarget = renameTarget === item ? null : item;
        drawGroupTools();
        groupTools.querySelector(renameTarget ? "input" : "button")?.focus({preventScroll: true});
      });
      rename.setAttribute("aria-expanded", String(item === renameTarget));
      rename.disabled = busy;
      const dissolve = sharedCountButton(item.rule_ids.length < 2 ? "移除未完成组" : "解散此组", () => {
        selected.clear();
        if (item.rule_ids.length >= 2) move(item.rule_ids, null);
        else if (previous?.groups.every(({item: old}) => old !== item)) undo.click();
        else move(item.rule_ids, null);
        focusSearch();
      });
      dissolve.disabled = busy;
      groupTools.appendChild(rename);
      groupTools.appendChild(dissolve);
      if (item === renameTarget) {
        const label = recordElement("label", "", "组名 (选填)");
        const name = recordElement("input", "");
        name.value = item.name;
        name.maxLength = 60;
        name.disabled = busy;
        name.addEventListener("input", () => {
          item.name = name.value;
          const selectedGroup = board.querySelector('[aria-pressed="true"]');
          selectedGroup.querySelector("strong").textContent = item.name.trim() ||
            (item.rule_ids.length >= 2 ? `${item.rule_ids.length} 条规则` : "再添加一条规则");
          selectedGroup.setAttribute("aria-label", `移动目标: ${targetName(item)}`);
          drawPicker();
        });
        label.appendChild(name);
        groupTools.appendChild(label);
      }
    }
    async function persist() {
      if (save.disabled) return;
      const submitted = normalized();
      const request = revision;
      const targetScope = scope;
      const names = submitted.map((item) => item.name).filter(Boolean);
      if (new Set(names).size !== names.length || names.some((name) => /[\x00-\x1f\x7f]/.test(name))) {
        status.textContent = "已填写的组名不能重复或包含控制字符.";
        return;
      }
      if (submitted.reduce((total, item) => total + item.rule_ids.length, 0) > 100) {
        status.textContent = "本群最多可共享 100 条规则.";
        return;
      }
      busy = true;
      drawBoard();
      try {
        const result = await postSettings("group-settings", {...targetScope, expected_groups: baseline, shared_violation_groups: submitted});
        currentSettings = result.settings;
        if (request === revision) {
          baseline = countGroupsFor(result.settings, targetScope);
          showSummary();
          close(false);
          if (section.isConnected && !section.hidden && !el("rule-form").hidden) {
            toggle.disabled = false;
            toggle.focus?.();
          }
        }
        showFeedback(result.start_error ? "分组已保存, 请检查监控状态." : "共享分组已保存.", result.start_error ? "warning" : "success");
      } catch (error) {
        status.textContent = `保存失败: ${error.message || "请重试"}`;
      } finally {
        busy = false;
        if (request === revision && !editor.hidden) { drawBoard(); save.focus?.(); }
        else toggle.disabled = !savedRule || !cumulative;
      }
    }
    search.addEventListener("input", () => drawPicker(true));
    const boardTitle = recordElement("div", "shared-count-card-top");
    const boardCopy = recordElement("div", "shared-count-board-copy");
    boardCopy.appendChild(recordElement("strong", "", "本群分组"));
    boardCopy.appendChild(recordElement("p", "field-help shared-count-drag-hint", "拖放规则, 或在下方勾选后移动."));
    boardTitle.appendChild(boardCopy);
    boardTitle.appendChild(newGroup);
    const moves = recordElement("div", "shared-count-editor-actions shared-count-moves");
    for (const button of [add, ungroup]) moves.appendChild(button);
    selectionBar.appendChild(selection);
    selectionBar.appendChild(clearSelection);
    const footer = recordElement("div", "shared-count-footer");
    for (const button of [undo, cancel, save]) controls.appendChild(button);
    footer.appendChild(draftState);
    footer.appendChild(controls);
    editor.appendChild(recordElement("p", "field-help",
      "同组规则共享同一成员的次数, 统计窗口和禁言阶梯仍各自设置."));
    const groupsPanel = recordElement("div", "shared-count-groups");
    for (const node of [boardTitle, board, groupTools]) groupsPanel.appendChild(node);
    const rulePanel = recordElement("div", "shared-count-rules");
    const actionBar = recordElement("div", "shared-count-move-bar");
    for (const node of [targetInfo, moves]) actionBar.appendChild(node);
    for (const node of [searchLabel, selectionBar, picker, actionBar]) rulePanel.appendChild(node);
    for (const node of [groupsPanel, rulePanel, status, impact, footer]) editor.appendChild(node);
    drawBoard();
  }
  return {node: section, update(isMute, isCumulative) {
    scope = editingScope ? JSON.parse(editingScope) : null;
    ruleId = el("rule").value;
    savedRule = !!scope?.platform_id && !!scope?.group_id && el("rule").readOnly;
    cumulative = isCumulative;
    section.hidden = !isMute;
    if ((!isMute || !isCumulative) && !editor.hidden) close(false);
    if (editor.hidden) {
      baseline = savedRule ? countGroupsFor(currentSettings, scope) : [];
      showSummary();
    }
    toggle.hidden = !isCumulative;
    toggle.disabled = busy || !savedRule;
  }};
}
function readGroupOverrides() {
  const overrides = {};
  const scope = group();
  const toggle = el("group-chat-inherit");
  if (!toggle.disabled) {
    if (toggle.checked !== groupChatInherits(scope)) overrides.chat_query_inherit = toggle.checked;
    if (!toggle.checked) {
      const chatItems = readChatQueryItems("group");
      if (!sameChatQueryItems(chatItems, savedGroupChatItems(scope))) overrides.chat_query_items = chatItems;
    }
  }
  if (el("group-context-mode").value === "custom") {
    const context = String(el("group-context-messages").value ?? "").trim();
    if (!/^\d+$/.test(context) || Number(context) > 100) {
      el("group-context-messages").focus?.();
      throw new Error("本群上下文条数必须是 0 到 100 的整数");
    }
    overrides.context_messages = Number(context);
  }
  const backend = el("group-model-backend").value;
  if (backend) {
    const model = el("group-model").value.trim();
    if (!model) throw new Error("请填写模型名称");
    overrides.model = {backend, model};
  }
  for (const [id, key] of [["group-execution", "execution_mode"],
    ["group-protected-policy", "protected_policy"]]) if (el(id).value) overrides[key] = el(id).value;
  if (el("group-image-enabled").value) overrides.image_enabled = el("group-image-enabled").value === "true";
  const imageModel = el("group-image-model").value.trim();
  if (imageModel) overrides.image_model = {backend: "llm", model: imageModel};
  if (el("group-reason-language-mode").value === "custom") {
    overrides.llm_reason_language = el("group-reason-language").value.trim();
  } else if (el("group-reason-language-mode").value !== "") throw new Error("请选择有效的理由语言来源");
  if (el("group-protected-quote").value) overrides.protected_quote = el("group-protected-quote").value === "true";
  const customTemplate = el("group-template-override").checked;
  const template = customTemplate ? el("group-protected-template").value : currentSettings.protected_target_template || "";
  if (customTemplate && formatNoticeExample(template) === null) {
    el("group-protected-template").focus?.();
    throw new Error("发言内容的花括号或变量名称无效, 请使用列出的变量");
  }
  const policy = el("group-protected-policy").value || currentSettings.protected_target_policy || "exempt";
  if (policy === "group_message" && !template.trim()) {
    if (customTemplate) el("group-protected-template").focus?.();
    throw new Error(customTemplate ? "在群里发言时请填写本群发言内容" : "全局发言内容为空, 请为本群设置发言内容或修改全局默认");
  }
  if (customTemplate) overrides.protected_template = template;
  return overrides;
}
el("group-model-backend").addEventListener("change", () => updateGroupModelFields(true));
el("group-image-enabled").addEventListener("change", () => updateGroupImageFields(true));
el("group-image-model").addEventListener("input", () => updateGroupImageFields());
el("setting-image_provider_id").addEventListener("input", updateImageProviderHints);
el("setting-image_understanding_mode").addEventListener("change", updateImageProviderHints);
let imageViewerScale = 1;
let imageViewerX = 0;
let imageViewerY = 0;
let imageViewerDrag = null;
let imageViewerOpener = null;
let imageViewerCloseTimer = null;
function updateImageViewer() {
  const viewer = el("image-viewer");
  const image = viewer.querySelector("img");
  if (!image) return;
  const maxX = Math.max(0, (image.offsetWidth * imageViewerScale - viewer.clientWidth + 48) / 2);
  const maxY = Math.max(0, (image.offsetHeight * imageViewerScale - viewer.clientHeight + 120) / 2);
  imageViewerX = Math.max(-maxX, Math.min(maxX, imageViewerX));
  imageViewerY = Math.max(-maxY, Math.min(maxY, imageViewerY));
  image.style.transform = `translate(${imageViewerX}px, ${imageViewerY}px) scale(${imageViewerScale})`;
  image.classList.toggle("is-zoomed", imageViewerScale > 1);
  el("image-zoom-reset").textContent = `${Math.round(imageViewerScale * 100)}%`;
  el("image-zoom-out").disabled = imageViewerScale <= 1;
  el("image-zoom-in").disabled = imageViewerScale >= 4;
}
function zoomImageViewer(scale) {
  imageViewerScale = Math.max(1, Math.min(4, scale));
  if (imageViewerScale === 1) imageViewerX = imageViewerY = 0;
  updateImageViewer();
}
function openImageViewer(source, alt, opener) {
  const viewer = el("image-viewer");
  const image = viewer?.querySelector("img");
  if (!image) return;
  clearTimeout(imageViewerCloseTimer);
  viewer.classList.remove("is-closing");
  imageViewerOpener = opener || document.activeElement;
  imageViewerScale = 1;
  imageViewerX = imageViewerY = 0;
  image.classList.remove("is-dragging");
  image.src = source;
  image.alt = alt || "图片预览";
  viewer.hidden = false;
  updateImageViewer();
  viewer.focus?.({preventScroll: true});
}
function closeImageViewer() {
  const viewer = el("image-viewer");
  if (!viewer || viewer.hidden || viewer.classList.contains("is-closing")) return;
  imageViewerDrag = null;
  viewer.classList.add("is-closing");
  imageViewerOpener?.focus?.({preventScroll: true});
  const finish = () => {
    viewer.hidden = true;
    viewer.classList.remove("is-closing");
    viewer.querySelector("img")?.removeAttribute("src");
  };
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) finish();
  else imageViewerCloseTimer = setTimeout(finish, 180);
}
el("image-viewer").addEventListener("click", (event) => {
  if (event.target === event.currentTarget || event.target.classList.contains("image-viewer-stage")) closeImageViewer();
});
el("image-viewer").addEventListener("wheel", (event) => {
  event.preventDefault();
  zoomImageViewer(imageViewerScale * (event.deltaY < 0 ? 1.2 : 1 / 1.2));
}, {passive: false});
el("image-viewer").addEventListener("pointerdown", (event) => {
  if (event.target.tagName !== "IMG" || imageViewerScale <= 1 || event.button !== 0) return;
  imageViewerDrag = {id: event.pointerId, x: event.clientX, y: event.clientY};
  event.target.setPointerCapture(event.pointerId);
  event.target.classList.add("is-dragging");
  event.preventDefault();
});
el("image-viewer").addEventListener("pointermove", (event) => {
  if (!imageViewerDrag || imageViewerDrag.id !== event.pointerId) return;
  imageViewerX += event.clientX - imageViewerDrag.x;
  imageViewerY += event.clientY - imageViewerDrag.y;
  imageViewerDrag.x = event.clientX;
  imageViewerDrag.y = event.clientY;
  updateImageViewer();
});
for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
  el("image-viewer").addEventListener(type, (event) => {
    if (imageViewerDrag?.id !== event.pointerId) return;
    imageViewerDrag = null;
    el("image-viewer").querySelector("img")?.classList.remove("is-dragging");
  });
}
el("image-zoom-in").addEventListener("click", () => zoomImageViewer(imageViewerScale * 1.25));
el("image-zoom-out").addEventListener("click", () => zoomImageViewer(imageViewerScale / 1.25));
el("image-zoom-reset").addEventListener("click", () => zoomImageViewer(1));
el("image-viewer-close").addEventListener("click", closeImageViewer);
window.addEventListener("resize", () => { if (!el("image-viewer").hidden) updateImageViewer(); });
document.addEventListener("keydown", (event) => {
  const viewer = el("image-viewer");
  if (viewer.hidden || viewer.classList.contains("is-closing")) return;
  if (event.key === "Escape") closeImageViewer();
  else if (event.key === "+" || event.key === "=") { event.preventDefault(); zoomImageViewer(imageViewerScale * 1.25); }
  else if (event.key === "-") { event.preventDefault(); zoomImageViewer(imageViewerScale / 1.25); }
  else if (event.key === "0") { event.preventDefault(); zoomImageViewer(1); }
  else if (event.key === "Tab") {
    const controls = [el("image-zoom-out"), el("image-zoom-reset"), el("image-zoom-in"), el("image-viewer-close")].filter((item) => !item.disabled);
    const index = controls.indexOf(document.activeElement);
    if (index < 0 || (event.shiftKey && index === 0) || (!event.shiftKey && index === controls.length - 1)) {
      event.preventDefault();
      controls[event.shiftKey ? controls.length - 1 : 0].focus();
    }
  }
});
el("group-reason-language-mode").addEventListener("change", () => {
  if (el("group-reason-language-mode").value === "custom" && !groupReasonDraftInitialized) {
    el("group-reason-language").value = currentSettings?.llm_reason_language || "";
    groupReasonDraftInitialized = true;
  }
  updateGroupSettingsHints(true);
});
el("group-reason-language").addEventListener("input", () => { groupReasonDraftInitialized = true; });
el("group-context-mode").addEventListener("change", () => {
  if (el("group-context-mode").value === "custom" && !String(el("group-context-messages").value ?? "").trim()) {
    el("group-context-messages").value = String(currentSettings?.context_messages ?? 0);
  }
  updateGroupSettingsHints(true);
});
for (const id of ["group-execution", "group-protected-policy", "group-protected-quote"]) {
  el(id).addEventListener("change", () => updateGroupSettingsHints(true));
}
el("group-template-override").addEventListener("change", () => {
  if (el("group-template-override").checked && !groupTemplateDraftInitialized) {
    const inherited = currentSettings?.protected_target_template;
    el("group-protected-template").value = typeof inherited === "string" && inherited.trim() ? inherited : DEFAULT_NOTICE_TEMPLATE;
    groupTemplateDraftInitialized = true;
  }
  updateGroupSettingsHints(true);
});
el("group-protected-template").addEventListener("input", () => { groupTemplateDraftInitialized = true; updateGroupSettingsHints(); });
for (const id of [...groupDraftFields, "group-template-override"]) {
  el(id).addEventListener("input", () => rememberGroupDraft());
  el(id).addEventListener("change", () => rememberGroupDraft());
}
for (const item of chatQueryKeys) chatQueryField("group", item).addEventListener("change", () => {
  updateChatQueryDependency("group");
  rememberGroupDraft({chatQueryItems: readChatQueryItems("group")});
});
for (const [panel, refresh] of [[el("panel-settings"), updateSettingsSaveState],
  [el("group-detail"), updateGroupSaveState], [el("rule-form"), updateRuleSaveState]]) {
  panel.addEventListener("input", clearFieldInvalid);
  panel.addEventListener("change", clearFieldInvalid);
  panel.addEventListener("input", refresh);
  panel.addEventListener("change", refresh);
}
el("group-chat-inherit").addEventListener("change", (event) => {
  rememberGroupDraft({chatQueryInherit: event.target.checked});
  showGroupChatQuery(group(), groupDrafts.get(groupKey(group())));
});
el("group-chat-open-global").addEventListener("click", () => {
  selectTab("settings");
  const reveal = () => {
    if (activeTab !== "settings") return;
    const heading = el("global-chat-title");
    heading.scrollIntoView({block: "start"});
    heading.focus({preventScroll: true});
  };
  if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(reveal);
  else reveal();
});
for (const item of ["actions", "target"]) {
  chatQueryField("global", item).addEventListener("change", () => updateChatQueryDependency("global"));
}
el("group-settings-save").addEventListener("click", async () => {
  const scope = group();
  const button = el("group-settings-save");
  if (!currentSettings || groupSettingsSaving || !scope.platform_id || !scope.group_id) return;
  const issues = groupFieldIssues();
  if (issues.size) {
    const [field, message] = [...issues][0];
    updateGroupSaveState();
    const details = field.closest?.("details");
    if (details) setDetailsOpen(details, true);
    field.focus?.();
    const label = fieldLabelText(field);
    showFeedback(label ? `${label}: ${message}` : message, "error");
    return;
  }
  groupSettingsSaving = true;
  button.disabled = true;
  try {
    const overrides = readGroupOverrides();
    const key = groupKey(scope);
    const submittedDraft = groupDrafts.get(key);
    const result = await postSettings("group-settings", {...scope, overrides});
    currentSettings = result.settings;
    const changedSinceSubmit = groupDrafts.get(key) !== submittedDraft;
    if (!changedSinceSubmit) {
      const remaining = {};
      if (submittedDraft?.chatQueryItems && !sameChatQueryItems(submittedDraft.chatQueryItems, savedGroupChatItems(scope))) {
        remaining.chatQueryItems = submittedDraft.chatQueryItems;
      }
      if (typeof submittedDraft?.chatQueryInherit === "boolean" && submittedDraft.chatQueryInherit !== groupChatInherits(scope)) {
        remaining.chatQueryInherit = submittedDraft.chatQueryInherit;
      }
      if (Object.keys(remaining).length) groupDrafts.set(key, remaining);
      else groupDrafts.delete(key);
    }
    renderGroupList(); renderAllGroupStatus();
    if (key === groupKey(group()) && !changedSinceSubmit) showGroupOverrides();
    const message = result.start_error === "model_not_configured"
      ? `${changedSinceSubmit ? "群配置已保存, 新修改尚未保存." : "群配置已保存."} 请选择默认判定模型.` : result.start_error
      ? "群配置已保存, 但监控启动失败." : changedSinceSubmit ? "群配置已保存, 新修改尚未保存." : "群配置已保存.";
    showFeedback(message, result.start_error || changedSinceSubmit ? "warning" : "success");
    await refreshStatus();
  } catch (error) { feedbackError(error, "群配置保存失败"); }
  finally { groupSettingsSaving = false; button.disabled = !currentSettings || !group().platform_id || !group().group_id; }
});
function showSettings(settings, submitted = null, {resetBaseline = true} = {}) {
  const previousActionMode = currentSettings?.default_action_mode;
  currentSettings = settings;
  if (!submitted) modelChoiceEdited = false;
  settingsLoadFailed = false;
  if (settings.quick_start_completed === true) quickStartCompleted = true;
  else if (quickStartCompleted === null && settings.quick_start_completed === false) quickStartCompleted = false;
  if (!submitted) quickStartStateFailed = typeof settings.quick_start_completed !== "boolean";
  if (previousActionMode && previousActionMode !== settings.default_action_mode && pending?.fields?.execution_mode === "inherit") {
    clearPreview();
    el("save-status").textContent = "全局动作执行方式已更改, 请重新确认.";
  }
  el("rule-execution-inherit").textContent = actionModeLabel("inherit");
  for (const item of actionRows) {
    for (const {option, inherited} of item.replyControls) inherited.textContent = replyOptionLabel(option);
  }
  for (const update of ruleDescriptions) update();
  for (const key of settingKeys) {
    if (!Object.hasOwn(settings, key)) continue;
    const field = el(`setting-${key}`);
    if (booleanSettings.has(key)) {
      if (!submitted || field.checked === submitted[key]) field.checked = settings[key] === true;
    } else if (byteSettings.has(key)) {
      if (!submitted || Number(field.value) === Number(submitted[key])) {
        field.value = String(Math.round(Number(settings[key] ?? 0) / MIB));
      }
    } else if (!submitted || field.value === String(submitted[key] ?? "")) {
      field.value = key === "llm_provider_id" && settings.decision_backend === "" ? "" : String(settings[key] ?? "");
    }
  }
  const supportsGlobalChat = Array.isArray(settings.chat_query_items);
  el("global-chat-settings").hidden = !supportsGlobalChat;
  el("settings-jump-chat").hidden = !supportsGlobalChat;
  if (supportsGlobalChat && (!submitted || (submitted.chat_query_items &&
      sameChatQueryItems(readChatQueryItems("global"), submitted.chat_query_items)))) {
    showChatQueryItems("global", settings.chat_query_items);
  }
  const targets = Array.isArray(settings.notification_targets) ? settings.notification_targets : [];
  if (!submitted || sameChatQueryItems(currentRecipientTargets(), submitted.notification_targets)) {
    notificationTarget.value = targets.join("\n");
  }
  void resolveNotificationRecipients();
  renderNoticeExample("setting-template-preview", el("setting-protected_target_template").value);
  updateImageProviderHints();
  updateGroupMonitoring();
  showGroupOverrides();
  renderGroupList();
  renderAllGroupStatus();
  if (resetBaseline) resetSettingsBaseline();
  else updateSettingsSaveState();
}
el("setting-protected_target_template").addEventListener("input", () => {
  renderNoticeExample("setting-template-preview", el("setting-protected_target_template").value);
});
el("setting-llm_provider_id").addEventListener("input", () => { modelChoiceEdited = true; });
async function loadSettings() {
  try { showSettings(await bridge.apiGet("settings")); }
  catch (error) { settingsLoadFailed = true; renderQuickStart(); showError(el("settings-status"), error); }
  try {
    const providers = await bridge.apiGet("providers");
    availableProviders = providers.map((provider) => provider.id);
    el("provider-options").textContent = "";
    for (const provider of providers) addOption(el("provider-options"), provider.id, provider.id);
    updateGroupModelFields();
  } catch { /* The model input remains available without a provider list. */ }
  try {
    const options = await bridge.apiGet("image-model-options");
    availableImageProviders = Array.isArray(options?.providers) ? options.providers : [];
    frameworkCaptionProvider = typeof options?.framework_caption_provider_id === "string"
      ? options.framework_caption_provider_id : "";
  } catch { /* Older backends do not expose capability data. */ }
  if (!availableImageProviders.length && availableProviders.length) {
    // Fall back to the plain provider list so the picker is never empty while
    // the plugin is still running an older build.
    availableImageProviders = availableProviders.map((id) => ({id, model: "", modalities: [],
      image_capability: "unavailable", tool_capability: "unavailable"}));
    frameworkCaptionProvider = "";
  }
  if (availableImageProviders.length) {
    renderImageProviderOptions();
    showGroupOverrides();
    updateImageProviderHints();
    updateGroupImageFields();
  }
  resetSettingsBaseline();
}
const maxNotificationTargets = 20;
let notificationRecipientDetails = new Map();
let recipientDraft = new Map();
let recipientPage = 1;
let recipientLookup = 0;
let recipientSearchTimer = null;
const notificationTarget = el("setting-notification_targets");
const recipientDialog = el("notification-recipient-dialog");
const recipientSearch = el("recipient-search");
const currentRecipientTargets = () => [...new Set((notificationTarget.value ?? "").split(/\r?\n/).map(value => value.trim()).filter(Boolean))];
const validRecipientTarget = target => [...target].length <= 512 && /^[^:\s]+:FriendMessage:\S.*$/u.test(target)
  && !/[\u0000-\u001f\u007f]/u.test(target);
function recipientLabel(item) {
  return item.alias || item.nickname || item.session_id;
}
function recipientDetail(item) {
  return [item.alias && item.nickname, item.platform, item.session_id].filter(Boolean).join(" / ");
}
function renderNotificationRecipients() {
  const targets = currentRecipientTargets();
  const names = targets.slice(0, 3).map(target => {
    const known = notificationRecipientDetails.get(target);
    return known ? `${recipientLabel(known)} (${known.platform})` : target;
  });
  el("notification-recipient-summary").textContent = !targets.length ? "未设置接收人" :
    `${names.join(", ")}${targets.length > names.length ? ` 等 ${targets.length} 位` : ""}`;
  updateNotificationTestControls();
}
async function resolveNotificationRecipients() {
  const targets = currentRecipientTargets();
  notificationRecipientDetails = new Map(targets.filter(target => notificationRecipientDetails.has(target))
    .map(target => [target, notificationRecipientDetails.get(target)]));
  renderNotificationRecipients();
  const unresolved = targets.filter(target => validRecipientTarget(target) && !notificationRecipientDetails.has(target));
  if (!unresolved.length || unresolved.length > maxNotificationTargets) return;
  try {
    const data = await bridge.apiPost("notification-recipient-labels", {targets: unresolved});
    if (!Array.isArray(data.recipients)) return;
    const current = currentRecipientTargets();
    for (const item of data.recipients) {
      if (current.includes(item.target)) notificationRecipientDetails.set(item.target, item);
      if (recipientDraft.has(item.target)) recipientDraft.set(item.target, item);
    }
    renderNotificationRecipients();
    if (recipientDialog.open) renderRecipientDraft();
  } catch { /* An existing target remains usable when its nickname cannot be read. */ }
}
function renderRecipientDraft(focusIndex = null) {
  const list = el("recipient-selected-list");
  list.replaceChildren();
  for (const [target, item] of recipientDraft) {
    const name = recipientLabel(item) || target;
    const row = recordElement("div", "recipient-selected-card", "");
    const detail = document.createElement("div");
    detail.append(recordElement("strong", "", name));
    if (item.platform) detail.append(recordElement("p", "field-help", recipientDetail(item)));
    const remove = recordElement("button", "secondary", "移除");
    remove.type = "button";
    remove.setAttribute("aria-label", `移除 ${name}${item.platform ? ` (${item.platform} / ${item.session_id})` : ""}`);
    remove.addEventListener("click", () => {
      const index = [...recipientDraft.keys()].indexOf(target);
      recipientDraft.delete(target);
      renderRecipientDraft(index);
    });
    row.append(detail, remove);
    list.append(row);
  }
  if (!recipientDraft.size) list.append(recordElement("p", "field-help", "未选择接收人"));
  el("recipient-selected-title").textContent = `已选择 (${recipientDraft.size})`;
  el("recipient-clear").hidden = !recipientDraft.size;
  el("recipient-confirm").disabled = recipientDraft.size > maxNotificationTargets ||
    sameChatQueryItems([...recipientDraft.keys()], currentRecipientTargets());
  syncRecipientChecks();
  if (focusIndex !== null) {
    const buttons = list.querySelectorAll("button");
    (buttons[Math.min(focusIndex, buttons.length - 1)] || recipientSearch).focus();
  }
}
function syncRecipientChecks() {
  for (const box of el("recipient-results").querySelectorAll('input[type="checkbox"]')) {
    box.checked = recipientDraft.has(box.value);
    box.disabled = !box.checked && recipientDraft.size >= maxNotificationTargets;
  }
}
async function loadRecipientPage(page) {
  clearTimeout(recipientSearchTimer);
  const ticket = ++recipientLookup;
  const search = recipientSearch.value.trim();
  const list = el("recipient-results");
  const status = el("recipient-search-status");
  const pager = el("recipient-pagination");
  list.replaceChildren();
  pager.hidden = true;
  status.textContent = "正在读取私聊会话...";
  try {
    const result = await bridge.apiGet("notification-recipients", {search, page: String(page)});
    if (ticket !== recipientLookup || !recipientDialog.open) return;
    if (!Array.isArray(result.recipients)) throw new Error("Invalid recipients");
    recipientPage = page;
    for (const item of result.recipients) {
      if (recipientDraft.has(item.target)) recipientDraft.set(item.target, item);
      const row = recordElement("label", "recipient-choice", "");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.name = "notification-recipient-choice";
      input.value = item.target;
      const text = document.createElement("span");
      text.append(recordElement("strong", "", recipientLabel(item)), recordElement("small", "", recipientDetail(item)));
      row.append(input, text);
      list.append(row);
      input.addEventListener("change", () => {
        if (input.checked && recipientDraft.size < maxNotificationTargets) recipientDraft.set(item.target, item);
        else if (!input.checked) recipientDraft.delete(item.target);
        renderRecipientDraft();
      });
    }
    renderRecipientDraft();
    list.scrollTop = 0;
    status.textContent = result.recipients.length ? "" : search ? "没有匹配的私聊会话." : "还没有已记录的私聊会话.";
    pager.hidden = page === 1 && !result.has_more;
    el("recipient-prev").disabled = page === 1;
    el("recipient-next").disabled = !result.has_more;
  } catch {
    if (ticket === recipientLookup && recipientDialog.open) status.textContent = "无法读取私聊会话, 请刷新重试.";
  }
}
notificationTarget.addEventListener("input", renderNotificationRecipients);
function updateNotificationTestControls() {
  const button = el("notification-test");
  const saved = Array.isArray(currentSettings?.notification_targets) ? currentSettings.notification_targets.length : 0;
  button.disabled = saved === 0;
  button.title = saved ? "向已保存的通知接收人发送一条测试消息." : "请先保存至少一个通知接收人.";
}
el("notification-test").addEventListener("click", async () => {
  const button = el("notification-test");
  const status = el("notification-test-status");
  button.disabled = true;
  status.textContent = "正在发送测试通知...";
  try {
    const result = await bridge.apiPost("notification-test", {});
    const submitted = Number(result?.submitted) || 0;
    const failed = Number(result?.failed) || 0;
    const unknown = Number(result?.unknown) || 0;
    const parts = [`已提交 ${submitted} 位`];
    if (failed) parts.push(`${failed} 位发送失败`);
    if (unknown) parts.push(`${unknown} 位结果不明`);
    status.textContent = `${parts.join(", ")}. 仅表示消息已交给平台, 不代表对方已经阅读.`;
    if (failed || unknown) showFeedback("测试通知未全部确认, 请检查接收人和平台状态.", "warning");
    else showFeedback("测试通知已提交.", "success");
  } catch (error) {
    status.textContent = "测试通知未发送, 请确认已保存接收人后重试.";
    feedbackError(error, "测试通知失败");
  } finally {
    updateNotificationTestControls();
  }
});
el("notification-recipient-open").addEventListener("click", () => {
  recipientDraft = new Map(currentRecipientTargets().map(target => [target, notificationRecipientDetails.get(target) || {target}]));
  recipientSearch.value = "";
  renderRecipientDraft();
  recipientDialog.showModal();
  void loadRecipientPage(1);
  void resolveNotificationRecipients();
});
recipientSearch.addEventListener("input", () => {
  ++recipientLookup;
  clearTimeout(recipientSearchTimer);
  el("recipient-results").replaceChildren();
  el("recipient-pagination").hidden = true;
  el("recipient-search-status").textContent = "正在搜索...";
  recipientSearchTimer = setTimeout(() => void loadRecipientPage(1), 200);
});
el("recipient-refresh").addEventListener("click", () => void loadRecipientPage(1));
el("recipient-prev").addEventListener("click", () => void loadRecipientPage(recipientPage - 1));
el("recipient-next").addEventListener("click", () => void loadRecipientPage(recipientPage + 1));
el("recipient-clear").addEventListener("click", () => {
  recipientDraft.clear();
  renderRecipientDraft();
  recipientSearch.focus();
});
el("recipient-cancel").addEventListener("click", () => recipientDialog.close());
el("recipient-confirm").addEventListener("click", () => {
  notificationTarget.value = [...recipientDraft.keys()].join("\n");
  notificationRecipientDetails = new Map([...recipientDraft].filter(([, item]) => item.platform));
  if (!notificationTarget.value) el("setting-notification_interval_seconds").value = "0";
  renderNotificationRecipients();
  updateSettingsSaveState();
  recipientDialog.close();
});
recipientDialog.addEventListener("close", () => {
  ++recipientLookup;
  clearTimeout(recipientSearchTimer);
  recipientDraft.clear();
});
el("settings-save").addEventListener("click", async () => {
  const liveIssues = settingsFieldIssues();
  if (liveIssues.size) {
    const [field, message] = [...liveIssues][0];
    updateSettingsSaveState();
    const details = field.closest?.("details");
    if (details) setDetailsOpen(details, true);
    field.focus?.();
    const label = fieldLabelText(field);
    showFeedback(label ? `${label}: ${message}` : message, "error");
    return;
  }
  el("settings-save").disabled = true;
  try {
    const data = {};
    for (const key of settingKeys) {
      const field = el(`setting-${key}`);
      if (booleanSettings.has(key)) data[key] = field.checked;
      else if (numericSettings.has(key)) {
        const invalid = (message) => {
          const details = field.closest?.("details");
          if (details) setDetailsOpen(details, true);
          markFieldInvalid(field, true, message);
          field.focus?.();
          const label = field.closest?.("label")?.firstChild?.textContent?.trim();
          throw new Error(label ? `${label}: ${message}` : message);
        };
        if (!field.value.trim()) invalid("数值不能为空");
        data[key] = Number(field.value);
        if (!Number.isSafeInteger(data[key])) invalid("数值必须为整数");
        if (byteSettings.has(key)) data[key] = data[key] * MIB;
      } else data[key] = field.value;
    }
    if (data.image_max_total_bytes < data.image_max_bytes_per_image) {
      markFieldInvalid(el("setting-image_max_total_bytes"), true, "不能小于单张图片上限");
      el("setting-image_max_total_bytes").focus?.();
      throw new Error("单条图片总量上限不能小于单张图片上限");
    }
    if (!el("global-chat-settings").hidden) {
      data.chat_query_items = readChatQueryItems("global");
    }
    data.notification_targets = currentRecipientTargets();
    if (data.notification_targets.length > maxNotificationTargets || !data.notification_targets.every(validRecipientTarget)) {
      const details = notificationTarget.closest?.("details");
      if (details) setDetailsOpen(details, true);
      markFieldInvalid(notificationTarget, true, "最多可填写 20 个有效的私聊会话标识");
      notificationTarget.focus?.();
      throw new Error("最多可填写 20 个有效的私聊会话标识");
    }
    if (data.notification_interval_seconds < 0 || Boolean(data.notification_targets.length) !== (data.notification_interval_seconds > 0)) {
      markFieldInvalid(el("setting-notification_interval_seconds"), true,
        data.notification_targets.length ? "已选择接收人时须大于 0" : "未设置接收人时须为 0");
      el("setting-notification_interval_seconds").focus?.();
      throw new Error(data.notification_targets.length ? "请填写大于 0 秒的失败通知间隔" : "未设置接收人时, 通知间隔须为 0");
    }
    const displayData = {...data};
    for (const key of byteSettings) displayData[key] = data[key] / MIB;
    const template = data.protected_target_template;
    if (formatNoticeExample(template) === null || (data.protected_target_policy === "group_message" && !template.trim())) {
      markFieldInvalid(el("setting-protected_target_template"), true,
        formatNoticeExample(template) === null ? "变量只支持 {rule_id}, {sender_id} 和 {action}" : "选择在群里发言时须填写默认发言内容");
      el("setting-protected_target_template").focus?.();
      throw new Error("请填写有效的默认发言内容, 变量只支持 {rule_id}, {sender_id} 和 {action}");
    }
    for (const [key, overrides] of Object.entries(currentSettings?.group_overrides || {})) {
      const policy = overrides.protected_policy || data.protected_target_policy;
      const custom = Object.hasOwn(overrides, "protected_template");
      const groupTemplate = custom ? overrides.protected_template : template;
      if (policy !== "group_message" || groupTemplate.trim()) continue;
      if (!custom) {
        el("setting-protected_target_template").focus?.();
        throw new Error("有群选择在群里发言并使用全局内容, 请填写默认发言内容");
      }
      const item = knownGroups.find((entry) => `${entry.platform_id}/${entry.group_id}` === key);
      throw new Error(`${item ? groupName(item) : "某个群"} 的单独发言内容为空, 请在群管理中填写或调整处理方式`);
    }
    const preserveUnselectedModel = currentSettings?.decision_backend === "" && !modelChoiceEdited;
    const requestData = {...data, decision_backend: preserveUnselectedModel ? "" : "llm"};
    if (preserveUnselectedModel) requestData.llm_provider_id = currentSettings.llm_provider_id;
    const result = await postSettings("settings", requestData);
    const changedSinceSubmit = settingKeys.some((key) => booleanSettings.has(key)
      ? el(`setting-${key}`).checked !== data[key]
      : byteSettings.has(key)
        ? Number(el(`setting-${key}`).value) !== Number(displayData[key])
        : el(`setting-${key}`).value !== String(data[key] ?? "")) ||
      !sameChatQueryItems(currentRecipientTargets(), data.notification_targets) ||
      (data.chat_query_items && !sameChatQueryItems(readChatQueryItems("global"), data.chat_query_items));
    showSettings(result.settings, displayData, {resetBaseline: !changedSinceSubmit});
    if (el("setting-llm_provider_id").value === data.llm_provider_id) modelChoiceEdited = false;
    const message = result.start_error === "model_not_configured"
      ? `${changedSinceSubmit ? "设置已保存, 新修改尚未保存." : "设置已保存."} 请选择默认判定模型.`
      : result.start_error ? "设置已保存, 但监控启动失败; 请查看状态页."
      : changedSinceSubmit ? "设置已保存, 新修改尚未保存." : "设置已保存并应用.";
    showFeedback(message, result.start_error || changedSinceSubmit ? "warning" : "success");
    await refreshStatus();
  } catch (error) { feedbackError(error); }
  finally { el("settings-save").disabled = false; }
});
el("monitor-group").addEventListener("change", async () => {
  const toggle = el("monitor-group");
  const scope = group();
  const enabled = toggle.checked;
  toggle.disabled = true;
  try {
    const result = await postSettings("group-monitoring", {...scope, enabled});
    currentSettings = result.settings;
    const message = result.start_error === "model_not_configured" ? "群设置已保存. 请选择默认判定模型."
      : result.start_error ? "群设置已保存, 但监控启动失败." : enabled ? "群监控已开启." : "群监控已关闭.";
    showFeedback(message, result.start_error ? "warning" : "success");
    renderGroupList(); renderAllGroupStatus();
    await refreshStatus();
  } catch { showFeedback("无法保存群监控设置.", "error"); }
  finally { updateGroupMonitoring(); updateGroupSettingsHints(); }
});
let quickStartHighlight = null;
let quickStartHighlightTimer = null;
function focusQuickStartTarget(target, {highlight = false} = {}) {
  const visibleTarget = highlight ? target?.closest?.("label") || target : target;
  visibleTarget?.scrollIntoView?.(highlight
    ? {behavior: prefersReducedMotion() ? "auto" : "smooth", block: "center"} : {block: "center"});
  target?.focus?.({preventScroll: true});
  if (!highlight || !visibleTarget?.classList) return;
  if (quickStartHighlightTimer !== null) clearTimeout(quickStartHighlightTimer);
  quickStartHighlight?.classList.remove("quick-start-target");
  quickStartHighlight = visibleTarget;
  visibleTarget.classList.add("quick-start-target");
  quickStartHighlightTimer = setTimeout(() => {
    visibleTarget.classList.remove("quick-start-target");
    quickStartHighlight = null;
    quickStartHighlightTimer = null;
  }, 3500);
}
el("quick-start-model").addEventListener("click", () => {
  selectTab("settings");
  const showTarget = () => {
    if (activeTab === "settings") focusQuickStartTarget(el("setting-llm_provider_id"), {highlight: true});
  };
  if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(showTarget);
  else setTimeout(showTarget, 0);
});
el("quick-start-group").addEventListener("click", () => {
  selectTab("groups");
  openGuideGroupAfterAdd = true;
  setDetailsOpen(el("add-group-panel"), true);
  focusQuickStartTarget(el("add-group-panel").querySelector?.("summary"));
});
el("quick-start-rule").addEventListener("click", () => {
  selectTab("rules");
  if (el("rule-form").hidden && !el("new-rule").disabled) el("new-rule").click();
  if (!el("rule-form").hidden) focusQuickStartTarget(el("rule"));
});
async function initializeSelection() {
  await uiStateRead;
  const [platforms, groups] = await Promise.allSettled([bridge.apiGet("platforms"), bridge.apiGet("groups")]);
  if (platforms.status === "fulfilled" && Array.isArray(platforms.value)) knownPlatforms = platforms.value;
  if (groups.status === "fulfilled" && Array.isArray(groups.value)) {
    knownGroups = groups.value;
    groupsLoaded = true;
    if (selectedScope.platform_id && selectedScope.group_id && !knownGroups.some((item) => groupKey(item) === groupKey(selectedScope))) {
      knownGroups.push({...selectedScope, rule_count: 0, last_activity: null, restored_only: true});
    }
  } else groupsLoadFailed = true;
  const platformCounts = new Map();
  for (const platform of knownPlatforms) {
    const name = ["qq_official", "qq_official_webhook"].includes(platform.type) ? "QQ 官方机器人" : "其他平台";
    platformCounts.set(name, (platformCounts.get(name) || 0) + 1);
  }
  el("platforms-list").textContent = platformCounts.size
    ? [...platformCounts].map(([name, count]) => `${name}: ${count} 个实例`).join("\n") : "没有可用平台实例.";
  updateGroupOptions();
  renderGroupList();
  renderAllGroupStatus();
  if (activeTab === "status") loadAllGroupSummaries();
  if (platforms.status === "rejected" || groups.status === "rejected") {
    el("selection-status").textContent = "平台或群列表读取失败, 请刷新页面重试.";
  }
  window.SentinelOverview?.setGroups(knownGroups.map((item) => ({...item, name: groupName(item)})));
  const rulesLoad = selectCurrentGroup(false);
  const initial = Promise.all([applyRecordsScope(recordsScope, {remember: false, clearExpanded: false}), loadSummary()]);
  ensureLive();
  const [rules] = await Promise.all([rulesLoad, initial]);
  return rules;
}
tabDataReady = true;
await Promise.all([initializeSelection(), loadSettings(), statusRead]);

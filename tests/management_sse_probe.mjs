import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import vm from "node:vm";

let now = 0, next = 0;
const timers = new Map();
Date.now = () => now;
globalThis.setTimeout = (fn, delay) => { const id = ++next; timers.set(id, {fn, time: now + delay}); return id; };
globalThis.clearTimeout = (id) => timers.delete(id);
async function tick(duration) {
  const end = now + duration;
  while (true) {
    const selected = [...timers].filter(([, t]) => t.time <= end).sort((a, b) => a[1].time - b[1].time)[0];
    if (!selected) break;
    timers.delete(selected[0]); now = selected[1].time;
    selected[1].fn();
    for (let i = 0; i < 20; i++) await Promise.resolve();
  }
  now = end;
}
const styleWrites = [];
function node() {
  let text = "";
  const classes = new Set();
  const style = new Map();
  return {value: "", checked: false, children: [], handlers: {}, attributes: {}, hidden: false,
    classList: {add(value) { classes.add(value); }, remove(value) { classes.delete(value); }, contains(value) { return classes.has(value); }},
    // AstrBot 4.30's bridge applies theme tokens through inline styles.
    style: {
      setProperty(name, value) { style.set(name, String(value)); styleWrites.push([name, String(value)]); },
      removeProperty(name) { style.delete(name); },
      getPropertyValue(name) { return style.get(name) ?? ""; },
    },
    set textContent(value) { text = value; this.children = []; }, get textContent() { return text; },
    appendChild(child) { child.parent = this; this.children.push(child); },
    insertBefore(child, anchor) { child.parent = this; const i = anchor ? this.children.indexOf(anchor) : this.children.length; this.children.splice(i, 0, child); },
    replaceWith(child) { const i = this.parent.children.indexOf(this); child.parent = this.parent; this.parent.children[i] = child; },
    remove() { this.parent.children.splice(this.parent.children.indexOf(this), 1); },
    setAttribute(k, v) { this.attributes[k] = v; }, addEventListener(k, fn) { (this.handlers[k] ||= []).push(fn); },
  };
}
const elements = {}, listeners = {}, requests = [], subscriptions = [], statusHistory = [];
globalThis.document = {hidden: false, documentElement: node(), createElement: node,
  getElementById(id) {
    if (!elements[id]) {
      elements[id] = node();
      if (id === "live-status") {
        let text = "";
        Object.defineProperty(elements[id], "textContent", {get() { return text; }, set(value) { text = value; statusHistory.push(value); }});
      }
    }
    return elements[id];
  }, addEventListener(k, fn) { (listeners[k] ||= []).push(fn); }};
let messageHandler;
// The default run keeps a silent bridge: a normal stream end reaches neither
// onClose nor onError, which is what AstrBot 4.29.3 does. The second run
// simulates the closed callback that newer bridges forward.
const closeMode = process.argv[4] === "closed-callback";
const closeHandlers = new Map();
let bridgeForwardsClose = false;
const post = (data) => {
  if (closeMode && !bridgeForwardsClose && data.kind === "sse_state" && data.state === "closed") {
    closeHandlers.get(data.subscriptionId)?.onClose?.();
  }
  messageHandler({source: parent, origin: "http://local", data: {channel: "astrbot-plugin-page", ...data}});
};
const row = {id: 1, message_id: "m", status: "started", detail: "{}", events: []};
const parent = {postMessage(message) {
  if (message.kind !== "request") return;
  requests.push(message);
  queueMicrotask(() => {
    if (message.action === "sse:subscribe") {
      subscriptions.push(message);
      post({kind: "response", requestId: message.requestId, ok: true, data: null});
      post({kind: "sse_state", subscriptionId: message.subscriptionId, state: "open"});
      post({kind: "sse_message", subscriptionId: message.subscriptionId, eventType: "ping", data: "{}"});
    } else if (message.action === "sse:unsubscribe") {
      post({kind: "response", requestId: message.requestId, ok: true});
    } else if (message.action === "api:get") {
      const data = {status: {monitoring: "disabled"}, "ui-state": {platform_id: "p", group_id: "g", records_platform_id: "p", records_group_id: "g", active_tab: "records"},
        platforms: [], groups: [], rules: [], messages: [row], providers: [],
        settings: {monitoring_groups: [], monitoring_mode: "allowlist"},
        summary: {total_messages: 1, status_counts: {}, recent_24h: {messages: 1, proposed: 0, no_action: 0}}}[message.endpoint];
      post({kind: "response", requestId: message.requestId, ok: true, data});
    } else post({kind: "response", requestId: message.requestId, ok: true, data: {}});
  });
}};
globalThis.window = {location: {origin: "http://local"}, parent,
  addEventListener(kind, fn) { if (kind === "message") messageHandler = fn; else (listeners[kind] ||= []).push(fn); }};
function dispatch(kind) { for (const listener of listeners[kind] || []) listener(); }
const bridgeSource = await readFile(process.argv[3], "utf8");
bridgeForwardsClose = bridgeSource.includes("onClose");
vm.runInThisContext(bridgeSource);
if (closeMode) {
  const view = globalThis.window.AstrBotPluginView;
  const subscribe = view.subscribeSSE.bind(view);
  view.subscribeSSE = async (endpoint, handlers, params) => {
    const id = await subscribe(endpoint, handlers, params);
    closeHandlers.set(id, handlers);
    return id;
  };
}
post({kind: "context", context: {}});
// The 4.30 bridge mirrors host colors as inline custom properties; older
// bridges do not, so only assert the shape when anything was written.
for (const [name, value] of styleWrites) {
  assert.match(name, /^(color-scheme|--astrbot-color-[a-z-]+)$/);
  assert.ok(value.length > 0, `empty inline style ${name}`);
}
if (styleWrites.length) {
  assert.ok(styleWrites.some(([name]) => name === "color-scheme"), "bridge did not mirror color-scheme");
}
const source = await readFile(process.argv[2]);
await import("data:text/javascript;base64," + source.toString("base64"));
for (let i = 0; i < 20; i++) await Promise.resolve();
// One all-groups stream feeds the records page (filtered locally) and the overview badge on every tab.
assert.deepEqual(subscriptions[0].params, {all_groups: "true"});
assert.equal(elements["live-status"].textContent, "实时 · 已连接");
assert.equal(elements["live-status"].attributes["data-tone"], "success");
const before = elements["records-body"].children[0];
const messageRequests = requests.filter((r) => r.endpoint === "messages").length;
post({kind: "sse_message", subscriptionId: subscriptions[0].subscriptionId, eventType: "message",
  data: JSON.stringify({...row, id: 2, status: "failed"})});
assert.notEqual(elements["records-body"].children[0], before);
assert.equal(elements["records-body"].children.length, 2);
assert.equal(elements["records-body"].children[0].children[1].children[0].textContent, "失败");
assert.equal(requests.filter((r) => r.endpoint === "messages").length, messageRequests);
post({kind: "sse_message", subscriptionId: subscriptions[0].subscriptionId, eventType: "message",
  data: JSON.stringify({...row, id: 3, message_id: "new", status: "started"})});
assert.equal(elements["records-body"].children.length, 4);
assert.equal(elements["records-body"].children[0].attributes["aria-label"], "查看消息 new 的详情");
assert.equal(elements["records-body"].children[2].attributes["aria-label"], "查看消息 m 的详情");
const unchanged = elements["records-body"].children[0];
elements["records-body"].children[2].handlers.click[0]();
assert.equal(elements["records-body"].children[3].hidden, false);
post({kind: "sse_message", subscriptionId: subscriptions[0].subscriptionId, eventType: "message",
  data: JSON.stringify({...row, id: 4, status: "no_action"})});
assert.equal(elements["records-body"].children[0].attributes["aria-label"], "查看消息 m 的详情");
assert.equal(elements["records-body"].children[1].hidden, false);
assert.equal(elements["records-body"].children[2], unchanged);
if (closeMode) {
  // A bridge that forwards closed must reconnect at once, without waiting for
  // the heartbeat watchdog.
  post({kind: "sse_state", subscriptionId: subscriptions[0].subscriptionId, state: "closed"});
  await tick(1);
  assert.equal(subscriptions.length, 2);
  assert.ok(statusHistory.slice(1).includes("实时 · 重连中"));
  assert.equal(elements["live-status"].textContent, "实时 · 已连接");
  post({kind: "sse_state", subscriptionId: subscriptions[1].subscriptionId, state: "closed"});
  await tick(1);
} else {
  // A silent bridge sends nothing, so the heartbeat watchdog must notice. Only
  // post a closed state when the bridge ignores it, as AstrBot 4.29.3 does.
  if (!bridgeForwardsClose) post({kind: "sse_state", subscriptionId: subscriptions[0].subscriptionId, state: "closed"});
  await tick(50000);
  assert.equal(subscriptions.length, 2);
  assert.ok(statusHistory.slice(1).includes("实时 · 重连中"));
  assert.equal(elements["live-status"].textContent, "实时 · 已连接");
  if (!bridgeForwardsClose) post({kind: "sse_state", subscriptionId: subscriptions[1].subscriptionId, state: "closed"});
  await tick(50000);
}
assert.equal(elements["live-status"].textContent, "已断开, 使用轮询");
assert.equal(elements["live-status"].attributes["data-tone"], "warning");
const prior = requests.filter((r) => r.endpoint === "messages").length;
await tick(5000);
assert.ok(requests.filter((r) => r.endpoint === "messages").length > prior);
document.hidden = true;
dispatch("visibilitychange");
const hiddenRequests = requests.filter((r) => r.endpoint === "messages").length;
await tick(10000);
assert.equal(requests.filter((r) => r.endpoint === "messages").length, hiddenRequests);
document.hidden = false;
dispatch("visibilitychange");
for (let i = 0; i < 20; i++) await Promise.resolve();
assert.equal(subscriptions.length, 3);
dispatch("pagehide");

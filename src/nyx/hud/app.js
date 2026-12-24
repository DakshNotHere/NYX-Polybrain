"use strict";

// Evidence is always plain text. No HTML rendering of model or file contents.
const $ = id => document.getElementById(id);
const id = () => crypto.randomUUID();
const pretty = obj => JSON.stringify(obj, null, 2);
const key = "nyx-hud-v2-session";
let auth = JSON.parse(sessionStorage.getItem(key) || "null");
let state = {}, cursor = 0, stream, partial, pending, busy = false;
let session = sessionStorage.getItem("nyx-chat") || "main";
let tab = "Overview", offset = 0, turnOffset = 0, snapshot = 0, timer;
const sections = {
  Overview: "status", Intentions: "intentions", Findings: "findings",
  Inbox: "deliveries", Memory: "memories", Runs: "runs", Tools: "actions",
  Identity: "profiles", Reviews: "reviews", Steps: "checkpoints"
};
function node(tag, text, classes) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (classes) el.className = classes;
  return el;
}
function action(label, fn, classes) {
  const el = node("button", label, classes);
  el.type = "button";
  el.onclick = async () => {
    el.disabled = true;
    try { await fn(); }
    catch (e) { notify(e.message); }
    finally { el.disabled = false; }
  };
  return el;
}
function notify(message) {
  const box = $("modal").open ? $("dialog-error") :
    (!$("pairing").hidden ? $("pair-error") : $("notice"));
  (box.querySelector("span") || box).textContent = message;
  box.hidden = false;
}
function modal(title, ...elements) {
  $("dialog-title").textContent = title;
  $("dialog-content").replaceChildren(...elements);
  $("dialog-error").hidden = true;
  if (!$("modal").open) $("modal").showModal();
}
function confirmAction(title, description, label, fn, risky = false) {
  modal(title, node("p", description), action(label, async () => {
    await fn();
    $("modal").close();
  }, risky ? "danger" : "primary"));
}
function editor(title, description, value, submit, fn, large = false) {
  const field = node(large ? "textarea" : "input");
  field.setAttribute("aria-label", title);
  if (large) field.rows = 12;
  field.value = value;
  modal(title, node("p", description), field, action(submit, () => fn(field.value.trim()), "primary"));
  field.select();
}
$("dismiss").onclick = () => $("modal").close();
$("modal").onclose = () => $("dialog-content").replaceChildren();
$("notice").querySelector("button").onclick = () => { $("notice").hidden = true; };

function unpair() {
  auth = null;
  sessionStorage.removeItem(key);
  stream?.abort();
  $("modal").close();
  $("pairing").hidden = false;
  $("workspace").hidden = true;
  ["turns","data","partial"].forEach(k => $(k).replaceChildren());
  $("message").value = "";
  cursor = 0;
  partial = pending = null;
  state = {};
  snapshot++;
}
async function api(path, body, method = body ? "POST" : "GET", signal) {
  const headers = {};
  if (auth) headers.Authorization = "Bearer " + auth.token;
  if (body) {
    headers["Content-Type"] = "application/json";
    if (auth) headers["X-Nyx-CSRF"] = auth.csrf;
  }
  const response = await fetch("/v1/" + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined, signal,
    credentials: "omit", mode: "same-origin", redirect: "error"
  });
  if (!response.ok) {
    if (response.status === 401) unpair();
    const error = await response.json().catch(() => ({}));
    const reasons = {
      state_conflict: "State changed. Refresh and try again.",
      pair_required: "The runtime restarted. Enter the new pairing code.",
      pair_refused: "That code is incorrect or has already been used.",
      invalid_input: "Check the input and try again.",
      scope_denied: "This operation is outside the current permissions.",
      not_found: "This record is no longer available."
    };
    throw new Error(reasons[error.code] || "Request failed (" + response.status + ").");
  }
  return signal ? response : response.json();
}
async function change(path, body = {}, method = "POST") {
  const result = await api(path, { request_id: id(), ...body }, method);
  refreshSoon();
  return result;
}

function connection(online) {
  $("connection").classList.toggle("up", online);
  $("connection").textContent = online ? (state.mode || "Connected") : "Reconnecting";
  $("pause").disabled = !online || state.revision === undefined;
  $("stop").disabled = $("pause").disabled || state.mode === "stopped";
  $("send").disabled = !online || busy || state.mode === "stopped";
}
function renderStatus(status) {
  state = status;
  const demo = state.profile === "demo";
  $("profile").textContent = demo ? "Demo · simulated" :
    (state.profile === "live" ? "Live · local" : "Provider unknown");
  $("profile").classList.toggle("live", state.profile === "live");
  const paused = ["paused", "stopped"].includes(state.mode);
  $("pause").textContent = paused ? "Resume" : "Pause";
  $("pause").title = paused ? "Resume processing" : "Pause background work";
  $("chat-model").textContent = String(state.models?.conversation ?? "Model unavailable");
  $("welcome").textContent = demo ?
    "Demo replies are simulated. Inspect each step as the runtime works." :
    "Ask a question or pick up an earlier topic.";
  connection(true);
}
$("pause").onclick = async () => {
  const action = ["paused", "stopped"].includes(state.mode) ? "resume" : "pause";
  $("pause").disabled = true;
  try { await change("controls", { action, revision: state.revision }); }
  catch (e) { notify(e.message); refreshSoon(); }
};
$("stop").onclick = () => confirmAction(
  "Stop NYX?", "This stops chat and background work. Start the runtime again and select Resume to continue.",
  "Stop runtime", async () => {
    await api("controls", { request_id: id(), action: "stop", revision: state.revision });
    unpair();
    notify("Stop requested. Start NYX again to reconnect.");
  }, true
);
const toneKey = () => "nyx-tone-" + session;
$("tone").value = sessionStorage.getItem(toneKey()) || "";
$("tone").onchange = () => sessionStorage.setItem(toneKey(), $("tone").value);
$("session").onclick = () => editor("Open session",
  "Enter an existing session name or choose a new name. Use letters, numbers, dots, colons, hyphens or underscores.",
  session, "Open", name => {
    if (!/^[\w.:-]{1,128}$/.test(name)) throw new Error("Choose a valid session name.");
    session = name;
    $("tone").value = sessionStorage.getItem(toneKey()) || "";
    sessionStorage.setItem("nyx-chat", session);
    turnOffset = 0;
    partial = null;
    $("modal").close();
    $("turns").replaceChildren();
    refreshSoon();
  });

function references(record) {
  const group = node("div", undefined, "group");
  if (!Array.isArray(record.refs)) return group;
  for (const ref of record.refs) {
    if (typeof ref !== "string") continue;
    group.append(action("Source " + ref.slice(0, 8), async () => {
      const row = await api("sources/" + encodeURIComponent(ref));
      modal("Source record", node("p", row.text || ""), node("pre", pretty(row)));
    }));
  }
  return group;
}
function turn(record) {
  const user = record.role === "user";
  const el = node("article", undefined, user ? "turn user" : "turn");
  el.append(node("strong", user ? "You" : "NYX", "label"), node("p", record.text));
  if (record.status && !["final","complete","completed"].includes(record.status)) {
    el.append(node("small", record.status));
  }
  el.append(references(record));
  return el;
}
function atBottom() {
  const scroll = $("transcript");
  return scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 90;
}
function renderPartial(stick) {
  const show = partial && partial.session === session && turnOffset === 0;
  $("partial").hidden = !show;
  $("partial").replaceChildren(...(show ? [turn({ text: partial.text })] : []));
  $("empty").hidden = Boolean(show || $("turns").childElementCount);
  if (stick) $("transcript").scrollTop = $("transcript").scrollHeight;
}
function renderChat(items) {
  const stick = atBottom() || !$("turns").childElementCount;
  const pager = $("older");
  pager.replaceChildren();
  if (items.length === 50) pager.append(action("Earlier", () => { turnOffset += 50; refreshSoon(); }));
  if (turnOffset) pager.append(action("Newer", () => { turnOffset -= 50; refreshSoon(); }));
  if (partial && items.some(row => row.id === partial.id && row.status !== "partial")) partial = null;
  const visible = items.filter(row => row.id !== partial?.id);
  $("turns").replaceChildren(...visible.map(turn));
  $("session").textContent = session;
  renderPartial(stick);
}
$("message").onkeydown = e => {
  if (!e.isComposing && e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (!$("send").disabled) $("composer").requestSubmit();
  }
};
$("composer").onsubmit = async e => {
  e.preventDefault();
  const text = $("message").value.trim();
  if (!text || busy) return;
  busy = $("send").disabled = true;
  const tone = $("tone").value || undefined;
  if (pending?.text !== text || pending.session !== session || pending.tone !== tone) pending = { session, tone, text, request_id: id() };
  try {
    await api("turns", pending);
    pending = null;
    if ($("message").value.trim() === text) $("message").value = "";
    turnOffset = 0;
    $("transcript").scrollTop = $("transcript").scrollHeight;
    refreshSoon();
  } catch (err) { notify(err.message); }
  finally {
    busy = false;
    $("send").disabled = state.mode === "stopped";
    $("message").focus();
  }
};

function selectTab(name) {
  tab = name;
  offset = 0;
  for (const el of $("tabs").children) el.setAttribute("aria-pressed", String(el.textContent === tab));
  $("data").replaceChildren(node("p", "Loading…"));
  $("data").scrollTop = 0;
  refreshSoon();
}
for (const name of Object.keys(sections)) $("tabs").append(action(name, () => selectTab(name)));
$("inbox").onclick = () => {
  selectTab("Inbox");
  $("inspector").scrollIntoView();
};

async function editMemory(row, kind, text) {
  const path = "memories/" + encodeURIComponent(row.id) + "/" + kind;
  const { affected } = await change(path, { preview: true, text });
  const forget = kind === "forget";
  const title = forget ? "Forget memory?" : "Save correction?";
  confirmAction(title,
    "Affected records\n" + affected.join("\n") +
    "\n\nSource files, existing exports and database backups may still contain earlier content.",
    forget ? "Forget" : "Save correction", () => change(path, { preview: false, text }), forget);
}
function intentionActions(row, buttons) {
  const path = "intentions/" + encodeURIComponent(row.id);
  const edit = (action, priority) => change(path, { revision: row.revision, action, priority }, "PATCH");
  if (["completed","cancelled","archived"].includes(row.status)) return;
  if (["blocked","paused"].includes(row.status)) buttons.append(action("Resume", () => edit("resume")));
  else buttons.append(action("Pause", () => edit("pause")));
  buttons.append(action("Priority", () => editor(
    "Set priority", "Choose a whole number from 0 to 10.", row.priority, "Apply", async value => {
      if (!/^(\d|10)$/.test(value)) throw new Error("Choose a priority from 0 to 10.");
      await edit("reprioritize", Number(value));
      $("modal").close();
    }
  )));
  buttons.append(action("Cancel", () => confirmAction(
    "Cancel investigation?", row.title, "Cancel investigation", () => edit("cancel"), true
  ), "danger"));
}
function identityActions(row, buttons) {
  buttons.append(action("Edit new version", () => editor(
    "New identity profile", "Edit this JSON and include its provenance. Activate separately after review.",
    pretty(row.profile), "Save draft", async value => {
      const profile = JSON.parse(value);
      await change("profiles", { profile });
      $("modal").close();
    }, true
  )));
  if (!row.active) buttons.append(action("Activate", () => confirmAction(
    "Activate this profile?", pretty(row.profile), "Activate",
    () => change("profiles/" + encodeURIComponent(row.id) + "/activate")
  )));
}
function detail(row, expanded) {
  const el = node("details");
  el.open = expanded.has(String(row.id));
  el.dataset.key = row.id;
  const title = row.title || row.conclusion || row.defect || row.decision || row.text || row.tool || row.model ||
    (row.profile ? "Profile v" + row.revision : row.id);
  const summary = node("summary", title.length > 105 ? title.slice(0, 105) + "…" : title);
  const tags = [row.role, row.status, row.kind, row.active ? "Active" : null,
    row.priority != null ? "Priority " + row.priority : null, row.origin];
  summary.append(node("small", tags.filter(Boolean).join(" · ")));
  const buttons = node("div", undefined, "group");
  if (tab === "Intentions" && row.status !== "stale") intentionActions(row, buttons);
  if (tab === "Identity") identityActions(row, buttons);
  if (tab === "Inbox" && row.status === "pending") buttons.append(
    action("Acknowledge", () => change("deliveries/" + encodeURIComponent(row.id) + "/ack"))
  );
  if (tab === "Memory") buttons.append(
    action("Correct", () => editor("Correction", "Review the changes before saving.",
      row.text, "Preview", text => editMemory(row, "correct", text), true)),
    action("Forget", () => editMemory(row, "forget"), "danger")
  );
  el.append(summary, buttons);
  const { text, conclusion, ...rest } = row;
  if (text || conclusion) el.append(node("p", text || conclusion));
  el.append(references(row), node("pre", pretty(rest)));
  return el;
}
function fields(title, values) {
  const dl = node("dl");
  for (const [k,v] of Object.entries(values)) {
    const dd = node("dd");
    dd.append(typeof v === "object" && v ? node("pre", pretty(v)) : String(v ?? "Unavailable"));
    dl.append(node("dt", k.replaceAll("_", " ")), dd);
  }
  return [node("strong", title, "label"), dl];
}
function renderData(items) {
  const panel = $("data");
  const scroll = panel.scrollTop;
  const expanded = new Set(Array.from(panel.querySelectorAll("details[open]"), r => r.dataset.key));
  const { models, ...rest } = state;
  if (tab === "Overview") {
    panel.replaceChildren(...fields("Model assignments", models || {}), ...fields("Runtime", rest));
  } else {
    panel.replaceChildren(...items.map(row => detail(row, expanded)));
    if (!items.length) panel.append(node("p", "No records here yet."));
    const pager = node("div", undefined, "group");
    if (offset) pager.append(action("Previous", () => { offset -= 50; refreshSoon(); }));
    if (items.length === 50) pager.append(action("Next", () => { offset += 50; refreshSoon(); }));
    panel.append(pager);
  }
  panel.scrollTop = scroll;
}

function refreshSoon() {
  if (!timer) timer = setTimeout(() => { timer = null; refresh(); }, 80);
}
async function refresh() {
  if (!auth) return;
  const generation = ++snapshot;
  const page = sections[tab];
  try {
    const status = await api("status");
    if (generation !== snapshot) return;
    renderStatus(status);
    if (status.mode === "stopped") {
      $("data").replaceChildren(node("p", "Select Resume to start processing."));
      return;
    }
    const [chat, inbox, data] = await Promise.all([
      api("turns?session=" + encodeURIComponent(session) + "&offset=" + turnOffset),
      api("deliveries"),
      page !== "status" ? api(page + "?offset=" + offset) : { items: [] }
    ]);
    if (generation !== snapshot || page !== sections[tab]) return;
    renderChat(chat.items);
    renderData(data.items);
    const count = inbox.items.filter(row => row.status === "pending").length;
    $("pending").hidden = !count;
    $("inbox").textContent = count + (count === 1 ? " new result" : " new results") + " · Open inbox →";
  } catch (e) {
    if (generation === snapshot) {
      connection(false);
      notify(e.message);
    }
  }
}
function handleEvent(frame) {
  if (frame.startsWith(":")) return;
  if (frame.startsWith("event: unavailable")) throw new Error("Events unavailable");
  if (frame.startsWith("event: snapshot")) {
    partial = null;
    refreshSoon();
    return;
  }
  const data = frame.split("\n").find(line => line.startsWith("data: "));
  if (!data) return;
  const event = JSON.parse(data.slice(6));
  cursor = event.id;
  if (event.type === "delta" && event.data.session === session) {
    partial = event.data;
    renderPartial(atBottom());
  } else {
    refreshSoon();
  }
}
async function listen() {
  stream?.abort();
  const controller = new AbortController();
  stream = controller;
  const { signal } = controller;
  while (auth && !signal.aborted) {
    try {
      const response = await api("events?cursor=" + cursor, null, "GET", signal);
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      refreshSoon();
      while (!signal.aborted) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += value;
        const frames = buffer.split("\n\n");
        buffer = frames.pop();
        frames.forEach(handleEvent);
      }
    } catch {
      if (!signal.aborted) connection(false);
    }
    if (signal.aborted) return;
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
}
function connect() {
  $("pairing").hidden = true;
  $("workspace").hidden = false;
  $("notice").hidden = $("pair-error").hidden = true;
  selectTab("Overview");
  listen();
}
$("refresh").onclick = refreshSoon;
$("pair-form").onsubmit = async e => {
  e.preventDefault();
  const submit = e.currentTarget.querySelector("button");
  submit.disabled = true;
  try {
    auth = await api("pair", { code: $("code").value.trim() });
    sessionStorage.setItem(key, JSON.stringify(auth));
    connect();
  } catch (err) { notify(err.message); }
  finally { $("code").value = ""; submit.disabled = false; }
};
if (auth) connect();

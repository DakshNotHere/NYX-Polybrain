"use strict";

// Evidence and model outputs are strictly rendered as plain text via safe DOM APIs.

const $ = (id) => document.getElementById(id);
const uid = () => crypto.randomUUID();
const pretty = (obj) => JSON.stringify(obj, null, 2);

const SESSION_KEY = "nyx-hud-v2-session";
const LAYOUT_KEY = "nyx-hud-v2-layout";

let auth = readJson(sessionStorage, SESSION_KEY);
let state = {};
let cursor = 0;
let stream = null;
let partial = null;
let pending = null;
let busy = false;
let restarting = false;
let session = sessionStorage.getItem("nyx-chat") || "main";
let tab = "Overview";
let offset = 0;
let turnOffset = 0;
let snapshot = 0;
let refreshTimer = null;
let simPreview = false;
let showNativeBrainUi = false;
let brainReady = false;
let accentSyncTimer = null;

// Live event pulse memory (never fabricated; decays back to real idle state).
const regionActivity = Object.create(null);
const pathActivity = Object.create(null);
let lastEventTime = 0;

const sections = {
  Overview: "status",
  Intentions: "intentions",
  Findings: "findings",
  Inbox: "deliveries",
  Memory: "memories",
  Runs: "runs",
  Tools: "actions",
  Identity: "profiles",
  Reviews: "reviews",
  Steps: "checkpoints",
};

const ROLE_TO_REGION = {
  conversation: "conversational",
  dialogue: "conversational",
  coordinator: "coordinator",
  reasoning: "reasoning",
  reflection: "reflection",
  research: "research",
  planning: "planning",
  synthesis: "coordinator",
  memory: "memory",
  intentions: "intentions",
  scheduler: "scheduler",
};

function readJson(store, key) {
  try {
    return JSON.parse(store.getItem(key) || "null");
  } catch {
    return null;
  }
}

function el(tag, text, classes) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (classes) node.className = classes;
  return node;
}

function actionBtn(label, fn, classes = "btn ghost") {
  const btn = el("button", label, classes);
  btn.type = "button";
  btn.onclick = async () => {
    btn.disabled = true;
    try {
      await fn();
    } catch (err) {
      notify(err.message);
    } finally {
      btn.disabled = false;
    }
  };
  return btn;
}

function notify(message) {
  const modalEl = $("modal");
  if (modalEl.open) {
    $("dialog-error").textContent = message;
    $("dialog-error").hidden = false;
    return;
  }
  if (!$("pairing").hidden) {
    $("pair-error").textContent = message;
    $("pair-error").hidden = false;
    return;
  }
  $("notice-text").textContent = message;
  $("notice").hidden = false;
}

function openModal(title, ...nodes) {
  $("dialog-title").textContent = title;
  $("dialog-content").replaceChildren(...nodes);
  $("dialog-error").hidden = true;
  if (!$("modal").open) $("modal").showModal();
}

function confirmAction(title, description, label, fn, risky = false) {
  openModal(
    title,
    el("p", description),
    actionBtn(
      label,
      async () => {
        await fn();
        $("modal").close();
      },
      risky ? "btn danger" : "btn primary"
    )
  );
}

function openEditor(title, description, value, submitLabel, fn, large = false) {
  const field = el(large ? "textarea" : "input");
  field.setAttribute("aria-label", title);
  if (large) field.rows = 12;
  field.value = value;
  openModal(
    title,
    el("p", description),
    field,
    actionBtn(submitLabel, () => fn(field.value.trim()), "btn primary")
  );
  field.select();
}

$("dismiss").onclick = () => $("modal").close();
$("modal").onclose = () => $("dialog-content").replaceChildren();
$("notice-close").onclick = () => { $("notice").hidden = true; };

/* ---------- Panel Layout Persistence (UI preference only, no secrets) ---------- */

const layout = Object.assign(
  { chat: true, inspector: true },
  readJson(localStorage, LAYOUT_KEY) || {}
);
if (window.innerWidth < 1020) {
  layout.inspector = false;
}

function applyLayout() {
  $("chat-dock").classList.toggle("collapsed", !layout.chat);
  $("inspector-dock").classList.toggle("collapsed", !layout.inspector);
  $("toggle-chat").classList.toggle("on", layout.chat);
  $("toggle-chat").setAttribute("aria-pressed", String(layout.chat));
  $("toggle-inspector").classList.toggle("on", layout.inspector);
  $("toggle-inspector").setAttribute("aria-pressed", String(layout.inspector));
  try {
    localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
  } catch { /* ignore */ }
}

$("toggle-chat").onclick = () => {
  layout.chat = !layout.chat;
  if (window.innerWidth <= 820 && layout.chat) layout.inspector = false;
  applyLayout();
};
$("toggle-inspector").onclick = () => {
  layout.inspector = !layout.inspector;
  if (window.innerWidth <= 820 && layout.inspector) layout.chat = false;
  applyLayout();
};
applyLayout();

/* ---------- Menu Popover ---------- */

const menuBtn = $("menu-btn");
const menuPop = $("menu-pop");

function setMenuOpen(open) {
  menuPop.hidden = !open;
  menuBtn.setAttribute("aria-expanded", String(open));
}

menuBtn.onclick = (e) => {
  e.stopPropagation();
  setMenuOpen(menuPop.hidden);
};
document.addEventListener("click", (e) => {
  if (!menuPop.hidden && !menuPop.contains(e.target) && e.target !== menuBtn) {
    setMenuOpen(false);
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") setMenuOpen(false);
});

$("menu-creds").onclick = () => {
  setMenuOpen(false);
  openModal(
    "Remembered access code",
    el(
      "p",
      "Your personal access code is stored securely in Windows Credential Manager under \"NYX-Polybrain:AccessCode\" and is never saved inside this browser or repository."
    ),
    el(
      "p",
      "To update or clear the remembered code, right-click the NYX icon in the Windows system tray and choose \"Manage Access Code…\" or \"Clear Saved Access Code\", or run:"
    ),
    el("pre", "NYX.exe --credentials\nNYX.exe --clear-credentials"),
    actionBtn("Close", () => $("modal").close(), "btn primary")
  );
};

$("menu-unpair").onclick = () => {
  setMenuOpen(false);
  unpair();
};

$("menu-native-brain").onclick = () => {
  showNativeBrainUi = !showNativeBrainUi;
  $("menu-native-brain").textContent = showNativeBrainUi
    ? "Hide native brain controls"
    : "Show native brain controls";
  syncBrainChromeVisibility();
  setMenuOpen(false);
};

/* ---------- Unmodified Brain Visualization Bridge ---------- */

const brainFrame = $("brain-frame");

function getVis() {
  try {
    return brainFrame.contentWindow?.NYX_POLYBRAIN_VIS || null;
  } catch {
    return null;
  }
}

function getBrainDoc() {
  try {
    return brainFrame.contentDocument || null;
  } catch {
    return null;
  }
}

function syncBrainChromeVisibility() {
  const doc = getBrainDoc();
  if (!doc) return;
  const brand = doc.getElementById("brand");
  const controls = doc.getElementById("controls");
  const display = showNativeBrainUi ? "" : "none";
  if (brand) brand.style.display = display;
  if (controls) controls.style.display = display;
}

function syncAccentFromBrain() {
  const doc = getBrainDoc();
  if (!doc) return;
  const accent = getComputedStyle(doc.documentElement).getPropertyValue("--accent").trim();
  const line = getComputedStyle(doc.documentElement).getPropertyValue("--line").trim();
  const lineHot = getComputedStyle(doc.documentElement).getPropertyValue("--line-hot").trim();
  if (accent && /^#[0-9a-fA-F]{6}$/.test(accent)) {
    document.documentElement.style.setProperty("--accent", accent);
    document.documentElement.style.setProperty("--accent-glow", accent + "3d");
    document.documentElement.style.setProperty("--accent-soft", accent + "2b");
    document.documentElement.style.setProperty("--accent-bubble", accent + "21");
  }
  if (line) document.documentElement.style.setProperty("--line", line);
  if (lineHot) document.documentElement.style.setProperty("--line-hot", lineHot);
  const colorPanel = doc.getElementById("color-panel");
  const tunePanel = doc.getElementById("tune-panel");
  const mapDrawer = doc.getElementById("map-drawer");
  const btnLabels = doc.getElementById("btn-labels");
  const btnPaths = doc.getElementById("btn-paths");
  const btnCinema = doc.getElementById("btn-cinema");
  if (colorPanel) $("brain-color").classList.toggle("on", !colorPanel.hidden);
  if (tunePanel) $("brain-tune").classList.toggle("on", !tunePanel.hidden);
  if (mapDrawer) $("brain-map").classList.toggle("on", !mapDrawer.hidden);
  if (btnLabels) $("brain-labels").classList.toggle("on", btnLabels.classList.contains("on"));
  if (btnPaths) $("brain-paths").classList.toggle("on", btnPaths.classList.contains("on"));
  if (btnCinema) $("brain-cinema").classList.toggle("on", btnCinema.classList.contains("on"));
}

function updateBrainSourceBadge() {
  const badge = $("brain-source");
  const simBtn = $("brain-sim");
  const pulseBtn = $("brain-pulse");
  if (simPreview) {
    badge.textContent = "Simulated preview";
    badge.className = "chip chip-sim";
    simBtn.classList.add("on");
    pulseBtn.hidden = false;
  } else {
    badge.textContent = state.profile === "live" ? "Live events" : "Demo events";
    badge.className = state.profile === "live" ? "chip chip-live" : "chip chip-sim";
    simBtn.classList.remove("on");
    pulseBtn.hidden = true;
  }
}

function buildTruthfulSnapshot() {
  const pausedOrStopped = ["paused", "stopped"].includes(state.mode);
  const now = performance.now();
  const activeRegions = {
    user: pausedOrStopped ? 0.08 : 0.14,
    conversational: pausedOrStopped ? 0.10 : 0.18,
    coordinator: pausedOrStopped ? 0.12 : 0.24,
    reasoning: pausedOrStopped ? 0.08 : 0.12,
    reflection: pausedOrStopped ? 0.08 : 0.12,
    research: pausedOrStopped ? 0.08 : 0.12,
    planning: pausedOrStopped ? 0.08 : 0.12,
    memory: pausedOrStopped ? 0.10 : 0.18,
    intentions: pausedOrStopped ? 0.10 : 0.16,
    scheduler: pausedOrStopped ? 0.10 : 0.20,
  };
  if (state.worker && state.worker !== "idle") {
    const mapped = ROLE_TO_REGION[state.worker] || "coordinator";
    activeRegions[mapped] = 0.88;
    activeRegions.coordinator = 0.78;
    activeRegions.scheduler = 0.64;
  }
  for (const [regionId, entry] of Object.entries(regionActivity)) {
    const age = (now - entry.ts) / 1000;
    const strength = entry.value * Math.exp(-age / 2.8);
    if (strength < 0.02) {
      delete regionActivity[regionId];
    } else if (regionId in activeRegions) {
      activeRegions[regionId] = Math.max(activeRegions[regionId], strength);
    }
  }
  const hasRealActivity = Object.keys(regionActivity).length > 0 || (state.worker && state.worker !== "idle");
  const mode = pausedOrStopped ? "idle" : hasRealActivity ? "dialogue" : "idle";
  return { mode, activeRegions, pathways: { ...pathActivity } };
}

function pushBrainSnapshot() {
  if (simPreview) return;
  const vis = getVis();
  if (!vis) return;
  vis.setSourceLabel("live");
  vis.applyStateSnapshot(buildTruthfulSnapshot());
}

function pulseBrainRegion(regionId, value = 0.92, fromId = null) {
  if (!regionId) return;
  regionActivity[regionId] = { value, ts: performance.now() };
  lastEventTime = performance.now();
  if (simPreview) return;
  const vis = getVis();
  if (!vis) return;
  pushBrainSnapshot();
  if (fromId && fromId !== regionId) {
    vis.emitSignal({ from: fromId, to: regionId, intensity: 1.0, speed: 0.9 });
  } else {
    vis.triggerWave(regionId, { amp: 0.72, speed: 2.2, width: 0.42 });
  }
}

function mapRuntimeEventToBrain(event) {
  const type = event.type || "event";
  const data = event.data || {};
  let label = type;

  if (type === "delta") {
    label = "stream · conversation";
    pulseBrainRegion("conversational", 0.95, "coordinator");
    pulseBrainRegion("user", 0.75);
  } else if (type === "queued") {
    const kind = data.kind_name || "task";
    label = "queued · " + kind;
    pulseBrainRegion(kind === "chat" ? "conversational" : "scheduler", 0.85, "coordinator");
  } else if (type === "claimed") {
    label = "claimed · task";
    pulseBrainRegion("coordinator", 0.9, "scheduler");
  } else if (type === "run") {
    const role = data.role || "coordinator";
    const target = ROLE_TO_REGION[role] || "coordinator";
    label = "run · " + role + (data.model ? " · " + data.model : "");
    pulseBrainRegion(target, 1.0, "coordinator");
  } else if (type === "run_end") {
    label = "run done · " + (data.status || "ok");
    pulseBrainRegion("coordinator", 0.65);
  } else if (type === "checkpoint") {
    label = "checkpoint · " + (data.decision || data.status || "done");
    pulseBrainRegion("memory", 0.88, "coordinator");
  } else if (type === "accepted") {
    label = "intention accepted";
    pulseBrainRegion("intentions", 0.95, "coordinator");
  } else if (type === "index") {
    label = "memory indexed";
    pulseBrainRegion("memory", 0.8);
  } else if (type === "mutation") {
    const res = data.resource || "state";
    label = "update · " + res;
    if (res === "turns") pulseBrainRegion("user", 0.9, "conversational");
    else if (res === "memories") pulseBrainRegion("memory", 0.9, "coordinator");
    else if (res === "intentions") pulseBrainRegion("intentions", 0.9, "coordinator");
    else if (res === "profiles") pulseBrainRegion("reflection", 0.85, "coordinator");
    else pulseBrainRegion("coordinator", 0.8);
  } else if (type === "released" || type === "preempt") {
    label = type + (data.reason ? " · " + data.reason : "");
    pulseBrainRegion("scheduler", 0.72);
  }

  $("activity-text").textContent = label;
  $("activity-chip").hidden = false;
}

brainFrame.addEventListener("load", () => {
  brainReady = true;
  syncBrainChromeVisibility();
  syncAccentFromBrain();
  if (!simPreview && auth) {
    pushBrainSnapshot();
  }
  updateBrainSourceBadge();
  clearInterval(accentSyncTimer);
  accentSyncTimer = setInterval(() => {
    syncAccentFromBrain();
    if (!simPreview && auth && lastEventTime > 0) {
      pushBrainSnapshot();
    }
  }, 500);
});

// Bottom brain control pill bindings
document.querySelectorAll("[data-brain-view]").forEach((btn) => {
  btn.onclick = () => {
    const vis = getVis();
    if (!vis) return;
    vis.setPresetView(btn.dataset.brainView, false);
    document.querySelectorAll("[data-brain-view]").forEach((b) =>
      b.classList.toggle("on", b === btn)
    );
  };
});

$("brain-labels").onclick = function () {
  const doc = getBrainDoc();
  doc?.getElementById("btn-labels")?.click();
  this.classList.toggle("on");
};

$("brain-paths").onclick = function () {
  const doc = getBrainDoc();
  doc?.getElementById("btn-paths")?.click();
  this.classList.toggle("on");
};

$("brain-cinema").onclick = function () {
  const doc = getBrainDoc();
  doc?.getElementById("btn-cinema")?.click();
  this.classList.toggle("on");
};

$("brain-map").onclick = function () {
  const doc = getBrainDoc();
  const drawer = doc?.getElementById("map-drawer");
  const willOpen = drawer ? drawer.hidden : !this.classList.contains("on");
  if (willOpen && layout.chat) {
    layout.chat = false;
    applyLayout();
  }
  doc?.getElementById("btn-map")?.click();
  this.classList.toggle("on", willOpen);
};

$("brain-color").onclick = function () {
  const doc = getBrainDoc();
  const panel = doc?.getElementById("color-panel");
  const willOpen = panel ? panel.hidden : !this.classList.contains("on");
  if (willOpen && layout.inspector) {
    layout.inspector = false;
    applyLayout();
  }
  doc?.getElementById("btn-color-lab")?.click();
  this.classList.toggle("on", willOpen);
  $("brain-tune").classList.remove("on");
};

$("brain-tune").onclick = function () {
  const doc = getBrainDoc();
  const panel = doc?.getElementById("tune-panel");
  const willOpen = panel ? panel.hidden : !this.classList.contains("on");
  if (willOpen && layout.inspector) {
    layout.inspector = false;
    applyLayout();
  }
  doc?.getElementById("btn-tune-lab")?.click();
  this.classList.toggle("on", willOpen);
  $("brain-color").classList.remove("on");
};

$("brain-sim").onclick = () => {
  simPreview = !simPreview;
  const vis = getVis();
  if (vis) {
    if (simPreview) {
      vis.setMode("auto");
      vis.setSourceLabel("simulated");
    } else {
      pushBrainSnapshot();
    }
  }
  updateBrainSourceBadge();
};

$("brain-pulse").onclick = () => {
  if (!simPreview) return;
  getVis()?.triggerCascade("conversational");
};

/* ---------- Auth & API Layer (same loopback contract as classic HUD) ---------- */

function unpair() {
  auth = null;
  sessionStorage.removeItem(SESSION_KEY);
  stream?.abort();
  $("modal").close();
  setMenuOpen(false);
  $("pairing").hidden = false;
  $("workspace").hidden = true;
  $("activity-chip").hidden = true;
  ["turns", "data", "partial"].forEach((k) => $(k).replaceChildren());
  $("message").value = "";
  cursor = 0;
  partial = pending = null;
  state = {};
  lastEventTime = 0;
  for (const k of Object.keys(regionActivity)) delete regionActivity[k];
  for (const k of Object.keys(pathActivity)) delete pathActivity[k];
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
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
    signal,
    credentials: "omit",
    mode: "same-origin",
    redirect: "error",
  });
  if (!response.ok) {
    if (response.status === 401 && !restarting) unpair();
    const error = await response.json().catch(() => ({}));
    const reasons = {
      state_conflict: "State changed. Refresh and try again.",
      pair_required: "The runtime restarted. Re-open NYX.exe or enter your access code.",
      pair_refused: "That code or launch ticket is incorrect or already used.",
      invalid_input: "Check the input and try again.",
      scope_denied: "This operation is outside the current permissions.",
      not_found: "This record is no longer available.",
    };
    throw new Error(reasons[error.code] || "Request failed (" + response.status + ").");
  }
  return signal ? response : response.json();
}

async function change(path, body = {}, method = "POST") {
  const result = await api(path, { request_id: uid(), ...body }, method);
  refreshSoon();
  return result;
}

/* ---------- Status & Controls ---------- */

function setConnection(online) {
  const pill = $("connection");
  pill.classList.toggle("up", online && state.mode !== "paused" && state.mode !== "stopped");
  pill.classList.toggle("paused", online && (state.mode === "paused" || state.mode === "stopped"));
  $("connection-text").textContent = online ? (state.mode || "Connected") : "Reconnecting";
  $("pause").disabled = !online || state.revision === undefined;
  $("stop").disabled = $("pause").disabled || state.mode === "stopped";
  $("send").disabled = !online || busy || state.mode === "stopped";
}

function renderStatus(status) {
  state = status;
  const demo = state.profile === "demo";
  const profileBadge = $("profile");
  profileBadge.textContent = demo
    ? "Demo · simulated"
    : state.profile === "live"
      ? "Live · local"
      : "Provider unknown";
  profileBadge.className = state.profile === "live" ? "chip chip-live" : "chip chip-warn";

  const paused = ["paused", "stopped"].includes(state.mode);
  $("pause").textContent = paused ? "Resume" : "Pause";
  $("pause").title = paused ? "Resume processing" : "Pause background work";
  $("chat-model").textContent = String(state.models?.conversation ?? "Model unavailable");
  $("welcome").textContent = demo
    ? "Demo replies are simulated. Inspect each step as the runtime works."
    : "Ask a question or pick up an earlier topic.";

  const worker = state.worker || "idle";
  $("worker-pill").textContent = "worker · " + worker;
  $("worker-pill").hidden = false;
  $("menu-status-line").textContent =
    "Profile: " + (state.profile || "unknown") +
    " · cfg " + (state.configuration || "—") +
    " · rev " + (state.revision ?? "—");

  setConnection(true);
  updateBrainSourceBadge();
  if (brainReady && !simPreview) pushBrainSnapshot();
}

$("pause").onclick = async () => {
  const action = ["paused", "stopped"].includes(state.mode) ? "resume" : "pause";
  $("pause").disabled = true;
  try {
    await change("controls", { action, revision: state.revision });
  } catch (err) {
    notify(err.message);
    refreshSoon();
  }
};

$("stop").onclick = () =>
  confirmAction(
    "Stop NYX?",
    "This stops chat and background work. Start NYX again and select Resume to continue.",
    "Stop runtime",
    async () => {
      await api("controls", { request_id: uid(), action: "stop", revision: state.revision });
      unpair();
      notify("Stop requested. Start NYX again to reconnect.");
    },
    true
  );

$("restart").onclick = () => {
  setMenuOpen(false);
  confirmAction("Restart NYX?", "Restart the runtime and reconnect this tab. Saved chats and settings stay in place. Active work may be interrupted. Other tabs will need to reconnect.", "Restart NYX", async () => {
    if (busy || restarting) throw Error("Wait for the current request to finish.");
    restarting = true;
    stream?.abort();
    ++snapshot;
    try {
      const {code} = await api("restart", {request_id:uid()});
      $("modal").close();
      notify("Restarting NYX…");
      auth = null;
      sessionStorage.removeItem(SESSION_KEY);
      const deadline = Date.now() + 30000;
      while (Date.now() < deadline) {
        await new Promise(resolve => setTimeout(resolve, 350));
        try {
          auth = await api("pair", {code});
          sessionStorage.setItem(SESSION_KEY, JSON.stringify(auth));
          const draft = $("message").value;
          if (draft) sessionStorage.setItem("nyx-restart-draft", draft);
          location.reload();
          return;
        } catch { /* Wait for the new app to accept the one-time handoff. */ }
      }
      unpair();
      notify("Could not reconnect. Reopen the HUD from the NYX tray menu.");
    } finally {
      restarting = false;
      if (auth && $("modal").open) listen();
    }
  });
};

/* ---------- Chat & Sessions ---------- */

const drafts = new Map();
if (sessionStorage.getItem("nyx-restart-draft")) {
  $("message").value = sessionStorage.getItem("nyx-restart-draft");
  sessionStorage.removeItem("nyx-restart-draft");
}

const toneKey = () => "nyx-tone-" + session;
$("tone").value = sessionStorage.getItem(toneKey()) || "";
$("tone").onchange = () => sessionStorage.setItem(toneKey(), $("tone").value);

function openChat(name) {
  if (busy || restarting) throw Error("Wait for the current request to finish.");
  ++snapshot;
  if ($("message").value) drafts.set(session, $("message").value);
  else drafts.delete(session);
  session = name;
  $("message").value = drafts.get(name) || "";
  $("tone").value = sessionStorage.getItem(toneKey()) || "";
  sessionStorage.setItem("nyx-chat", name);
  turnOffset = 0;
  pending = partial = null;
  $("modal").close();
  renderChat([]);
  refreshSoon();
  $("message").focus();
}

$("new-chat").onclick = () => {
  try { openChat("chat-" + uid().slice(0, 8)); }
  catch (err) { notify(err.message); }
};
$("chat-history").onclick = async () => {
  try {
    const {items} = await api("sessions");
    const list = el("div", undefined, "session-list");
    for (const item of items) {
      list.append(actionBtn(item.session + " · " + item.messages + " messages", () => openChat(item.session)));
    }
    openModal("Chat history", items.length ? list : el("p","No saved chats yet."));
  } catch (err) { notify(err.message); }
};
$("purge-chat").onclick = async () => {
  const selected = session;
  try {
    const {items} = await api("sessions");
    if (selected !== session) return;
    const chat = items.find(item => item.session === selected);
    if (!chat) return notify("This chat has no saved messages.");
    confirmAction("Purge this chat?",
      "Delete all " + chat.messages + " messages in “" + selected + "” and forget their memory records. Linked replies or investigations may be withdrawn. Personality development, saved files and backups remain. This cannot be undone.",
      "Purge chat", async () => {
        if (session !== selected || busy) throw Error("Chat changed. Try again.");
        await change("sessions/purge", {session:selected, last_turn:chat.last_turn});
        sessionStorage.removeItem(toneKey());
        openChat("chat-" + uid().slice(0,8));
        $("message").value = drafts.get(selected) || "";
        drafts.delete(selected);
      }, true);
  } catch (err) { notify(err.message); }
};

$("session").onclick = () =>
  openEditor(
    "Open session",
    "Enter an existing session name or choose a new name. Use letters, numbers, dots, colons, hyphens, or underscores.",
    session,
    "Open",
    (name) => {
      if (!/^[\w.:-]{1,128}$/.test(name)) {
        throw new Error("Choose a valid session name.");
      }
      openChat(name);
    }
  );

function renderRefs(record) {
  const group = el("div", undefined, "btn-row");
  if (!Array.isArray(record.refs)) return group;
  for (const ref of record.refs) {
    if (typeof ref !== "string") continue;
    group.append(
      actionBtn("Source " + ref.slice(0, 8), async () => {
        const row = await api("sources/" + encodeURIComponent(ref));
        openModal("Source record", el("p", row.text || ""), el("pre", pretty(row)));
      })
    );
  }
  return group;
}

function renderTurn(record) {
  const isUser = record.role === "user";
  const article = el("article", undefined, isUser ? "turn user" : "turn");
  article.append(el("strong", isUser ? "You" : "NYX", "label"), el("p", record.text));
  if (record.status && !["final", "complete", "completed"].includes(record.status)) {
    const status = !isUser && record.status === "interrupted" && record.text
      ? "Reply cut short. Send “continue” to pick up here."
      : record.status;
    article.append(el("small", status));
  }
  const refs = renderRefs(record);
  if (refs.childElementCount) article.append(refs);
  return article;
}

function atBottom() {
  const scroll = $("transcript");
  return scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 90;
}

function renderPartial(stick) {
  const show = partial && partial.session === session && turnOffset === 0;
  $("partial").hidden = !show;
  $("partial").replaceChildren(...(show ? [renderTurn({ text: partial.text })] : []));
  $("empty").hidden = Boolean(show || $("turns").childElementCount);
  if (stick) $("transcript").scrollTop = $("transcript").scrollHeight;
}

function renderChat(items) {
  const stick = atBottom() || !$("turns").childElementCount;
  const pager = $("older");
  pager.replaceChildren();
  if (items.length === 50) {
    pager.append(actionBtn("Earlier", () => { turnOffset += 50; refreshSoon(); }));
  }
  if (turnOffset) {
    pager.append(actionBtn("Newer", () => { turnOffset -= 50; refreshSoon(); }));
  }
  if (partial && items.some((row) => row.id === partial.id && row.status !== "partial")) {
    partial = null;
  }
  const visible = items.filter((row) => row.id !== partial?.id);
  $("turns").replaceChildren(...visible.map(renderTurn));
  $("session").textContent = session;
  renderPartial(stick);
}

$("message").onkeydown = (e) => {
  if (!e.isComposing && e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (!$("send").disabled) $("composer").requestSubmit();
  }
};

$("composer").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("message").value.trim();
  if (!text || busy) return;
  busy = $("send").disabled = true;
  const tone = $("tone").value || undefined;
  if (pending?.text !== text || pending.session !== session || pending.tone !== tone) {
    pending = { session, tone, text, request_id: uid() };
  }
  try {
    await api("turns", pending);
    pending = null;
    if ($("message").value.trim() === text) $("message").value = "";
    turnOffset = 0;
    $("transcript").scrollTop = $("transcript").scrollHeight;
    refreshSoon();
  } catch (err) {
    notify(err.message);
  } finally {
    busy = false;
    $("send").disabled = state.mode === "stopped";
    $("message").focus();
  }
};

/* ---------- Inspector ---------- */

function selectTab(name) {
  tab = name;
  offset = 0;
  for (const btn of $("tabs").children) {
    btn.setAttribute("aria-pressed", String(btn.textContent === tab));
  }
  $("inspector-subtitle").textContent = name === "Overview" ? "Runtime state" : name + " records";
  $("data").replaceChildren(el("p", "Loading…", "empty-note"));
  $("data").scrollTop = 0;
  refreshSoon();
}

for (const name of Object.keys(sections)) {
  const b = actionBtn(name, () => selectTab(name), "tab-btn");
  b.setAttribute("aria-pressed", String(name === tab));
  $("tabs").append(b);
}

$("inbox").onclick = () => {
  layout.inspector = true;
  if (window.innerWidth <= 820) layout.chat = false;
  applyLayout();
  selectTab("Inbox");
};

async function editMemory(row, kind, text) {
  const path = "memories/" + encodeURIComponent(row.id) + "/" + kind;
  const { affected } = await change(path, { preview: true, text });
  const forget = kind === "forget";
  confirmAction(
    forget ? "Forget memory?" : "Save correction?",
    "Affected records\n" +
      affected.join("\n") +
      "\n\nSource files, existing exports, and database backups may still contain earlier content.",
    forget ? "Forget" : "Save correction",
    () => change(path, { preview: false, text }),
    forget
  );
}

function addIntentionActions(row, buttons) {
  const path = "intentions/" + encodeURIComponent(row.id);
  const edit = (action, priority) =>
    change(path, { revision: row.revision, action, priority }, "PATCH");
  if (["completed", "cancelled", "archived"].includes(row.status)) return;
  if (["blocked", "paused"].includes(row.status)) {
    buttons.append(actionBtn("Resume", () => edit("resume")));
  } else {
    buttons.append(actionBtn("Pause", () => edit("pause")));
  }
  buttons.append(
    actionBtn("Priority", () =>
      openEditor(
        "Set priority",
        "Choose a whole number from 0 to 10.",
        String(row.priority ?? 0),
        "Apply",
        async (value) => {
          if (!/^(\d|10)$/.test(value)) {
            throw new Error("Choose a priority from 0 to 10.");
          }
          await edit("reprioritize", Number(value));
          $("modal").close();
        }
      )
    )
  );
  buttons.append(
    actionBtn(
      "Cancel",
      () =>
        confirmAction(
          "Cancel investigation?",
          row.title || row.id,
          "Cancel investigation",
          () => edit("cancel"),
          true
        ),
      "btn ghost danger"
    )
  );
}

function addIdentityActions(row, buttons) {
  buttons.append(
    actionBtn("Edit new version", () =>
      openEditor(
        "New identity profile",
        "Edit this JSON and include its provenance. Activate separately after review.",
        pretty(row.profile),
        "Save draft",
        async (value) => {
          const profile = JSON.parse(value);
          await change("profiles", { profile });
          $("modal").close();
        },
        true
      )
    )
  );
  if (!row.active) {
    buttons.append(
      actionBtn("Activate", () =>
        confirmAction(
          "Activate this profile?",
          pretty(row.profile),
          "Activate",
          () => change("profiles/" + encodeURIComponent(row.id) + "/activate")
        )
      )
    );
  }
}

function renderRecord(row, expanded) {
  const details = el("details", undefined, "rec-card");
  details.open = expanded.has(String(row.id));
  details.dataset.key = String(row.id);

  const rawTitle =
    row.title ||
    row.conclusion ||
    row.defect ||
    row.decision ||
    row.text ||
    row.tool ||
    row.model ||
    (row.profile ? "Profile v" + row.revision : row.id);
  const titleText = String(rawTitle || row.id);
  const summary = el("summary", titleText.length > 105 ? titleText.slice(0, 105) + "…" : titleText);
  const tags = [
    row.role,
    row.status,
    row.kind,
    row.active ? "Active" : null,
    row.priority != null ? "Priority " + row.priority : null,
    row.origin,
  ].filter(Boolean);
  if (tags.length) summary.append(el("small", tags.join(" · ")));

  const buttons = el("div", undefined, "btn-row");
  if (tab === "Intentions" && row.status !== "stale") addIntentionActions(row, buttons);
  if (tab === "Identity") addIdentityActions(row, buttons);
  if (tab === "Inbox" && row.status === "pending") {
    buttons.append(
      actionBtn("Acknowledge", () =>
        change("deliveries/" + encodeURIComponent(row.id) + "/ack")
      )
    );
  }
  if (tab === "Memory") {
    buttons.append(
      actionBtn("Correct", () =>
        openEditor(
          "Correction",
          "Review the affected records before saving.",
          row.text || "",
          "Preview",
          (text) => editMemory(row, "correct", text),
          true
        )
      ),
      actionBtn("Forget", () => editMemory(row, "forget"), "btn ghost danger")
    );
  }

  details.append(summary);
  if (buttons.childElementCount) details.append(buttons);
  const { text, conclusion, ...rest } = row;
  if (text || conclusion) details.append(el("p", text || conclusion));
  const refs = renderRefs(row);
  if (refs.childElementCount) details.append(refs);
  details.append(el("pre", pretty(rest)));
  return details;
}

function kvCard(title, values) {
  const heading = el("strong", title, "section-label");
  const dl = el("dl", undefined, "kv-card");
  for (const [k, v] of Object.entries(values || {})) {
    dl.append(el("dt", k.replaceAll("_", " ")));
    const dd = el("dd");
    if (typeof v === "object" && v !== null) dd.append(el("pre", pretty(v)));
    else dd.textContent = String(v ?? "Unavailable");
    dl.append(dd);
  }
  return [heading, dl];
}

function scanSummary() {
  if (state.background === false) return "Background work is disabled in this profile.";
  if (state.mode === "stopped") return "Processing is stopped. Resume to continue.";
  if (state.mode === "paused") return "Background work is paused.";
  if (state.pressure) return "Background work is waiting for memory pressure to ease.";
  if (state.worker === "scan") return "Checking whether the latest report needs a follow-up.";
  const scan = state.last_scan;
  if (!scan) return "No completed scan yet. A recurring concern or a specific unresolved issue can start a follow-up.";
  const score = scan.score == null ? "" :
    " scored " + scan.score + (scan.threshold == null ? "" : " against a threshold of " + scan.threshold);
  const intro = "Last scan" + (scan.worker ? " by " + scan.worker : "") + score + ". ";
  if (scan.accepted) {
    if (scan.linked === false) return intro + "The candidate qualified but no intention was opened.";
    return intro + "The candidate qualified for follow-up.";
  }
  const explanations = {
    below_threshold: "The score was too low.",
    worker_declined: "The model recommended no follow-up.",
    invalid_support: "The supporting references were invalid.",
    insufficient_recurrence_or_gap: "There was too little evidence of repetition or a specific unresolved issue.",
  };
  const reasons = (scan.reasons || []).map(key => explanations[key]).filter(Boolean);
  return intro + (reasons.join(" ") || "No follow-up was selected.");
}

function renderOverview() {
  const { models, resources, last_scan, ...rest } = state;
  const grid = el("div", undefined, "stat-grid");
  const stats = [
    ["Mode", state.mode || "Unknown"],
    ["Worker", state.worker || "idle"],
    ["Profile", state.profile || "Unknown"],
    ["RAM Load", resources?.ram_percent != null ? resources.ram_percent + "%" : "Unavailable"],
    ["Pressure", state.pressure ? "Elevated" : "Normal"],
    ["Quarantine", state.quarantine ? "Active" : "Clear"],
  ];
  for (const [k, v] of stats) {
    const card = el("div", undefined, "stat-card");
    card.append(el("span", k), el("strong", String(v)));
    grid.append(card);
  }
  const nodes = [grid, ...kvCard("Model Assignments", models || {})];
  const access = state.project_roots === 0
    ? "Conversation memory only. No project folders are approved."
    : state.project_roots == null ? "Unknown"
    : state.project_roots + " approved, " + (state.unavailable_roots || 0) + " unavailable";
  nodes.push(...kvCard("Background work", {
    selection: scanSummary(),
    last_scan: last_scan ? new Date(last_scan.timestamp * 1000).toLocaleString() : "None",
    file_access: access,
  }));
  if (resources && Object.keys(resources).length) {
    nodes.push(...kvCard("Host Resources", resources));
  }
  nodes.push(...kvCard("Runtime Details", rest));
  return nodes;
}

function renderData(items) {
  const panel = $("data");
  const scroll = panel.scrollTop;
  const expanded = new Set(
    Array.from(panel.querySelectorAll("details[open]"), (r) => r.dataset.key)
  );
  if (tab === "Overview") {
    panel.replaceChildren(...renderOverview());
  } else {
    const nodes = items.map((row) => renderRecord(row, expanded));
    if (!nodes.length) {
      const note = tab === "Intentions" && !offset ? scanSummary()
        : tab === "Findings" && !offset ? "No findings yet. A scan decides whether to open an investigation. Findings appear when evidence is recorded."
        : "No records here yet.";
      nodes.push(el("p", note, "empty-note"));
    }
    const pager = el("div", undefined, "pager");
    if (offset) pager.append(actionBtn("Previous", () => { offset -= 50; refreshSoon(); }));
    if (items.length === 50) pager.append(actionBtn("Next", () => { offset += 50; refreshSoon(); }));
    if (pager.childElementCount) nodes.push(pager);
    panel.replaceChildren(...nodes);
  }
  panel.scrollTop = scroll;
}

/* ---------- Refresh & SSE Event Stream ---------- */

function refreshSoon() {
  if (!refreshTimer) {
    refreshTimer = setTimeout(() => {
      refreshTimer = null;
      refresh();
    }, 80);
  }
}

async function refresh() {
  if (!auth || restarting) return;
  const gen = ++snapshot;
  const page = sections[tab];
  try {
    const status = await api("status");
    if (gen !== snapshot) return;
    renderStatus(status);
    if (status.mode === "stopped") {
      $("data").replaceChildren(el("p", "Select Resume to continue processing.", "empty-note"));
      return;
    }
    const [chat, inbox, data] = await Promise.all([
      api("turns?session=" + encodeURIComponent(session) + "&offset=" + turnOffset),
      api("deliveries"),
      page !== "status" ? api(page + "?offset=" + offset) : { items: [] },
    ]);
    if (gen !== snapshot || page !== sections[tab]) return;
    renderChat(chat.items);
    renderData(data.items);
    const pendingCount = inbox.items.filter((row) => row.status === "pending").length;
    $("pending").hidden = !pendingCount;
    $("inbox").textContent =
      pendingCount + (pendingCount === 1 ? " new result" : " new results") + " · Open inbox →";
  } catch (err) {
    if (gen === snapshot) {
      setConnection(false);
      notify(err.message);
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
  const dataLine = frame.split("\n").find((line) => line.startsWith("data: "));
  if (!dataLine) return;
  const event = JSON.parse(dataLine.slice(6));
  cursor = event.id;
  mapRuntimeEventToBrain(event);
  if (event.type === "mutation" && event.data?.resource === "sessions") {
    partial = null;
    renderPartial(false);
    refreshSoon();
  } else if (event.type === "delta" && event.data?.session === session && event.data.text) {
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
      if (!signal.aborted) setConnection(false);
    }
    if (signal.aborted) return;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
}

function enterWorkspace() {
  $("pairing").hidden = true;
  $("workspace").hidden = false;
  $("notice").hidden = $("pair-error").hidden = true;
  selectTab("Overview");
  if (brainReady && !simPreview) pushBrainSnapshot();
  listen();
}

$("refresh").onclick = refreshSoon;

$("pair-form").onsubmit = async (e) => {
  e.preventDefault();
  const submit = $("pair-submit");
  submit.disabled = true;
  try {
    auth = await api("pair", { code: $("code").value.trim() });
    sessionStorage.setItem(SESSION_KEY, JSON.stringify(auth));
    enterWorkspace();
  } catch (err) {
    notify(err.message);
  } finally {
    $("code").value = "";
    submit.disabled = false;
  }
};

// Automatic desktop authentication via ephemeral single-use #ticket=... fragment.
// The owner's personal access code never enters the URL, browser history, or page source.
async function bootstrap() {
  const hash = location.hash || "";
  const match = hash.match(/(?:^|[#&])ticket=([A-Za-z0-9_-]{12,256})(?:&|$)/);
  if (match) {
    history.replaceState(null, "", location.pathname);
    try {
      auth = await api("desktop/redeem", { ticket: match[1] });
      sessionStorage.setItem(SESSION_KEY, JSON.stringify(auth));
      enterWorkspace();
      return;
    } catch (err) {
      notify(err.message);
    }
  }
  if (auth) {
    enterWorkspace();
  }
}

window.addEventListener("hashchange", () => {
  if (!auth) bootstrap();
});
bootstrap();

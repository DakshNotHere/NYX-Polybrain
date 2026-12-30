"use strict";
function showParticipants(container, record) {
  const runs=Object.entries(record.participants||{});
  if (!runs.length) return;
  const group=el("details", undefined, "contributors");
  const overlap=record.overlap;
  const parallel=overlap?.seconds>0 && overlap.switches>=4;
  const server=overlap?.server;
  const label=runs.length===1?"1 role used":runs.length+" roles used";
  group.append(el("summary",label+(parallel?" · "+Math.round(overlap.seconds*1000)+" ms overlap":"")));
  if (parallel) {
    const roles=overlap.roles?.join(" + ") || "Reply and research";
    group.append(el("div",roles+" · "+overlap.switches+" switches between streaming outputs"));
    if (server) group.append(el("div","Provider timing · "+Math.round(server.seconds*1000)+" ms · "+server.switches+" switches"));
  }
  for(const [role,model] of runs)group.append(el("div",role+" · "+model));
  container.append(group);
}
function promptBackendUpdate() {
  setMenuOpen(false);
  notify("This HUD is newer than the running backend. Choose Stop NYX & Exit in the tray, then reopen NYX.exe.");
}
function renderTurbo(status) {
  const btn=$("turbo");
  const automatic=$("auto-turbo");
  automatic.setAttribute("aria-pressed",String(!!status.auto_turbo));
  automatic.textContent=status.auto_turbo?"Auto Turbo on":"Auto Turbo off";
  automatic.title="Allow NYX to request a temporary 35B critique for philosophical questions.";
  $("idle-status").textContent=status.worker==="reflection"?"Reflecting":status.idle_review && status.mode==="running"?
    (status.pressure?"Review waiting for memory":"Next self-review · "+new Date(status.idle_review*1000).toLocaleTimeString()):"";
  const worker=status.models?.planning || "unavailable";
  const fallback=!!status.turbo && !worker.toLowerCase().includes(":35b");
  btn.dataset.fallback=String(fallback);
  btn.setAttribute("aria-pressed",String(!!status.turbo));
  btn.textContent=status.turbo?(fallback?"Turbo · fallback":status.boosted?"NYX · Turbo 35B":"Turbo · 35B"):"Turbo";
  btn.title="Reasoning, review and planning · "+worker+". Chat and reflection stay on their usual models.";
}
function logCognition(event) {
  if (event.type==="turbo_decision" || event.type==="turbo") {
    console.info("[NYX] Turbo "+(event.data.enabled?"ON":"OFF")+" · "+(event.type==="turbo_decision"?"philosophy review":"owner"));
  }
  if(event.type==="self_review")console.info("[NYX] Self-review",event.data.round,event.data.novel?"new observation":"no change");
}
$("auto-turbo").onclick=async()=>{
  try {
    await change("turbo",{enabled:!!state.turbo&&!state.boosted,automatic:!state.auto_turbo});
    renderStatus(await api("status"));
  } catch(err){notify(err.message);}
};
$("turbo").onclick = async () => {
  if (!("turbo" in state)) return promptBackendUpdate();
  const enabled=!state.turbo;
  try {
    await change("turbo",{enabled});
    const status=await api("status");
    renderStatus(status);
    notify(!enabled?"Turbo off.":status.models?.planning?.toLowerCase().includes(":35b")?
      "Turbo on. Reasoning, review and planning can use 35B.":
      "Turbo requested. 35B is not eligible under the current calibration. Using "+(status.models?.planning||"no available worker")+".");
  } catch(err){notify(err.message);}
};

$("app-refresh").onclick=async()=>{
  setMenuOpen(false);
  if (!$("matrix")) return promptBackendUpdate();
  if (busy || restarting) return notify("Wait for the current request to finish.");
  try {
    if ((await api("updates")).backend) {
      $("restart").click();
      return;
    }
    const draft=$("message").value;
    if(draft) sessionStorage.setItem("nyx-restart-draft",draft);
    location.reload();
  } catch(err){notify(err.message);}
};

$("restart").onclick = () => {
  setMenuOpen(false);
  confirmAction("Restart NYX?", "Load installed updates, restart the runtime and reconnect this tab. Saved chats and settings stay in place. Active work may be interrupted. Other tabs will need to reconnect.", "Restart NYX", async () => {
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


function openChat(name) {
  if (busy || restarting) throw Error("Wait for the current request to finish.");
  ++snapshot;
  if ($("message").value) drafts.set(session, $("message").value);
  else drafts.delete(session);
  session = name;
  $("message").value = drafts.get(name) || "";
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

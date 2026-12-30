"use strict";
(() => {
  const dialog = $("matrix");
  if (!dialog) {
    $("new-personality").onclick = $("matrix-open").onclick = promptBackendUpdate;
    return;
  }
  const m = key => $("mx-" + key);
  const label = key => key.replaceAll("_", " ");
  const options = (key, pairs, selected) => {
    m(key).replaceChildren(...pairs.map(([id, title]) => new Option(title, id)));
    if (selected !== undefined) m(key).value = selected;
  };
  let view, axis, dirty = false, busy = false, poll;
  const fields = [
    ["baseline", "Baseline", -100], ["current", "Current", -100],
    ["variability", "Initial variability", 0], ["liveVar", "Variability", 0],
    ["responsiveness", "Responsiveness", 0], ["inertia", "Inertia", 0],
    ["coupling", "Initial link", -100], ["liveLink", "Current link", -100],
  ];
  for (const [id, title, min] of fields) {
    const item = el("label", title);
    const input = el("input");
    Object.assign(input, {type:"number", required:true, id:"mx-"+id, min, max:100, step:"any"});
    item.append(input);
    m("fields").append(item);
  }
  function drawTrait() {
    axis = m("trait").value;
    const spec = view.axes[axis];
    const cfg = view.body.template.traits[axis];
    const live = view.body.state.values[axis];
    const values = {...cfg, current:live.current, liveVar:live.variability, liveLink:live.coupling};
    for (const [id] of fields) m(id).value = values[id];
    m("low").textContent = "−100 · " + spec.low;
    m("high").textContent = spec.high + " · +100";
    m("marker").style.left = (50 + live.current/2) + "%";
    m("lock").checked = cfg.lock;
    m("detail").textContent = "Original baseline " + view.original[axis] + "  ·  Linked to " + label(spec.peer) + "  ·  Mood " + live.mood + "  ·  Accumulated signal " + live.trace;
  }
  function drawDomain(selected) {
    const keys = Object.keys(view.axes).filter(k => view.axes[k].domain === m("domain").value);
    options("trait", keys.map(k => [k, label(k)]), selected);
    drawTrait();
  }
  function render(data, message) {
    view = data;
    const {body, profiles, active, id, revision, axes} = data;
    const {template, profile, state} = body;
    options("profile", profiles.map(p=>[p.id, (p.id===active?"● ":"")+p.name+" · "+p.id.slice(0,6)]), id);
    options("preset",data.presets.map(k=>[k,k]),m("preset").value||"NYX");
    m("activate").disabled = id === active;
    m("name").value = template.name;
    m("mode").value = template.mode;
    m("core").value = profile.core;
    m("prompt").textContent=data.prompt;
    m("numbers").textContent=Object.entries(state.values).map(([k,v])=>
      label(k)+"  "+v.current+"  |  variability "+v.variability).join("\n");
    const domains = [...new Set(Object.values(axes).map(a=>a.domain))];
    options("domain",domains.map(k=>[k,k]),axes[axis]?.domain);
    drawDomain(axis);
    options("version", data.versions.map(v=>[v.revision, "v"+v.revision+" · "+new Date(v.ts*1000).toLocaleString()]));
    m("history").replaceChildren(...state.history.slice().reverse().map(c =>
      el("li", "#"+c.step+" · "+c.source+" · "+label(c.trait)+"  "+c.before+" → "+c.after+" · variability "+c.variability+" · signal "+c.strength)));
    if (!state.history.length) m("history").append(el("li","No adjustments yet."));
    m("status").textContent = (message ? message+" · " : "") + (active===id?"Active":"Preview") +
      " · revision "+revision+" · 256 traits · "+state.steps+" observations";
    dirty = false;
  }
  async function run(fn) {
    if (busy) return;
    busy = true;
    dialog.inert = true;
    try { await fn(); }
    catch (err) { m("status").textContent = err.message; }
    finally { busy = false; dialog.inert = false; }
  }
  const discard = () => !dirty || confirm("Discard unsaved edits?");
  async function read(id,msg) {
    clearTimeout(poll);
    const [data,history]=await Promise.all([
      api("personalities"+(id?"/"+encodeURIComponent(id):"")),api("sessions")
    ]);
    render(data,msg);
    m("sessions").replaceChildren();
    for(const chat of history.items){
      const line=el("label"), box=el("input");
      box.type="checkbox";
      box.value=chat.session;
      line.append(box," "+chat.session+" · "+chat.messages+" messages");
      m("sessions").append(line);
    }
    if(!history.items.length) m("sessions").textContent="Start a chat first to provide examples.";
    m("score").disabled=m("analyze").disabled=state.profile!=="live";
    m("score").title=state.profile==="live"?"Score your description locally":"AI analysis requires a live profile";
    m("chats").disabled=!history.items.length || state.profile!=="live";
    m("progress").textContent=state.profile==="demo"?"AI analysis requires a live profile.":"";
    if(state.profile==="live") await progress(data.id,false);
  }
  async function progress(owner,watching){
    const {job}=await api("analysis/"+encodeURIComponent(owner));
    if(!job || owner!==view.id) return;
    const waiting=["queued","running","retry-wait"].includes(job.status);
    m("analyze").disabled=waiting;
    m("chats").disabled=waiting||!m("sessions").querySelector("input");
    if(waiting) {
      m("analysis").open=true;
      m("progress").textContent="Local analysis · "+job.part+"/4 batches complete · "+job.status+
        (state.pressure?" · waiting for memory":state.mode==="paused"?" · resume NYX to continue":"");
      clearTimeout(poll);
      poll=setTimeout(()=>progress(owner,true).catch(err=>m("progress").textContent=err.message),1200);
    } else if(job.status==="completed"){
      if(watching && !dirty){
        await read(owner,"Analysis applied");
        m("generated").open=true;
      }
      m("progress").textContent=dirty?"Analysis finished. Refresh before editing.":"Analysis complete · values saved. See prompt preview.";
    } else {
      m("progress").textContent="Analysis stopped · "+(job.error||job.status)+". Previous settings retained.";
    }
  }
  async function post(action, extra={}) {
    const result = await change("personalities", {action, id:view.id, revision:view.revision, ...extra});
    await read(result.id, "Saved");
  }
  $("matrix-open").onclick = () => run(async ()=>{
    try { await read(); dialog.showModal(); }
    catch(err) { notify(err.message); }
  });
  $("new-personality").onclick=()=>run(async()=>{
    setMenuOpen(false);
    try {
      await read();
      dialog.showModal();
      requestAnimationFrame(()=>m("description").focus());
    } catch(err){notify(err.message);}
  });
  dialog.addEventListener("close",()=>clearTimeout(poll));
  m("close").onclick = () => { if (discard()) dialog.close(); };
  dialog.oncancel = e => { if (!discard()) e.preventDefault(); };
  m("profile").onchange = () => {
    const id = m("profile").value;
    m("profile").value = view.id;
    if (discard()) run(()=>read(id));
  };
  m("refresh").onclick = () => { if(discard()) run(()=>read(view.id)); };
  m("editor").oninput = e => {
    if (![m("domain"),m("trait")].includes(e.target)) dirty=true;
  };
  for (const key of ["domain","trait"]) m(key).onchange = () => {
    if (dirty) {
      m("domain").value=view.axes[axis].domain;
      m("trait").value=axis;
      m("status").textContent="Save changes or refresh before changing traits.";
    } else if (key==="domain") drawDomain();
    else drawTrait();
  };
  m("editor").onsubmit = e => {
    e.preventDefault();
    const config = {lock:m("lock").checked};
    for (const k of ["baseline","variability","responsiveness","inertia","coupling"]) config[k]=Number(m(k).value);
    run(()=>post("edit",{name:m("name").value.trim(),core:m("core").value,mode:m("mode").value,trait:axis,config,
      value:{current:Number(m("current").value),variability:Number(m("liveVar").value),coupling:Number(m("liveLink").value)}}));
  };
  const action = (id,fn) => m(id).onclick = () => {
    if (dirty) { m("status").textContent="Save changes or refresh first."; return; }
    run(fn);
  };
  async function create(score){
    const preset=m("preset").value;
    const core=m("description").value.trim();
    if(score&&!core)throw Error("Type your personality description first.");
    if(score&&state.mode!=="running")throw Error("Resume NYX before starting analysis.");
    await post("create",{preset,name:m("new-name").value.trim()||preset,...(core?{core}:{})});
    m("new-name").value="";
    m("description").value="";
    m("analysis").open=true;
    m("status").textContent="Created "+view.body.template.name+" · review traits, then activate.";
    if(score)await analyze([],true);
  }
  action("create",()=>create(false));
  action("score",()=>create(true));
  async function analyze(sessions,created=false){
    if(state.mode!=="running")throw Error("Resume NYX before starting analysis.");
    if(view.body.template.mode==="off")throw Error("Enable the matrix before analyzing.");
    const source=sessions.length?"selected chats":"the saved description";
    if(!created&&!confirm("Analyze "+source+" locally and replace unlocked values for "+view.body.template.name+"? A recovery snapshot will be saved."))return;
    await change("analyze",{sessions,id:view.id,revision:view.revision});
    await progress(view.id,true);
  }
  action("analyze",()=>analyze([]));
  action("chats",()=>{
    const sessions=Array.from(m("sessions").querySelectorAll("input:checked"),item=>item.value);
    if(!sessions.length||sessions.length>4)throw Error("Select one to four chats.");
    return analyze(sessions);
  });
  action("activate",()=>post("activate"));
  action("copy",()=>post("duplicate"));
  action("save",()=>post("snapshot"));
  action("restore",()=>confirm("Restore the selected revision?") && post("restore",{version:Number(m("version").value)}));
  action("reset",()=>confirm("Reset all 256 traits to the saved baseline?") && post("baseline"));
  action("export",()=>{
    const {version,profile,template,state}=view.body;
    const kind=m("kind").value;
    const doc=kind==="state"?{version,state,template_hash:view.template_hash}:
      kind==="template"?{version,profile,template}:view.body;
    const a=el("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(doc)],{type:"application/json"}));
    a.download="nyx-"+view.id.slice(0,8)+"-v"+view.revision+"-"+kind+".json";
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  });
  m("import").onclick=()=>{if(discard()) m("file").click();};
  m("file").onchange=()=>run(async()=>{
    const file=m("file").files[0];
    m("file").value="";
    if(!file) return;
    if(file.size>130000) throw Error("File exceeds the personality upload limit.");
    const document=JSON.parse(await file.text());
    if(document.template_hash){
      if(document.template_hash!==view.template_hash) throw Error("Select the matching configuration first.");
      if(confirm("Restore development for the selected personality?")) await post("recover",{document});
    } else await post("import",{document});
  });
})();

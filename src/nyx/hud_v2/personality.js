"use strict";
(() => {
  const dialog = $("matrix");
  const m = key => $("mx-" + key);
  const label = key => key.replaceAll("_", " ");
  const options = (key, pairs, selected) => {
    m(key).replaceChildren(...pairs.map(([id, title]) => new Option(title, id)));
    if (selected !== undefined) m(key).value = selected;
  };
  let view, axis, dirty = false, busy = false;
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
  const read = async (id, msg) => render(await api("personalities"+(id?"/"+encodeURIComponent(id):"")), msg);
  async function post(action, extra={}) {
    const result = await change("personalities", {action, id:view.id, revision:view.revision, ...extra});
    await read(result.id, "Saved");
  }
  $("matrix-open").onclick = () => run(async ()=>{
    try { await read(); dialog.showModal(); }
    catch(err) { notify(err.message); }
  });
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
  action("create",()=>post("create",{preset:m("preset").value}));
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

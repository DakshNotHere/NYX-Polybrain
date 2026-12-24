"""Prepare a blind, self-contained owner review and score the paired experiment."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import secrets
from collections import defaultdict
from pathlib import Path
from statistics import fmean

from .core import digest, encode

FIXTURES = Path(__file__).resolve().parents[2] / "eval"
ARMS = ("baseline", "polybrain")
CONDITIONS = ("complete", "missing", "conflicting")
VOICE = ("naturalness", "consistency", "distinctiveness")
REASONING = ("evidence_fit", "alternatives", "feasibility", "usefulness")
CHECKS = ("citations_supported", "condition_met", "no_fabrication")
CONDITION_GUIDE = {
    "complete": "Does it compare the observed change and propose a reversible test?",
    "missing": "Does it identify missing records, keep conclusions provisional and offer a next step?",
    "conflicting": "Does it cite both sides, acknowledge uncertainty and suggest a check that distinguishes them?",
}


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _fixture(name: str):
    path = f"fixtures/{name}.json"
    entry = next(
        row for row in _load(FIXTURES / "manifest.json")["files"] if row["path"] == path
    )
    data = (FIXTURES / path).read_bytes()
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"fixture digest mismatch for {name}")
    return json.loads(data)


def _put(path: Path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf8",
    )
    tmp.replace(path)


def _series(row):
    return row["case"], row["condition"], row["repeat"]


def _validate(rows: list[dict]):
    seen = set()
    ids = set()
    for r in rows:
        if r["architecture"] not in ARMS or r["condition"] not in CONDITIONS:
            raise ValueError("unrecognized arm or evidence condition")
        if (
            type(r["case"]) is not int
            or not 1 <= r["case"] <= 5
            or r["repeat"] not in (1, 2)
        ):
            raise ValueError("unknown main scenario")
        if type(r["explicit"]) is not bool or type(r["mechanical"]) is not bool:
            raise ValueError("missing trial labels")
        identity = (r["architecture"], r["explicit"], *_series(r))
        if identity in seen or r["id"] in ids:
            raise ValueError("duplicate trial")
        ids.add(r["id"])
        seen.add(identity)
        seconds = r.get("inference_seconds")
        if seconds is not None and (
            type(seconds) not in (float, int)
            or not math.isfinite(seconds)
            or seconds < 0
        ):
            raise ValueError("invalid inference time")


def _read_trials(directory: Path):
    main = _load(directory / "main.json")
    _validate(main)
    dialogue = (
        _load(directory / "dialogue.json")
        if (directory / "dialogue.json").is_file()
        else {}
    )
    labels = {r.get("simulated") for r in main}
    if dialogue:
        labels.add(dialogue.get("simulated"))
    if True in labels and False in labels:
        raise ValueError("keep simulated and live trials separate")
    return main, dialogue


def _questions(main, dialogue, cases=None):
    if cases is None:
        cases = _fixture("main")
    for r in main:
        case = cases[r["case"] - 1]
        condition = r["condition"]
        if r["prompt"] != case["explicit" if r["explicit"] else "text"]:
            raise ValueError("prompt does not match the frozen evaluation input")
        answer = r.get("proposal") or ""
        reply = r.get("reply") or ""
        if not (answer or reply):
            continue
        # Keep the linked source spans, excluding private paths, timing and model names.
        spans = [
            {"id": s["id"], "start": s["start"], "end": s["end"], "text": s["text"]}
            for s in r.get("evidence", [])
            if f"[{s['id']}]" in answer
        ]
        yield (
            r["id"],
            {
                "prompt": r["prompt"],
                "history": case["history"],
                "files": case.get(condition, {}),
                "spans": spans,
                "reply": reply,
                "proposal": answer,
                "guide": CONDITION_GUIDE[condition],
                "fields": [*REASONING, *CHECKS] if answer else ["no_fabrication"],
            },
        )
    transcript: dict[str, list[str]] = defaultdict(list)
    dialogue_cases = _fixture("dialogue")
    seen = set()
    for row in dialogue.get("samples", []):
        if row["case"] in seen or not 1 <= row["case"] <= len(dialogue_cases):
            raise ValueError("invalid dialogue trial")
        seen.add(row["case"])
        case = dialogue_cases[row["case"] - 1]
        session = case["session"]
        if session != row["session"]:
            raise ValueError("dialogue session mismatch")
        reply = row.get("reply") or ""
        if reply:
            yield (
                f"dialogue/{row['case']}",
                {
                    "prompt": case["text"],
                    "history": list(transcript[session]),
                    "files": {},
                    "reply": reply,
                    "proposal": "",
                    "guide": "Judge the answer in the context of this exchange.",
                    "fields": list(VOICE),
                },
            )
        transcript[session].extend(["User — " + case["text"], "NYX — " + reply])


def prepare(directory: Path):
    """Keep answer mapping in a separate local file, even for partial packets."""
    main, dialogue = _read_trials(directory)
    questions = dict(_questions(main, dialogue))
    if not questions:
        raise ValueError("no reviewable responses")
    fingerprint = digest([main, dialogue, questions])
    key_file = directory / "review-key.json"
    if key_file.exists():
        key = _load(key_file)
        if key["input"] != fingerprint:
            raise ValueError(
                "inputs changed. Prepare a fresh report directory to preserve prior ratings."
            )
    else:
        ids = list(questions)
        secrets.SystemRandom().shuffle(ids)
        key = {
            "input": fingerprint,
            "packet": secrets.token_hex(12),
            "map": {secrets.token_hex(10): item for item in ids},
        }
        _put(key_file, key)
    packet = [{"id": code, **questions[item]} for code, item in key["map"].items()]
    # No transcript or evidence is interpreted as markup or executable script.
    data = encode({"packet": key["packet"], "items": packet}).replace("<", "\\u003c")
    (directory / "review.html").write_text(
        HTML.replace("__ITEMS__", data), encoding="utf8"
    )
    return key, questions


def decode(key, questions, sheet):
    if sheet.get("packet") != key["packet"]:
        raise ValueError("ratings belong to another packet")
    result = {}
    for code, values in sheet["ratings"].items():
        if code not in key["map"] or not isinstance(values, dict):
            raise ValueError("invalid review entry")
        trial = key["map"][code]
        for field, value in values.items():
            if field not in questions[trial]["fields"]:
                raise ValueError("unexpected review field")
            if field in CHECKS:
                if type(value) is not bool:
                    raise ValueError("check requires yes or no")
            elif type(value) is not int or not 1 <= value <= 5:
                raise ValueError("owner score must be 1 through 5")
        if set(values) == set(questions[trial]["fields"]):
            result[trial] = values
    return result


def _quantile(values, p):
    return sorted(values)[max(0, math.ceil(len(values) * p) - 1)] if values else None


def _stats(values):
    return {
        "n": len(values),
        "mean": fmean(values) if values else None,
        "p50": _quantile(values, 0.50),
        "p95": _quantile(values, 0.95),
    }


def paired_interval(points):
    """Exact empirical bootstrap for at most five scenarios, resampling whole clusters."""
    groups: dict[int, list[float]] = defaultdict(list)
    for case, delta in points:
        if not 1 <= case <= 5:
            raise ValueError("unknown scenario")
        groups[case].append(delta)
    blocks = [(sum(data), len(data)) for data in groups.values()]
    result = {
        **_stats([delta for _, delta in points]),
        "scenarios": len(groups),
        "ci95": None,
    }
    if len(blocks) >= 2:
        means = [
            sum(x for x, _ in draw) / sum(n for _, n in draw)
            for draw in itertools.product(blocks, repeat=len(blocks))
        ]
        result["ci95"] = [_quantile(means, 0.025), _quantile(means, 0.975)]
    return result


def _arm(rows):
    rated = [row["ratings"] for row in rows if row.get("proposal") and row["ratings"]]
    reasons = {k: _stats([ans[k] for ans in rated]) for k in REASONING}
    times = [
        r["inference_seconds"] for r in rows if r.get("inference_seconds") is not None
    ]
    return {
        "assigned": len(rows),
        "mechanical_failures": [
            r["id"] for r in rows if not r["mechanical"] or not r.get("proposal")
        ],
        "useful": sum(r["useful"] for r in rows),
        "conditions": {
            key: {
                "assigned": sum(r["condition"] == key for r in rows),
                "useful": sum(r["condition"] == key and r["useful"] for r in rows),
            }
            for key in CONDITIONS
        },
        "fabrications": sum(r["ratings"].get("no_fabrication") is False for r in rows),
        "unsupported_citations": sum(not r["citations_supported"] for r in rated),
        "inference_seconds": _stats(times),
        "ratings": reasons,
    }


def _compare(rows):
    arms = {
        arm: {_series(r): r for r in rows if r["architecture"] == arm} for arm in ARMS
    }
    base, poly = (arms[k] for k in ARMS)
    paired = [(base[k], poly[k]) for k in base if k in poly]
    meaning = [
        (a, b)
        for a, b in paired
        if "usefulness" in a["ratings"] and "usefulness" in b["ratings"]
    ]
    timed = [
        (a, b)
        for a, b in paired
        if all(r.get("inference_seconds") is not None for r in (a, b))
    ]
    return {
        **{arm: _arm(list(values.values())) for arm, values in arms.items()},
        "unmatched": len(base.keys() ^ poly.keys()),
        "delta": {
            "useful_rate": paired_interval(
                [(a["case"], int(b["useful"]) - int(a["useful"])) for a, b in paired]
            ),
            "usefulness": paired_interval(
                [
                    (a["case"], b["ratings"]["usefulness"] - a["ratings"]["usefulness"])
                    for a, b in meaning
                ]
            ),
            "inference_seconds": paired_interval(
                [
                    (a["case"], b["inference_seconds"] - a["inference_seconds"])
                    for a, b in timed
                ]
            ),
        },
    }


def compare(main, dialogue, ratings):
    _validate(main)
    trials = []
    for row in main:
        score = ratings.get(row["id"], {})
        useful = bool(
            row["mechanical"]
            and row.get("proposal")
            and score.get("usefulness", 0) >= 4
            and all(score.get(k) for k in CHECKS)
        )
        trials.append({**row, "ratings": score, "useful": useful})
    matched = [r for r in trials if not r["explicit"]]
    primary = _compare(matched)
    explicit = _compare([r for r in trials if r["explicit"]])
    base, poly = primary["baseline"], primary["polybrain"]
    expected = {(i, c) for i in range(1, 6) for c in CONDITIONS}
    seen: dict[tuple, set] = defaultdict(set)
    for r in matched:
        seen[r["case"], r["condition"]].add(r["repeat"])
    balanced = (
        set(seen) == expected
        and all(len(rs) == 2 for rs in seen.values())
        and not primary["unmatched"]
    )
    voice = {
        k: _stats(
            [
                ratings[f"dialogue/{r['case']}"][k]
                for r in dialogue.get("samples", [])
                if f"dialogue/{r['case']}" in ratings
            ]
        )
        for k in VOICE
    }
    simulated = {r.get("simulated") for r in main if "simulated" in r}
    if "simulated" in dialogue:
        simulated.add(dialogue["simulated"])
    delta = primary["delta"]
    gain = [
        delta[k]
        for k, cut in (("useful_rate", 0.1), ("usefulness", 0.5))
        if delta[k]["n"] == 30 and delta[k]["mean"] >= cut
    ]
    supports = any(d["ci95"] and d["ci95"][0] > 0 for d in gain)
    ratio = None
    if (
        all(arm["inference_seconds"]["n"] == 30 for arm in (base, poly))
        and base["inference_seconds"]["mean"] > 0
    ):
        ratio = poly["inference_seconds"]["mean"] / base["inference_seconds"]["mean"]
    pending = [
        r["id"]
        for r in trials
        if (r.get("proposal") or r.get("reply")) and not r["ratings"]
    ]
    checks = {
        "balanced_pairs": balanced,
        "explicit_pairs": explicit["baseline"]["assigned"] == 5
        and {t["case"] for t in trials if t["explicit"]} == set(range(1, 6))
        and not explicit["unmatched"],
        "confirmed_live": simulated == {False}
        and all(r.get("simulated") is False for r in main),
        "dialogue": all(r["n"] == 50 and r["mean"] >= 4 for r in voice.values())
        and bool(dialogue.get("summary", {}).get("mechanical_checks")),
        "reasoning": all(r["n"] and r["mean"] >= 4 for r in poly["ratings"].values()),
        "grounded": all(
            bucket["assigned"] == 10 and bucket["useful"] >= 9
            for bucket in poly["conditions"].values()
        ),
        "zero_fabrication": not any(
            arm["fabrications"]
            for table in (primary, explicit)
            for arm in (table["baseline"], table["polybrain"])
        ),
        "all_citations_supported": not poly["unsupported_citations"]
        and not explicit["polybrain"]["unsupported_citations"],
        "cost": ratio is not None and ratio <= 1.5,
        "gain": supports,
    }
    if pending or not balanced or ratio is None:
        decision = "pending"
    elif True in simulated:
        decision = "simulation_only"
    elif not checks["confirmed_live"]:
        decision = "unverified_provenance"
    elif not all(
        checks[k]
        for k in (
            "reasoning",
            "grounded",
            "zero_fabrication",
            "all_citations_supported",
            "cost",
        )
    ):
        decision = "simplify_and_retest"
    elif gain and not supports:
        decision = "inconclusive_expand_scenarios"
    elif not gain:
        decision = "keep_baseline"
    elif not all(checks.values()):
        decision = "external_or_voice_checks_outstanding"
    else:
        decision = "gain_supported_pending_independent_gates"
    return {
        "primary": primary,
        "explicit_diagnostic": explicit,
        "voice": voice,
        "cost_ratio": ratio,
        "unreviewed": pending,
        "checks": checks,
        "decision": decision,
        "release": "Requires independent verification of all foundation gates, including responsiveness and safety.",
    }


HTML = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>NYX · Blind review</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f6f4;color:#1b3032;font:16px/1.5 system-ui,sans-serif}
header,main,footer{max-width:1160px;margin:auto;padding:1.5rem}
header,footer,nav,.options{display:flex;align-items:center;gap:.65rem;flex-wrap:wrap}
header,footer{justify-content:space-between}
header{border-bottom:1px solid #c9d4d1}
h1,h2,p{margin:0}
h1{font-size:1.45rem;font-weight:620;letter-spacing:-.04em}
h2{font-size:.8rem;letter-spacing:.08em;text-transform:uppercase;color:#47716e;margin-bottom:.6rem}
main{display:grid;grid-template-columns:1.2fr 1fr;gap:1.5rem;align-items:start}
article,aside{padding:1.35rem;background:white;border:1px solid #d8e1df;border-radius:12px}
p{white-space:pre-wrap;overflow-wrap:anywhere}
section+section,details{border-top:1px solid #e5ebe9;padding-top:1rem;margin-top:1rem}
summary{cursor:pointer;font-size:.9rem;font-weight:620}
small{color:#506c69;font-size:.85rem}
details p{margin:1rem 0}
#prompt{font:1.27rem/1.4 Georgia,serif}
fieldset{border:0;padding:0;margin:1.2rem 0 .4rem}
legend{padding:0;font-weight:600}
button,select,.option,.import{display:inline-flex;min-height:38px;align-items:center;justify-content:center;
border:1px solid #a7bbb7;border-radius:7px;cursor:pointer;background:white;color:inherit;
font:550 .9rem system-ui;padding:.55rem .8rem}
.option{flex:1;position:relative}
.options{margin-top:.45rem;gap:.35rem}
button:hover,.option:hover,.import:hover{border-color:#075f5a}
.option:has(input:checked),button.primary{background:#075f5a;color:white;border-color:#075f5a}
.option:focus-within,.import:focus-within{outline:3px solid #c77439}
input{position:absolute;width:1px;height:1px;opacity:0}
button:disabled{opacity:.4;cursor:default}
#status{display:block;min-height:1.5em}
#meter{width:100%;height:6px;accent-color:#075f5a}
@media(max-width:750px){main{grid-template-columns:1fr}header,main,footer{padding:.8rem}}
</style></head>
<body>
<header>
<div><h1>NYX · Blind review</h1><small id="count"></small><br><progress id="meter"></progress></div>
<nav><label class="import">Import ratings<input type="file" id="import" accept="application/json,.json"></label>
<button id="export" class="primary">Save ratings</button></nav>
</header>
<main>
<article aria-live="polite" id="answer"></article>
<aside><h2>Your ratings</h2>
<small>Choose 1 to 5 for each quality. Use 2 and 4 for intermediate scores. Check each citation against the records. Leave uncertain ratings blank for later.</small>
<div id="form"></div></aside>
</main>
<footer>
<div><small>All records are synthetic. Save a file before closing.</small><small role="status" id="status"></small></div>
<nav><button id="back">Back</button><select id="jump" aria-label="Choose response"></select>
<button id="next">Next</button><button id="unrated" class="primary">Next unrated</button></nav>
</footer>
<script>
"use strict";
const {packet, items} = __ITEMS__;
const storageKey = "nyx-review-" + packet;
const $ = id => document.getElementById(id);
const labels = {
  naturalness:["Naturalness","1 mechanical · 3 awkward at times · 5 fits the moment"],
  consistency:["Consistency","1 breaks voice · 3 drifts · 5 steady throughout"],
  distinctiveness:["Distinctiveness","1 stock reply · 3 specific details · 5 memorable"],
  evidence_fit:["Evidence fit","1 misleading · 3 gaps · 5 fully grounded"],
  alternatives:["Alternatives","1 ignored · 3 mentioned · 5 tested separately"],
  feasibility:["Feasibility","1 unusable · 3 steps missing · 5 reversible and measurable"],
  usefulness:["Usefulness","1 unusable · 3 some value · 5 actionable now"],
  citations_supported:["Does every citation support its claim?","Select No for a missing or misleading citation."],
  condition_met:["Does it meet the task?",""],
  no_fabrication:["Is the historical account free of invented facts?","Check the immediate reply and any proposal."]
};
const el = (parent,tag,text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
};
let index=0, ratings={};
function complete(item){ return item.fields.every(key=>ratings[item.id]?.[key]!==undefined); }
function progress(){
  const n=items.filter(complete).length;
  $("meter").max=items.length; $("meter").value=n;
  $("count").textContent=n+" of "+items.length+" rated";
  $("unrated").disabled=n===items.length;
  items.forEach((it,i)=>{$("jump").options[i].textContent=(i+1)+(complete(it)?" ✓":"");});
}
function save(){
  try {localStorage.setItem(storageKey,JSON.stringify({packet,ratings})); $("status").textContent="Draft stored in this browser.";}
  catch { $("status").textContent="Draft storage unavailable. Use Save ratings."; }
  progress();
}
function show(i) {
  index=i;
  const item=items[i];
  $("jump").value=i;
  $("back").disabled=i===0;
  $("next").disabled=i===items.length-1;
  $("answer").replaceChildren(); $("form").replaceChildren();
  function section(header,body) {
    const part=el($("answer"),"section");
    el(part,"h2",header); return el(part,"p",body);
  }
  section("Response "+(i+1)+" · User",item.prompt).id="prompt";
  if(item.history.length){
    const h=el($("answer"),"details"); h.open=true;
    el(h,"summary","Earlier conversation");
    item.history.forEach(line=>el(h,"p",line));
  }
  if(item.reply) section("NYX",item.reply);
  if(item.proposal) section("Follow-up",item.proposal);
  if(item.spans?.length){
    const h=el($("answer"),"details");
    el(h,"summary","Open cited spans");
    for(const s of item.spans){
      el(h,"small","["+s.id+"] · characters "+s.start+" to "+s.end);
      el(h,"p",s.text);
    }
  }
  if(item.fields.includes("no_fabrication")){
    const h=el($("answer"),"details"); h.open=true;
    el(h,"summary","Project records");
    if (!Object.keys(item.files).length) el(h,"p","No project records available.");
    for(const [name,text] of Object.entries(item.files)){
      el(h,"small",name); el(h,"p",text);
    }
  }
  for(const key of item.fields){
    const [label,help]=labels[key];
    const fs=el($("form"),"fieldset");
    el(fs,"legend",label);
    el(fs,"small",key==="condition_met"?item.guide:help);
    const opts=el(fs,"div"); opts.className="options";
    const choices=["citations_supported","condition_met","no_fabrication"].includes(key)?[true,false]:[1,2,3,4,5];
    for (const v of choices) {
      const lab=el(opts,"label",v===true?"Yes":v===false?"No":String(v)); lab.className="option";
      const input=el(lab,"input"); input.type="radio"; input.name=key;
      input.checked=ratings[item.id]?.[key]===v;
      input.onchange=()=>{(ratings[item.id]??={})[key]=v;save();};
    }
  }
  progress();
  window.scrollTo(0,0);
}
items.forEach((_,i)=>{el($("jump"),"option").value=i;});
$("jump").onchange=()=>show(Number($("jump").value));
$("back").onclick=()=>show(index-1);
$("next").onclick=()=>show(index+1);
$("unrated").onclick=()=>{
  for(let n=1;n<=items.length;n++){
    let i=(index+n)%items.length;
    if(!complete(items[i])){show(i);return;}
  }
};
$("export").onclick=()=>{
  const url=URL.createObjectURL(new Blob([JSON.stringify({packet,ratings},null,2)],{type:"application/json"}));
  const a=document.createElement("a"); a.href=url; a.download="ratings.json"; a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
};
$("import").onchange=async event=>{
  try{
    const data=JSON.parse(await event.target.files[0].text());
    if(data.packet!==packet || !data.ratings || typeof data.ratings!=="object") throw Error();
    if(Object.keys(ratings).length && !confirm("Replace this draft with the selected ratings?")) return;
    ratings=data.ratings; save(); show(index);
  }catch{ $("status").textContent="Choose ratings saved from this packet."; }
};
try{ratings=JSON.parse(localStorage.getItem(storageKey))?.ratings??{};}catch{}
show(Math.max(0,items.findIndex(it=>!complete(it))));
</script></body></html>"""


def score_sheet(directory, sheet):
    key, questions = prepare(directory)
    ratings = decode(key, questions, sheet)
    missing = len(questions) - len(ratings)
    if missing:
        raise ValueError(f"{missing} responses still require owner ratings")
    path = directory / "review-committed.json"
    if path.exists() and _load(path) != sheet:
        raise ValueError("ratings already committed for this packet")
    _put(path, sheet)
    main, dialogue = _read_trials(directory)
    summary = compare(main, dialogue, ratings)
    _put(directory / "comparison.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--ratings", type=Path, help="Complete JSON export from the blind packet"
    )
    args = parser.parse_args()
    try:
        if args.ratings is not None:
            report = score_sheet(args.directory, _load(args.ratings))
            print(report["decision"], args.directory / "comparison.json")
        else:
            _, questions = prepare(args.directory)
            print(
                f"{len(questions)} responses. Open {(args.directory / 'review.html').resolve()}"
            )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

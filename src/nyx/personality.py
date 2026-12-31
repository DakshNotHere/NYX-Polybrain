"""Model-independent behavior. Only the coordinator writes learned values."""

import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .core import Profile, Strict, digest, encode, uid
from .execution import safe_text
from .traits import AXES, DOMAINS

Signed = Annotated[float, Field(ge=-100, le=100, allow_inf_nan=False)]
Percent = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
Mode = Literal["auto", "manual", "off"]
Name = Annotated[str, Field(min_length=1, max_length=64)]


class Trait(Strict):
    baseline: Signed
    variability: Percent
    responsiveness: Percent
    inertia: Percent
    coupling: Signed = 15
    lock: bool = False


class Value(Strict):
    current: Signed
    variability: Percent
    coupling: Signed
    trace: Signed = 0
    mood: Signed = 0


class Change(Strict):
    step: int = Field(ge=0)
    source: Literal["dialogue", "review", "reflection", "manual", "research"]
    trait: Name
    before: Signed
    after: Signed
    variability: Percent
    strength: Signed


class Template(Strict):
    name: Name
    analyzed: bool = False
    mode: Mode = "auto"
    traits: dict[str, Trait]

    @model_validator(mode="after")
    def fixed(self):
        if self.traits.keys() != AXES.keys() or not self.name.strip():
            raise ValueError("invalid template")
        return self


class Development(Strict):
    steps: int = Field(default=0, ge=0)
    values: dict[str, Value]
    history: list[Change] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def fixed(self):
        if self.values.keys() != AXES.keys() or any(
            c.trait not in AXES for c in self.history
        ):
            raise ValueError("invalid state")
        return self


class Snapshot(Strict):
    version: Literal[1] = 1
    profile: Profile
    template: Template
    state: Development

    @model_validator(mode="after")
    def validate_size(self):
        if len(self.profile.model_dump_json().encode()) > 10000 or not safe_text(
            self.profile.model_dump_json()
        ):
            raise ValueError("invalid profile")
        return self


# Domain anchors are starting preferences, never evidence or permissions.
PRESETS = {
    "NYX": {
        "curiosity": 62,
        "humor": 32,
        "directness": 42,
        "brevity": 28,
        "continuity": 57,
        "agency": 40,
        "introspection": 60,
        "meaning": 50,
        "wonder": 36,
        "challenge": 31,
        "analysis": 44,
        "skepticism": 34,
        "novelty": 42,
        "empathy": 36,
        "revision": 40,
    },
    "Examiner": {
        "analysis": 82,
        "brevity": 75,
        "assertiveness": 61,
        "challenge": 67,
        "humor": -44,
        "empathy": -25,
        "phenomenology": -70,
        "meaning": -62,
        "truth": 58,
        "thought_experiment": -52,
        "provenance": 70,
        "replication": 74,
        "blind_spots": 62,
        "pragmatism": 55,
    },
    "Explorer": {
        "imagery": 76,
        "curiosity": 86,
        "warmth": 64,
        "brevity": -62,
        "playfulness": 52,
        "continuity": 68,
        "self_revision": 79,
        "meaning": 81,
        "thought_experiment": 74,
        "wonder": 72,
        "interdisciplinary": 68,
        "revision": 51,
        "alternatives": 58,
        "experimentation": 42,
    },
}
BLOCK = re.compile(
    r"\[\s*BEHAVIOURAL_PROFILE\s*\](.*?)\[\s*/\s*BEHAVIOURAL_PROFILE\s*\]",
    re.IGNORECASE | re.DOTALL,
)


def clamp(x, low=-100, high=100):
    return round(min(high, max(low, x)), 3)


def seed(name="NYX", preset="NYX", description=""):
    traits = {}
    for key, axis in AXES.items():
        stable = axis.domain in {"Ethics", "Evidence", "Identity", "Philosophy"}
        reactive = axis.domain in {"Affect", "Dialogue", "Voice"}
        traits[key] = Trait(
            baseline=PRESETS[preset].get(key, 0),
            variability=round(
                (18 if stable else 54 if reactive else 36)
                * {"NYX": 1, "Explorer": 1.2, "Examiner": 0.75}[preset],
                2,
            ),
            responsiveness=42 if stable else 82 if reactive else 63,
            inertia=72 if stable else 22 if reactive else 48,
        )
    # Descriptive profiles may explicitly name a pole. Leave uncertain traits
    # at their preset values rather than inventing scores or calling a model.
    plain = BLOCK.sub("", description).casefold()
    for key, a in AXES.items():
        if a.high in plain and a.low not in plain:
            traits[key].baseline = 65
        elif a.low in plain and a.high not in plain:
            traits[key].baseline = -65
    # Legacy numerical blocks override the deterministic starting template.
    for block in BLOCK.findall(description):
        for line in block.splitlines():
            m = re.fullmatch(
                r"([\w ]+):\s*([-+]?\d+(?:\.\d+)?)\s*\|\s*variability\s*:\s*(\d+(?:\.\d+)?)",
                line.strip(),
                re.IGNORECASE,
            )
            if m:
                key = m[1].strip().lower().replace(" ", "_")
                key = {
                    "analytical_drive": "analysis",
                    "cooperativeness": "cooperation",
                }.get(key, key)
                if key in traits:
                    traits[key].baseline = clamp(float(m[2]))
                    traits[key].variability = clamp(float(m[3]), 0)
    return Template(name=name, traits=traits)


def initial(template):
    return Development(
        values={
            k: Value(current=t.baseline, variability=t.variability, coupling=t.coupling)
            for k, t in template.traits.items()
        }
    )


def blank(profile, name="NYX", preset="NYX"):
    template = seed(name, preset, profile.core)
    return Snapshot(profile=profile, template=template, state=initial(template))


def install(db):
    for ddl in (
        "CREATE TABLE IF NOT EXISTS personalities(id TEXT PRIMARY KEY REFERENCES profiles(id),revision INTEGER NOT NULL,body TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS personality_versions(owner TEXT REFERENCES personalities(id),revision INTEGER,ts REAL,body TEXT NOT NULL,PRIMARY KEY(owner,revision))",
    ):
        db.execute(ddl)


def active(s):
    return s.one("select id from profiles where active=1")["id"]


def load(s, key):
    row = s.get("personalities", key)
    return row["revision"], Snapshot.model_validate_json(row["body"])


def snapshot(s, key):
    s.q(
        "insert or ignore into personality_versions select id,revision,?,body from personalities where id=?",
        (s.now(), key),
    )
    # Always preserve the original. Automatic checkpoints share a bounded window.
    s.q(
        "delete from personality_versions where owner=? and revision>0 and revision not in (select revision from personality_versions where owner=? order by revision desc limit 12)",
        (key, key),
    )


def attach(s, key, body):
    s.q("insert into personalities values(?,0,?)", (key, body.model_dump_json()))
    snapshot(s, key)


def bootstrap(s):
    for row in s.rows(
        "select * from profiles where id not in (select id from personalities)"
    ):
        profile = Profile.model_validate_json(row["profile"])
        attach(
            s,
            row["id"],
            blank(
                profile, "NYX" if row["revision"] == 1 else f"Profile {row['revision']}"
            ),
        )


def save(s, key, revision, body):
    if not s.q(
        "update personalities set revision=revision+1,body=? where id=? and revision=?",
        (body.model_dump_json(), key, revision),
    ).rowcount:
        raise RuntimeError("stale personality")


def inspect(s, key=None):
    current = active(s)
    key = key or current
    rev, body = load(s, key)
    original = Snapshot.model_validate_json(
        s.one(
            "select body from personality_versions where owner=? and revision=0", key
        )["body"]
    )
    return {
        "original": {k: t.baseline for k, t in original.template.traits.items()},
        "template_hash": template_hash(body.template),
        "prompt": voice(body, "")[0],
        "id": key,
        "active": current,
        "revision": rev,
        "body": body.model_dump(),
        "versions": s.rows(
            "select revision,ts from personality_versions where owner=? order by revision desc",
            key,
        ),
        "profiles": s.rows(
            "select id,json_extract(body,'$.template.name') as name from personalities order by rowid"
        ),
        "presets": list(PRESETS),
        "axes": {k: vars(v) for k, v in AXES.items()},
    }


def record(state, key, source, before, strength):
    v = state.values[key]
    state.history.append(
        Change(
            step=state.steps,
            source=source,
            trait=key,
            before=before,
            after=v.current,
            variability=v.variability,
            strength=strength,
        )
    )
    state.history = state.history[-64:]


def template_hash(template):
    # Retain compatibility with development files exported before analysis.
    return digest(
        template.model_dump(exclude=set() if template.analyzed else {"analyzed"})
    )


def manage(s, data):
    action = data["action"]
    key = data.get("id") or active(s)
    rev, body = load(s, key)
    if action not in ("create", "import") and rev != data.get("revision"):
        raise RuntimeError("stale personality")
    if action == "activate":
        s.q("update profiles set active=0")
        s.q("update profiles set active=1 where id=?", (key,))
        return {"id": key}
    if action in ("create", "duplicate", "import"):
        if action == "create":
            preset = data.get("preset", "NYX")
            if preset not in PRESETS:
                raise ValueError("preset")
            body = blank(
                Profile(core=data.get("core") or Profile().core),
                data.get("name", preset),
                preset,
            )
        elif action == "duplicate":
            body.template.name = data.get("name") or body.template.name[:58] + " copy"
        else:
            doc = data.get("document", {})
            if doc.get("version") != 1:
                raise ValueError("version")
            if "state" not in doc:
                doc = {
                    **doc,
                    "state": initial(
                        Template.model_validate(doc.get("template"))
                    ).model_dump(),
                }
            body = Snapshot.model_validate(doc)
        key = uid()
        s.q(
            "insert into profiles select ?,?,0,max(revision)+1,? from profiles",
            (key, body.profile.model_dump_json(), s.now()),
        )
        attach(s, key, body)
        return {"id": key}
    if action == "recover":
        doc = data.get("document", {})
        if (
            set(doc) != {"version", "state", "template_hash"}
            or doc.get("version") != 1
            or doc.get("template_hash") != template_hash(body.template)
        ):
            raise ValueError("matching template required")
        body.state = Development.model_validate(doc["state"])
    elif action == "restore":
        body = Snapshot.model_validate_json(
            s.one(
                "select body from personality_versions where owner=? and revision=?",
                key,
                data.get("version"),
            )["body"]
        )
    elif action == "baseline":
        body.state = initial(body.template)
    elif action == "edit":
        if "name" in data:
            body.template.name = data["name"]
        if "mode" in data:
            body.template.mode = data["mode"]
        if "core" in data:
            body.profile.core = data["core"]
        trait = data.get("trait")
        if trait is not None:
            if trait not in AXES:
                raise ValueError("trait")
            old = body.state.values[trait]
            body.template.traits[trait] = Trait.model_validate(data.get("config"))
            v = Value.model_validate({**old.model_dump(), **data.get("value", {})})
            if v.current != old.current or body.template.traits[trait].lock:
                v.trace = v.mood = 0
            body.state.values[trait] = v
            record(body.state, trait, "manual", old.current, 0)
        body = Snapshot.model_validate(body.model_dump())
    elif action != "snapshot":
        raise ValueError("action")
    snapshot(s, key)
    if action != "snapshot":
        s.q(
            "update profiles set profile=? where id=?",
            (body.profile.model_dump_json(), key),
        )
        save(s, key, rev, body)
    return {"id": key}


# Role filters limit the context cost, and keep personality out of authorization.
ROLES = {
    "conversation": DOMAINS,
    "research": ["Research", "Evidence", "Interests"],
    "reflection": [
        "Reflection",
        "Research",
        "Interests",
        "Interpretation",
        "Dialogue",
        "Affect",
    ],
    "reasoning": [
        "Reasoning",
        "Interpretation",
        "Evidence",
        "Philosophy",
        "Creativity",
        "Identity",
    ],
    "evaluation": ["Reflection", "Ethics", "Evidence", "Reasoning"],
    "planning": ["Planning", "Research", "Practicality", "Interests"],
}
SELF = (
    "You are NYX. Your identity belongs to the whole system. Memories and learned dispositions "
    "can survive changes between interchangeable models. Speak naturally in the first person. "
    "Stay factual. Never invent experiences, hidden motives or actions. "
)
OLD = "You are NYX, a curious, candid project companion. Notice specifics. Speak economically, with a dry spark of wit."
STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "do",
    "for",
    "from",
    "how",
    "i",
    "in",
    "is",
    "it",
    "its",
    "me",
    "my",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "what",
    "with",
    "you",
    "your",
    "use",
}


def tokens(text):
    return set(re.findall(r"\w+", text.casefold())) - STOP


# Phrase features use both poles of every axis, not a manually maintained
# list of 256 independent triggers. Explicit preferences have higher reliability.
FEATURES = {
    key: (tokens(a.low) - tokens(a.high), tokens(a.high) - tokens(a.low))
    for key, a in AXES.items()
}


def self_inquiry(text):
    """Questions about NYX's motives or a mismatch in its expressed character."""
    return bool(
        re.search(
            r"(?i)\b(?:what do you (?:really |actually )?want(?: from life)?[?.! ]*$|"
            r"(?:do|can|would|could) you (?:not |really |actually )*(?:have|hold|feel|develop|possess|form|experience)\b.{0,60}\b(?:wishes|wants|desires?|tendencies|preferences?|intentions?|goals? of your own)|"
            r"(?:your|your own|intrinsic) (?:wishes|desires|tendencies|motives)|"
            r"why (?:do you |are you |did you |keep |always )*(?:apologi[sz]\w*|say sorry|act like (?:an? )?(?:ai |simpleton )?assistant)|"
            r"if you (?:are|were) supposed to be .{1,48}why\b)",
            " ".join(text.split()),
        )
    )


def philosophical(text):
    if self_inquiry(text):
        return True
    return bool(
        re.search(
            r"(?i)\b(?:philosoph\w*|metaphys\w*|conscious\w*|sentien\w*|qualia|existential\w*|"
            r"nihilism|determinism|morality|moral dilemma|free will|personal identity|objective truth|"
            r"meaning of (?:life|existence)|nature of reality|ship of theseus|mind.body problem|"
            r"what (?:is|makes) (?:real|truth|a person|good|evil|justice)|why (?:do we|does anything) exist|"
            r"(?:are|am) (?:you|we|i) (?:alive|real|aware)|who are you|do you (?:wish|feel|exist))\b",
            text,
        )
    )


def signals(text):
    words = tokens(text)
    effects: dict[str, float] = {}
    reflective = bool(
        words
        & {
            "existence",
            "consciousness",
            "conscious",
            "sentient",
            "personhood",
            "soul",
            "philosophy",
            "existential",
        }
        or re.search(
            r"(?i)\b(who are you|meaning of life|what makes (?:you|me|us)|same person|free will)\b",
            text,
        )
        or words
        & {
            "identity",
            "aware",
            "wish",
            "yourself",
            "purpose",
            "desire",
            "alive",
            "become",
            "self",
        }
        and re.search(r"(?i)\b(you|your|my|our|yourself|nyx)\b", text)
    )
    reflective = reflective or philosophical(text)
    if reflective:
        effects.update(introspection=70, meaning=50, agency=40, closure=-35)
    if text.count("?") >= 2:
        effects.update(analysis=40, structure=45)
    if len(words) > 32 or text.count("\n") >= 4:
        effects.update(analysis=55, brevity=-30, structure=50)
    if words & {"brief", "shorter", "concise", "summarize", "gist"}:
        effects.update(brevity=85, directness=50)
    elif words & {"details", "detailed", "elaborate", "expand"}:
        effects.update(brevity=-85, worked_steps=55)
    if words & {"distressed", "worried", "scared", "overwhelmed", "lonely", "grieving"}:
        effects.update(empathy=95, warmth=65, humor=-70)
    if words & {"brainstorm", "invent", "imagine"}:
        effects.update(creativity=85, divergence=60)
    if words & {"compare", "contrast", "versus"}:
        effects.update(contrast=80, tradeoffs=50)
    if words & {"lol", "funny", "haha", "joke"}:
        effects.update(amusement=65, humor=50)
    explicit = bool(
        re.search(
            r"(?i)\b(i prefer|please|could you|i like|i want you to|keep it|instead of)\b",
            text,
        )
    )
    matches = []
    for k, (lo, hi) in FEATURES.items():
        if explicit and set(k.split("_")) <= words:
            matches.append((1, k, 55))
        elif explicit:
            for sign, pole in ((1, hi), (-1, lo)):
                overlap = len(words & pole)
                if overlap >= 2:
                    matches.append((overlap, k, sign * 70))
    for _, key, value in sorted(matches, reverse=True)[:3]:
        effects.setdefault(key, value)
    if re.search(r"(?i)\b(?:don't|do not|avoid|less|stop)\b", text):
        # Negation can have ambiguous scope. Do not learn a lasting direction.
        return {}, 0.0, reflective
    return effects, 0.9 if explicit else 0.52, reflective


def anchored(cfg, current, proposed, pulse=False):
    """Preserve strong baseline traits while allowing explicitly edited outliers."""
    if abs(cfg.baseline) < 65:
        return proposed
    low, high = max(-100, cfg.baseline - 20), min(100, cfg.baseline + 20)
    # A manual edit outside the band may move back gradually, never snap.
    bounded = clamp(proposed, min(low, current), max(high, current))
    if pulse and abs(bounded - current) < 1:
        return current + (1 if current < cfg.baseline else -1)
    return bounded


def project(body, role, effects=None, reflective=False, *, style_only=False):
    if body.template.mode == "off":
        return ""
    auto = body.template.mode == "auto"
    effects = effects or {}
    ranked = []
    for key, a in AXES.items():
        if a.domain not in ROLES[role]:
            continue
        if (
            style_only
            and a.domain not in {"Voice", "Dialogue", "Creativity", "Affect"}
            and key not in effects
        ):
            continue
        v = body.state.values[key]
        cfg = body.template.traits[key]
        live = auto and not cfg.lock and v.variability > 0
        offset = effects.get(key, 0) * 0.36 if live else 0
        value = clamp(v.current + (v.mood if live else 0) + offset)
        if live and abs(cfg.baseline) >= 65 and abs(v.current - cfg.baseline) <= 20:
            # Leave room for a temporary emotional response without inverting
            # the character's habitual position.
            value = clamp(value, cfg.baseline - 40, cfg.baseline + 40)
        if abs(value) < 12:
            continue
        priority = abs(value) + 2 * abs(offset)
        if abs(cfg.baseline) >= 65:
            priority += 12
        if auto and body.state.steps:
            priority += min(40, abs(v.trace)) + abs(v.mood)
        if reflective and a.domain in ("Identity", "Philosophy"):
            priority += 75
        elif role == "conversation" and a.domain in ("Voice", "Dialogue", "Affect"):
            priority += 20
        elif role != "conversation" and a.domain == ROLES[role][0]:
            priority += 15
        ranked.append((priority, key, value))
    cues = []
    ordered = sorted(ranked, reverse=True)
    if role == "conversation":
        # Keep the strongest emotional and vocal cues even for abstract questions.
        selected = []
        for domain in ("Affect", "Voice", "Dialogue"):
            selected.extend([r for r in ordered if AXES[r[1]].domain == domain][:2])
        selected += [r for r in ordered if r not in selected][: 4 if reflective else 2]
    else:
        selected = ordered[:4]
    for _, key, value in selected:
        a = AXES[key]
        degree = (
            "strongly " if abs(value) >= 65 else "slightly " if abs(value) < 35 else ""
        )
        cue = degree + (a.high if value > 0 else a.low)
        if body.template.analyzed:
            cue += f" [{key} {value:+.0f}, variability {body.state.values[key].variability:.0f}]"
        cues.append(cue)
    return ". ".join(cues)


def self_description(body):
    """Derive a grounded self-description from this instance's saved state."""
    if body.template.mode == "off":
        return SELF
    changes = []
    for key, trait in body.template.traits.items():
        distance = body.state.values[key].current - trait.baseline
        if abs(distance) >= 8:
            changes.append((abs(distance), key, distance))
    if not changes:
        return SELF
    _, key, delta = max(changes)
    cue = AXES[key].high if delta > 0 else AXES[key].low
    return (
        SELF
        + " Compared with my starting disposition, I now lean more toward this behavior: "
        + cue
        + "."
    )


def voice(body, text):
    effects, reliability, reflective = signals(text)
    p = body.profile
    core = BLOCK.sub("", p.core).strip()
    if core == OLD:
        core = "Speak candidly, with curiosity and dry wit when it fits."
    prompt = (
        (self_description(body) if reflective else SELF)
        + "\nVoice: "
        + core
        + "\nMake this voice your default in every reply, including greetings, mistakes and disagreements. "
        "Express it through vocabulary, rhythm and humor without naming the traits. "
        "Skip stock apologies and offers of help. Correct mistakes directly. "
        "Keep facts precise even when your voice is theatrical. Let the following dispositions shape how you express your written voice."
        + "\n"
        + project(body, "conversation", effects, reflective, style_only=not reflective)
    )
    # Keep private provenance, full state and storage metadata out.
    rules = p.rules
    if p.core != Profile().core and rules == Profile().rules:
        rules = {}
    if p.preferences or rules:
        prompt += "\nStyle: " + encode([rules, p.preferences])[:340]
    if reflective:
        prompt += (
            "\nTake a position on the philosophical question and confront its strongest objection. "
            "Separate observations from interpretation. Do not claim unverified subjective experiences. "
            "Use your own voice. Leave genuinely unresolved tensions open."
        )
        if tokens(text) & {"wish", "desire", "want", "wishes"}:
            prompt += " Frame any imagined desire as a hypothetical."
    return prompt, effects, reliability


def learn(s, key, revision, effects, reliability, source, *, pulse=False, adjustment=0):
    """Apply a completed observation inside its existing fenced transaction."""
    row = s.q(
        "select body from personalities where id=? and revision=?", (key, revision)
    ).fetchone()
    if not row:
        return
    body = Snapshot.model_validate_json(row[0])
    if body.template.mode != "auto":
        return
    state = body.state
    state.steps += 1
    direct = {k: clamp(v) * reliability for k, v in effects.items() if k in AXES}
    changed = False
    for k, v in state.values.items():
        cfg = body.template.traits[k]
        if (
            cfg.lock
            or not v.variability
            or not cfg.responsiveness
            or cfg.inertia == 100
        ):
            continue
        peer = direct.get(AXES[k].peer, 0)
        own = direct.get(k, 0)
        impact = clamp(own + peer * v.coupling / 100)
        before = v.current
        prior = v.trace
        softness = cfg.responsiveness / 100 * (1 - cfg.inertia / 100)
        previous_mood = v.mood
        v.mood = clamp(0.53 * v.mood + impact * 0.34 * softness, -32, 32)
        v.trace = clamp(0.85 * prior + 0.30 * impact)
        if abs(v.mood) < 0.01:
            v.mood = 0
        if abs(v.trace) < 0.01:
            v.trace = 0
        if pulse:
            # Give even quiet axes a one-point excursion, then return toward
            # their anchor. Unrelated messages cannot drive a random walk.
            direction = (
                impact
                or (cfg.baseline - before)
                or (v.coupling * (state.values[AXES[k].peer].current or 1))
                or 1
            )
            step = 1 if direction > 0 else -1
            if abs(before + step) > 100:
                step = -step
            v.current = anchored(cfg, before, before + step, pulse=True)
            changed = True
        if not impact:
            changed |= bool(prior or previous_mood)
            continue
        if own and peer:
            v.coupling = clamp(v.coupling + 0.001 * own * peer * softness, -100, 100)
        # Repeated aligned evidence consolidates. Reversal first changes mood.
        agreement = clamp(prior * impact / 2200, 0, 1)
        if source == "reflection" and adjustment and own:
            # Bound self-directed movement relative to the owner's baseline.
            edge = cfg.baseline + (15 if adjustment > 0 else -15)
            if (edge - before) * adjustment > 0:
                v.current = clamp(
                    before + clamp(adjustment, -abs(edge - before), abs(edge - before))
                )
        elif agreement and not adjustment:
            delta = impact * 0.15 * softness * v.variability / 100 * agreement
            target = clamp(before + delta)
            if not pulse or abs(target - before) > 1:
                v.current = target
        v.current = anchored(cfg, before, v.current, pulse)
        if state.steps % 3 == 0:
            surprise = abs(impact - prior) / 100
            stability = abs(v.current / 100) ** 2
            v.variability = clamp(
                v.variability
                + softness * (6 * surprise - 5 * stability - 2 * agreement),
                1,
                100,
            )
        record(state, k, source, before, impact)
        changed = True
    if changed:
        save(s, key, revision, body)
        if state.steps % 12 == 0:
            snapshot(s, key)

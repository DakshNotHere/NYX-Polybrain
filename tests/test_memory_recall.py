"""Synthetic retrieval benchmark. The query labels never enter the search corpus."""

import sqlite3

from nyx.memory import Memory, install

# Topics deliberately overlap. Every document is a separate scoped source.
DOCUMENTS = [
    "The Aster release train leaves every other Wednesday.",
    "Restore a SQLite snapshot before rehearsing rollback of the Aster migration.",
    "Mira owns Aster onboarding and writes the first-use handbook.",
    "Orchard irrigation uses a gravity fed drip line, checked on Thursday.",
    "The orchard rain sensor uses two AA batteries.",
    "Pulse records the p95 time to the first token from the conversation model.",
    "Pulse includes cold load and memory footprint in its calibration report.",
    "The launch checklist requires a signed design review from Mira.",
    "Comet uses a slate background with a copper accent and a high contrast option.",
    "The Comet accessibility test covers keyboard navigation and screen readers.",
    "The parser accepts UTF-8 data and rejects nested archive files.",
    "Notes must contain a source span for every direct quotation.",
    "Aster conversations run on the small model when offline.",
    "The storage team keeps encrypted snapshots for thirty days.",
    "A recovery rehearsal must compare hashes of the restored files.",
    "Keep the greenhouse vents open after watering the seedlings.",
    "Design exports are saved as SVG and PNG files for the launch presentation.",
    "Use local time for quiet hours and UTC timestamps for events.",
    "Check the grant before opening a source file and before publishing a report.",
    "The archive does not contain historical conversation examples.",
]

CASES = [
    ("Aster release train schedule", {0}),
    ("rehearsing rollback", {1}),
    ("onboarding handbook", {2}),
    ("orchard irrigation", {3}),
    ("rain sensor batteries", {4}),
    ("p95 time to first token", {5}),
    ("cold load report", {6}),
    ("design checklist owner", {7}),
    ("slate accent contrast", {8}),
    ("keyboard navigation", {9}),
    ("Aster release and onboarding", {0, 2}),
    ("Comet contrast accessibility", {8, 9}),
    ("Pulse memory and first token measurements", {5, 6}),
    ("orchard drip and rain", {3, 4}),
    ("launch design checklist and exports", {7, 16}),
    ("snapshot rollback retention", {1, 13}),
    ("source span and grant rules", {11, 18}),
    ("parser archive conversation examples", {10, 19}),
    ("Mira handbook and review", {2, 7}),
    ("restore snapshot hashes rehearsal", {1, 14}),
]
PARAPHRASES = [
    ("Who introduces newcomers to Aster?", {2}),
    ("What powers the rain detector?", {4}),
    ("Which hues did we choose for Comet?", {8}),
    ("Is Comet usable without a mouse?", {9}),
    ("How frequently do we ship Aster?", {0}),
    ("How long do we retain snapshots?", {13}),
    ("Can I send zipped archives to the parser?", {10}),
    ("What should stay open after tending to the greenhouse?", {15}),
    ("Do we have examples of old conversations?", {19}),
    ("Which clock applies to quiet periods?", {17}),
]
CORRECTIONS = [
    (
        "Calibration now runs weekly.",
        "Calibration now runs daily.",
        "calibration cadence",
    ),
    ("The manual is French.", "The manual is English.", "manual language"),
    ("Audio delivery uses WAV.", "Audio delivery uses FLAC.", "audio delivery"),
    ("Fixture count is 40.", "Fixture count is 60.", "fixture count"),
    ("Enable previews by default.", "Disable previews by default.", "default previews"),
]
DISAGREEMENTS = [
    ("The archive imports TOML.", "The archive rejects TOML.", "archive TOML"),
    ("Heat requires fan control.", "Heat needs no fan control.", "heat fan control"),
    ("Cobalt ships in April.", "Cobalt ships in May.", "Cobalt ships"),
    ("The simulation passes.", "The simulation fails.", "simulation result"),
    ("Baseline starts at noon.", "Baseline starts at midnight.", "baseline start"),
]


def test_forty_query_gold_source_recall_at_five(tmp_path):
    root = tmp_path / "approved"
    root.mkdir()
    for i, text in enumerate(DOCUMENTS):
        (root / f"{i}.md").write_text(text, encoding="utf-8")
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        install(db)
        memory = Memory(db, [root], tmp_path / "reports")
        memory.index()
        documents = {
            int(r["origin"].split("/")[-1].split(".")[0]): r["id"]
            for r in memory.list()
        }
        cases = [
            (q, {documents[i] for i in labels}) for q, labels in CASES + PARAPHRASES
        ]
        retired = set()
        for old, new, query in CORRECTIONS:
            key = memory.add(old)
            retired.add(key)
            cases.append((query, {memory.correct(key, new)}))
        for a, b, query in DISAGREEMENTS:
            cases.append((query, {memory.add(a), memory.add(b)}))
        retired.add(
            memory.add("Calibration audio previews TOML baseline fixture count manual")
        )
        for key in retired:
            if memory.valid(key):
                memory.forget(key)
        assert len(cases) == 40 and len(PARAPHRASES) == 10
        scores = []
        for query, gold in cases:
            hits = memory.recall(query, limit=5)
            actual = {r["id"] for r in hits}
            assert actual.isdisjoint(retired)
            assert len(hits) <= 5
            for item in hits:
                row = memory.read(item["id"])
                if row["kind"] == "file":
                    original = (root / row["origin"].split("/")[-1]).read_text()
                    assert original[row["start"] : row["end"]] == item["text"]
            scores.append(len(actual & gold) / len(gold))
            if not gold <= actual:
                print("Miss:", query)
        print(
            f"Mean recall@5 {sum(scores) / 40:.3f}. Paraphrases {sum(scores[20:30]) / 10:.3f}. Revised/conflicting {sum(scores[30:]) / 10:.3f}."
        )
        assert sum(scores) / 40 >= 0.85
    finally:
        db.close()

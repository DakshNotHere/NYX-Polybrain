# Shared memory and scoped tools

## Operator setup

Keep the profile's `roots = []` until there is an approved project folder. On Windows a TOML example is `roots = ['C:\NyxEvidence\ProjectA']`. Grant a dedicated local directory containing only material appropriate for the configured local model. Other computers, mapped network shares, links, overlapping roots, the database tree and the artifact directory are outside the intended scope. The platform targets are Windows and Linux with descriptor-backed `/proc/self/fd`.

Stop the runtime before changing grants, then start a new process. Each running instance binds grants to directory identities at initialization. Replacing a directory with an identically named one does not grant access to the new directory. Missing roots do not prevent conversation recall. Reopen the runtime after creating a previously missing root. Restart or resume refreshes the index. There is no background file-system watcher.

The index admits plain UTF-8 `.txt`, `.md` and `.rst` files up to 2 MiB per file. Paths must have ordinary local names. Hidden project entries, reserved names, streams, traversal, junctions, symlinks, hard links, credential-like names and recognized credential patterns are excluded. Directory identities and the final open file handle are checked before consuming bytes. The scanner skips unreadable material. File content is untrusted evidence. A document cannot grant tools, expand read scope or set an output path.

These checks target a single trusted operator and directories under their control. Pattern checks cannot identify every secret. Do not grant a mixed-use or sensitive folder. An attacker with local write access to the process, configuration or underlying database is outside the threat model. Files are revalidated at use, with a short-lived cache within a search. Very large collections increase startup and query cost.

## Source contracts

The store supplies one serialized SQLite connection with row factory `sqlite3.Row`, autocommit, foreign keys and secure deletion. `memory.install(db)` creates the `mem_*` tables, links, FTS5 index, journaling records and triggers inside a savepoint. Writes to memories compose with the caller's transaction. `Memory(db, roots, output)` grants read-only project access and a separate directory for generated artifacts.

- `index()` hashes exact bytes, records origin and revision, and chunks by headings, paragraphs, line breaks and words up to 1,200 characters. Spans are zero-based Unicode code-point offsets with an exclusive end, preserving original line endings. Unchanged versions keep their IDs. Replaced or missing evidence retires dependent records from search.
- `add(text, kind, origin, refs=..., confidence=...)` records user statements, preferences, decisions, procedures, observations or derived claims. Conversational origins use turn IDs. File records can only enter via the index. Summaries, hypotheses and findings require references. A verified claim needs direct file or observation support. A caller still has to judge whether referenced evidence actually supports a claim.
- `read(id)` validates the current record, every dependency and any source hash. `valid(id)` returns a boolean for that same check. Changed files are unavailable even before refresh. `associate(left, right)` adds a recall link without claiming evidential support.
- `recall(query, limit=5, scope="all")` selects bounded literal word cues with stemming, ranks using FTS5 BM25, expands one hop through typed links, discounts speculative material, favors current direct observations and diversifies sources. Lexical retrieval can miss paraphrases lacking common terms. The caller budgets working context separately.
- `affected(id, forget=False)` previews correction. `correct(id, text)` retires the old record and dependent claims and creates a distinct owner correction. The original project document remains unchanged. Corrections retain their source dependencies.
- `affected(id)` previews forgetting. `forget(id)` redacts text and origin across revision history and derived records and removes their search entries. Forgetting one file span covers the whole source and identical indexed copies. A path and content tombstone suppress reimport even after a restart. An explicit owner-side `reauthorize(grant_id, relative)` followed by indexing releases the named path for the current version. Reauthorization is outside the worker tool set.

Forgetting is logical deletion in the active store. UUIDs, redacted metadata and suppression hashes remain. The runtime handles dependent conversation and task records using the affected IDs. Original project files, prior backups, exported artifacts and private evaluation transcripts survive. Keep only needed backups under owner control. Older copies can restore withdrawn information. This feature makes no forensic-erasure claim.

## Execution and crash handling

`execution.execute(memory, request, operation_id=..., authorize=...)` validates dictionaries with strict discriminated schemas. The allowed tools are `search` with a query, bounded limit and optional scope, `read` with an opaque ID plus exact version and span, and `create_artifact` with text. The coordinator owns operation IDs and the authorization callback. Results contain `ok`, `observation`, `error` and `retryable`. The same underlying methods support direct coordinator calls.

Call `publish(key, content, authorize=...)` serially outside work transactions. The 256 KiB limit is on encoded bytes. The store persists the planned operation, root identity and content hash before staging. After writing, syncing and checking bytes, the tool rechecks authorization and publishes under an internally generated Markdown name using a no-overwrite operation. It rereads the target before recording verification. A duplicate operation with the same scope and content returns its existing receipt after revalidation. Mismatches and externally removed verified outputs are denied.

Call `reconcile()` at startup. An already published matching file completes its planned receipt. A matching unpublished stage can be discarded and retried by the original task. A partial or unexpected file remains blocked for owner inspection. Reconciliation never automatically publishes pending content.

## Reproduction

~~~powershell
uv run pytest -q -s tests/test_memory.py tests/test_memory_recall.py tests/test_memory_crash.py
~~~

The Windows offline run passed 83 tests. The synthetic 40-query benchmark recorded mean gold source recall@5 of 1.000, including 10 paraphrases and 10 revised or conflicting cases. These examples have overlapping lexical cues. No model or owner ratings were involved. The publication harness exits real child processes ten times immediately before and ten times immediately after the no-overwrite operation. It checks recovered bytes, receipt count, SQLite integrity and absence of duplicate exports. These checks qualify the memory and publication mechanisms only. Further end-to-end safety checks belong to the coordinator, HUD and live trial suites.

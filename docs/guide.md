# NYX Polybrain operator guide

NYX runs locally. The default browser interface combines chat, a 3D view of the Polybrain and an inspector for evidence, memories and unfinished investigations. Closing the tab lets background work continue.

## Windows desktop

From the checkout, run `uv sync --locked` once. Open `NYX.exe` or run `.\NYX.exe --profile live` to select the configured live profile. First launch asks for a local access code. The optional remembered code stays in Windows Credential Manager. Use `.\NYX.exe --credentials` to change it. The tray menu can reopen the HUD and stop NYX.

The launcher uses the new HUD at `/hud`. A browser opened from the CLI uses the same interface at `/`. The menu links to the classic view at `/classic`. The visualization reads activity from the runtime. Its simulation preview is separate from live model output.

Live mode needs the model installation and benchmark below. On Windows, the launcher starts the standard per-user Ollama installation if the configured dedicated serial endpoint at 127.0.0.1 port 11566 is offline. It leaves the provider available after the HUD closes. Existing Ollama services and other endpoints are left alone.

**Start with the demo profile.** It exercises the real scheduler, storage, file tools, recovery and HUD with simulated model replies. Live results and owner assessments have separate acceptance criteria in the [implementation plan](NYX_IMPLEMENTATION_PLAN.md). See the [foundation specification](NYX_POLYBRAIN_FOUNDATION.md) and [development log](progress.md).

## Chats and restart

Choose **New chat** for a fresh transcript. **History** lists chats with saved messages. NYX still shares memory and personality across chats. **Purge chat** asks for confirmation before deleting that conversation and forgetting its recall records. Replies and investigations that depend on those records can be withdrawn. Personality development, external files and backups are preserved.

Choose **App refresh** in the menu or Classic toolbar to reload installed HUD changes and keep the current chat draft. If NYX detects backend code changes, it offers **Restart NYX**. Restart reloads the runtime and settings while the tray launcher and Ollama stay open. Other tabs need to reconnect. Updates to the launcher, CLI supervisor or dependencies still require exiting through the tray and relaunching NYX.exe.

**Turbo** requests a calibrated 35B model for reasoning, evaluation and planning. It leaves chat on its usual model and reflection on 14B in the standard three-model setup. If 35B is unavailable or exceeds the current limits, NYX shows a fallback and tries 14B. Hover over Turbo to see the planned worker.

In a live profile with multiple models, ordinary replies normally start with a short 14B reasoning brief. If the worker lanes are busy, the speaker can reply directly. The 4B speaker uses the active personality's written voice and relevant traits. Expand **roles used** under a reply to see completed calls. After a successful overlap trial, NYX starts 14B evidence extraction as the 4B reply streams. The HUD shows the observed overlap in milliseconds. Turbo uses the exclusive path. Explicit investigation requests still use the separate project workflow.

After an exchange, NYX reviews up to six recent messages. Research extracts evidence, reflection proposes a conclusion, evaluation can reject it and planning suggests how to use an accepted conclusion. Future briefs can use it as tentative context in the same chat and personality. Foreground turns take priority. Compatible workers can continue in parallel. Unfinished reviews survive restart. Set `coordination = "single"` to skip collaborative processing.

### What happens while you are away

Keep the live runtime open with collaborative background work enabled. After 60 seconds without a response, NYX can review its last answer once. Silence provides no evidence of approval. A new message supersedes the pending silence check. No periodic model call is required to keep the system ready.

- **Selection.** `dialogue.py` hands the review to `agenda.discover`. Planning considers recent context and available records. A contradiction, open question or uncertainty must be relevant and worth investigating. Estimated value, cost and contradiction status influence priority. Duplicate and weak proposals can end here.
- **Continuation.** `runtime.py` dispatches durable `inquiry` tasks. The intention's `state.agenda`, earlier queries, references, hypothesis and pending action travel between workers via SQLite. Reasoning can ask for an approved local search, propose a testable claim or stop. Evaluation checks the candidate independently and can request more evidence. A worker saves its decision and queues any next step in the same transaction. Recovery resumes from the last committed step. Interrupted generation may need to run again.
- **Memory.** `agenda.consolidate` stores reviewed findings with source dependencies and provisional or conflicting status. A revision links to the earlier finding and retires superseded memory. Inspect intentions, findings and the event stream for progress and stopping reasons. The inquiry has no permission to change source documents or operate other apps.
- **Dormancy.** Repetition, missing evidence, rejected claims and exhausted step allowances can end work. Pause, resource pressure and the daily allowance apply across workers. While idle with completed inquiries, NYX checks approved roots with adaptive backoff up to 120 seconds. This costs local indexing work. The relay checks for relevant changes on restart, resume, new messages and indexing. New evidence can reopen a question without a new chat turn. Relevance and duplication checks are heuristic and can miss paraphrases.

See the [isolated recovery experiment](../logs/2026-12-31-cognition.md).

**Auto Turbo** in the menu lets NYX request one 35B critique on a philosophical turn. The 14B worker decides whether a second opinion would help. The Turbo badge indicates the temporary switch. The browser console and runtime events record both transitions. Turning Auto Turbo off leaves manual Turbo available. NYX can inspect its own sanitized runtime counters and model assignments, schedule reviews and adjust adaptive traits. No OS command execution or desktop access is granted by these controls.

With the desktop stopped and its dedicated Ollama service running, use `uv run nyx parallel --profile live` after calibration to qualify groups of configured models. See [provider checks](providers.md) for the acceptance limits. Removing the profile's `parallel.json` with the app stopped restores sequential operation.

## Personalities

Choose **New personality** in the menu or **+ Personality** in Classic. Type a description in your own words, name it and choose **Create & analyze** on a live profile. No chat history is required. The local model returns numbers for 256 traits and adaptability for 16 domains. NYX preserves your wording and automatically includes relevant scores in each role's instructions. Inspect **Prompt preview and trait values**, edit any scores and choose **Activate** to use the personality. **Create personality** skips AI analysis.

To rescore an existing personality, save your description and select **Analyze personality → Analyze saved description**. Alternatively, **Use chats instead** samples up to 12 recent messages apiece from one to four selected chats within the context limit. Analysis preserves locked traits and saves a recovery snapshot before applying changes. The [matrix guide](reports/personality.md) covers development, snapshots and JSON recovery.

## Run from a checkout

Use Git, uv and Python 3.12 with SQLite FTS5 on Windows or Linux. The repository pins Python 3.12. uv can provision it during setup. The first sync needs network access or a populated uv cache. Subsequent demo runs need no inference service. Run commands from the repository root so the editable install can find the evaluation fixtures.

~~~powershell
uv sync --locked --group dev
uv run nyx init --profile demo
uv run nyx doctor --profile demo
uv run pytest -m "not live"
uv run nyx serve --profile demo
~~~

Open the loopback URL printed by the server and enter the single-use pairing code in the page. If the default port 8765 is occupied, add `--port 0` to select a free port. Use a trusted private browser profile. Never share pairing codes or place them in URLs.

For a quick manual test, send “The prototype battery lasted a long time.” Then send “The battery keeps failing after the update.” Inspect **Intentions**, **Steps**, **Reviews** and **Inbox**. Ask “Hi” after the proposal is ready. Open its source links and acknowledge it. Demo text is scripted and carries no evidence of live model quality.

- **Pause** holds background work while keeping chat available. **Resume** releases that hold. **Stop** persists a stopped state and exits. Start the service again and select **Resume** to continue.
- **Ctrl+C** shuts down the process while retaining the previous mode. A new process prints a fresh pairing code. Only a running service advances work.
- The local store has one writer. Shut down the process before maintenance, changing configuration or benchmarking. A pending external model request can take time to drain after interruption.

## Replay the autonomous investigation

~~~powershell
uv run nyx experiment --profile demo
~~~

The command prints the report directory. Open `main.json` to inspect the synthetic complaint, reply, inferred objective, worker assignments, evidence, critique, revised proposal, interruption and delivery. The development cases cover complete, missing and conflicting records and a separate process restart. Inspect `run.json` for the configuration, fixture digest and revision. `summary.json` reports mechanical checks. Each trial uses a temporary store and grants only the assigned synthetic evidence folder.

To run only the installation, command, HUD, isolation and restore smoke tests, use `uv run pytest -q tests/test_cli.py`. Additional checks are `uv run ruff check` and `uv run mypy src`. Node is optional for the JavaScript syntax test.

## Configure local inference

The project runtime never pulls models. Install Ollama and the approved local models first, then check their exact IDs with `ollama list`. The selected trial configuration uses a dedicated Ollama server. Start it in a separate PowerShell terminal and keep that terminal open.

~~~powershell
$env:OLLAMA_HOST = '127.0.0.1:11566'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '2'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_KV_CACHE_TYPE = 'q8_0'
$env:OLLAMA_FLASH_ATTENTION = '1'
ollama serve
~~~

On Linux use the same environment variables with `export NAME=value`. Check that no other client shares this instance. Two models can remain resident when they fit. NYX dispatches one inference call at a time in this configuration.

In the checkout terminal, run `uv run nyx init --profile live`. Edit the existing entries in the printed `config.toml` path. The trial configuration is shown below.

~~~toml
endpoint = "http://127.0.0.1:11566"
models = ["qwen3.5:4b", "qwen3:14b", "qwen4:35b-a3b-q4_K_M"]
serial = true
context = 8192
high = 88
low = 82
roots = []
~~~

Qwen3.5 4B handles dialogue with thinking disabled. Qwen3 14B is the standard worker. The context setting is a ceiling. To test Qwen4 35B even when the memory estimate excludes it, add `--probe-turbo` to the live benchmark or calibration command. This can use most available RAM. The worker must still pass local capability checks. The measured trial uses a short idle timeout and serial dispatch.

This host's live profile pauses background work at 88% system RAM use and resumes after ten seconds below 82%. The defaults for a fresh profile are 85% and 75%. If the scheduler remains under pressure, check RAM and the observed model residency in the HUD and benchmark report. The app can still accept foreground turns while background work waits.

~~~powershell
uv run nyx suggest --profile live
uv run nyx benchmark --profile live --repeats 3
uv run nyx doctor --profile live
uv run nyx serve --profile live
~~~

`suggest` reads hardware and model metadata. **Benchmark before running any live experiment or evaluation.** The benchmark includes calibration and writes `calibration.json` and `benchmark.json` to the profile directory. `calibrate` alone refreshes the service profile. Repeat the benchmark after changing models, hardware, context ceiling, provider or runtime settings.

Doctor exits nonzero for an unready profile. Inspect `reachable`, `provider_error`, `missing`, `missing_roots`, `model_errors` and `models`. A ready profile can use a fallback. The benchmark requires a completed sample per eligible model and preserves failed samples. Check the observed router assignments before interpreting results. Model replacement needs at least two distinct eligible model IDs. For recovery from an interrupted provider request, see [provider details](providers.md).

## Run the live trials

Stop the HUD process first. Keep Ollama running. Choose separate fresh report directories for development and held-out trials. The full suite measures responsiveness, replacement, spontaneous and explicit investigations, dialogue, intention selection, relay fidelity, metacognition and a ten-minute idle interval.

~~~powershell
uv run nyx experiment --profile live --out outputs/live-development
uv run nyx evaluate --profile live --suite foundation --out outputs/live-foundation
uv run python -m nyx.review outputs/live-foundation
~~~

Use the [scorecard instructions](scorecard.md) for individual suites. Review the full set of assigned outcomes against the [rubric](../eval/rubrics/README.md). Follow the [blind owner review](review.md) to record human judgments and compare against the single-model baseline. A completed command or a mechanical pass leaves human judgments pending.

## State, grants and recovery

Each profile has its own `config.toml`, `state.sqlite` and `outputs/` under `~/.nyx/demo` or `~/.nyx/live`. Set `NYX_HOME` before initializing to choose another private local parent directory. Keep databases, sidecars, backups, generated reports, model files and secrets outside version control. This prototype assumes a trusted single-user host.

The default grants no project access. To add material, close the runtime and set `roots` to dedicated, non-overlapping, absolute local folders outside the state directory. For example, `roots = ['C:\NyxEvidence\ProjectA']` grants that folder. Use only approved UTF-8 text, Markdown or reStructuredText files up to 2 MiB each. Exclude credentials and unrelated private files. Startup and resume refresh the index. For a manual refresh on a closed, running-mode profile use `uv run nyx index --profile demo`.

To back up and restore a profile while the service is closed, use the same profile on both commands. The following PowerShell example restores the snapshot it just created.

~~~powershell
$copy = uv run nyx backup --profile demo | ConvertFrom-Json
uv run nyx restore --profile demo --snapshot $copy.snapshot
uv run nyx doctor --profile demo
~~~

Restore replaces the active database after verifying a trusted, compatible snapshot and saving a pre-restore copy. Retain the printed `previous` file until the restored state is verified. Back up configuration, original evidence and output files separately. Restoring an older copy can reintroduce forgotten information. Backups and exports have no automatic expiry. Review them when forgetting information and remove copies that no longer belong in your archive.

See the [local API](api.md), [memory and tool boundaries](memory.md), [recovery checks](recovery.md) and [configuration defaults](../config/example.toml) for operating details.

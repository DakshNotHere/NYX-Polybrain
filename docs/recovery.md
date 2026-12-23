# Recovery and budget checks

These tests use temporary profiles, synthetic conversations and the demo provider. They use the real SQLite store, file tools, scheduler and application controls. No Ollama instance or user documents are required.

~~~powershell
uv run pytest -q tests/test_recovery.py tests/test_store.py tests/test_runtime.py tests/test_crash_matrix.py
uv run pytest -q tests/test_memory_crash.py
~~~

The Windows verification run passed 105 checks in the first command and 20 in the second. In an earlier run both generic demo tests timed out under high host pressure. A host sample showed 98.4% RAM use. They passed after pressure subsided. The dedicated pressure tests inject both 98.4% and unknown availability, verify a foreground turn can still finish, then advance a manual clock through the configured ten-second recovery interval. Production thresholds are unchanged.

## Process termination

The crash matrix runs ten independent processes per boundary. A controller waits for a child to reach the selected point, kills that child, reads the committed state and starts a new runtime against the same database.

|Boundary|Observed state before restart|
|---|---|
|Task claim|A running investigation owns a lease.|
|Generation|A partial conversational reply has streamed to disk.|
|Observation|The project tool has returned and logged its receipt.|
|Publication|The output exists before the task commits its delivery.|
|Acknowledgement|One pending delivery is available before the client acknowledges it.|

Each trial requires a delivery within five seconds of the restarted runtime becoming ready. It checks the original profile, preserved committed rows and IDs, stale lease rejection, a single investigation, distinct findings, no duplicate checkpoint per task, a single acknowledged delivery and a single output with a matching SHA-256 receipt. It also runs SQLite integrity and foreign-key checks. The separate file-level suite kills a process just before and just after publication, ten times each, and retries the same operation ID.

## Limits and controls

- Model usage is reserved before dispatch. Failed or interrupted work with unknown usage keeps the reservation. Settlement is bound to its task, revision and lease. Only a current run can receive a refund. The refund belongs to the original reservation day, including when the call crosses local midnight.
- A hard exit can skip the scheduler's elapsed-time accounting. On orphan recovery, NYX charges time from the claim to the earlier of recovery time and last lease expiry. This can conservatively charge some downtime. Reopening again does not charge the same orphan twice.
- Tests exercise pause, stop, cancellation, stale results, retry backoff, priority, dependency cycles, transient outages, malformed output, fabricated references, changed or unreadable files, injected output-volume exhaustion and a SQLite page limit that causes a real database-full error.
- Twenty completion scripts cover success, duplicate goals, repeated searches and blocked reviews across five topics. Separate tests drive the step, attempt, token, tool, active-time and daily allowances to exhaustion.

These checks cover application process death on a functioning local disk. Hardware power loss, actual inference-server interruption, live latency and human assessment of findings require separate evidence.

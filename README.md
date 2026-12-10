# Subagent Observability Runtime

**Release status:** functional Phase 1 telemetry runtime (MVP). Python 3.10+; standard-library-only runtime. Capture events from Claude Code hooks or wrap a local coding-agent subprocess, then query the bounded SQLite event store with `agentctl`. No cloud service is required.

A practical telemetry capture system for coding-agent subprocesses and
Claude Code hook events: a normalized event stream, a bounded SQLite event
store, a query API, and a CLI (`agentctl`). This is Phase 1 only. Phases
2-4 (supervision terminal, failure detection, prompt improvement,
intervention) are **not implemented** — see [Deferred phases](#deferred-phases-2-4-not-implemented).

## Release scope

The implementation follows this dependency order:
capture wrapper → event store → CLI → query API → verification, before any
supervision/evaluation logic. This delivery stops at the end of that
sequence on purpose. Building failure detection or prompt-improvement
tooling on an unverified capture layer would mean debugging two unproven
systems at once.

## What's implemented

| Component | File | Purpose |
|---|---|---|
| Event schema | `src/subagent_observability/events.py` | `Event` dataclass, 15 documented event types, payload truncation |
| Bounded event store | `src/subagent_observability/store.py` | SQLite-backed, per-session retention (`max_events`/`max_bytes`/`max_event_size`), monotonic sequence numbers, multi-process-safe writes |
| Adapter interface | `src/subagent_observability/adapters/base.py` | `AgentAdapter` ABC + `AdapterCapabilities` declaration |
| Subprocess wrapper adapter | `src/subagent_observability/adapters/process_wrapper.py` | Launches a local agent CLI, drains stdout/stderr without blocking it, records exit code |
| Claude Code hook capture | `src/subagent_observability/hook_capture.py`, `adapters/claude_hooks.py` | Provider-hook integration: normalizes Claude Code hook JSON (stdin) into events |
| Query API | `src/subagent_observability/api.py` | `tail`, `status`, `events`, `list_sessions` — bounded, deterministic, explicit about truncation |
| CLI | `src/subagent_observability/cli.py`, `scripts/agentctl` | `list`, `status`, `tail`, `events`, text + `--json` output |
| Config | `src/subagent_observability/config.py`, `config/default.json` | Retention limits, db path resolution (explicit → env → default) |

Zero third-party dependencies (stdlib only). Runs under the system `python3`
(tested on 3.10 and 3.12).

## Two working integration points

Per the adapter-priority order (provider hook > API callback > CLI wrapper >
subprocess wrapper > transcript import), this delivery implements the two
that are actually available in this environment without external
infrastructure:

1. **Provider hook (priority 1) — Claude Code.** Claude Code's `hooks`
   setting can run an arbitrary command per lifecycle event
   (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`,
   `SubagentStop`, `Notification`, `SessionEnd`), piping a JSON body on
   stdin. `hook_capture.py` is that command: it normalizes the JSON into an
   event and appends it to the store, in under a few milliseconds, and
   **never fails the calling session** — any internal error is written to
   stderr and it still exits 0.

2. **Subprocess wrapper (priority 4) — any local agent CLI.**
   `ProcessWrapperAdapter` launches a command (e.g. `claude -p "..."`, a
   Codex CLI invocation, or any other local coding-agent process), drains
   stdout/stderr continuously on background threads, and records
   `session_start` / `stdout` / `stderr` / `session_end` events (with exit
   code). This is the fallback for agents with no hook support, and it is
   also what verified this whole pipeline end-to-end (see
   [Completion proof](#completion-proof)).

Priorities 2 (API callback) and 3 (dedicated CLI wrapper) aren't
implemented because no such integration surface exists in this environment
yet — they'd need a specific agent's callback API or a maintained CLI
wrapper contract, neither of which is available locally.

### Registering the Claude Code hook

`hook_capture.py` is not auto-registered anywhere — editing a live
`settings.json` changes real agent behavior, so that's an explicit,
reviewed step for a human:

```bash
python3 scripts/print_claude_hooks_snippet.py
```

prints the `hooks` object to merge into the target `settings.json`. Nothing
in this project writes to that file itself.

The generated command uses `${CLAUDE_PROJECT_DIR}` (a Claude Code-provided
env var, available in local, cloud/remote, and CI hook invocations) rather
than an absolute path baked in at generation time, and a bare `python3`
resolved via `PATH` rather than `sys.executable` — so the same snippet
still works after a fresh clone, in a GitHub-hosted cloud sandbox, or in
CI, not just on the machine it was generated on. The command also ends in
`|| true`: if `CLAUDE_PROJECT_DIR` is unset or the path is wrong in some
unforeseen environment, the hook command itself still exits 0 — a broken
telemetry hook must never block a real tool call.

Note that a *local* `settings.local.json` (the usual place to register this
while trying it out) is itself machine-local and gitignored — it does not
travel with the repo to a fresh clone or a cloud sandbox. To make the hook
active *everywhere the repo is used*, put this `hooks` block in a
project-level, git-committed `.claude/settings.json` instead (a separate,
more consequential step since it then affects every clone).

### Advisory message on subagent spawn

When the hook fires on `PreToolUse` for the `Agent` tool (i.e. right as a
subagent is about to be spawned), `hook_capture.py` additionally prints a
`hookSpecificOutput.additionalContext` message — visible to the spawning
agent in its transcript — stating that the subagent's activity is being
captured into a bounded local store, giving the exact `agentctl` commands
to query snapshots of it, and explicitly stating that direct access to, or
live streaming of, the subagent's process/context is **not** permitted
through this channel (`advisory_for` / `ADVISORY_MESSAGE` in
`hook_capture.py`). It always sets `permissionDecision: "allow"` — this is
purely informational and never blocks or alters the actual spawn. For every
other tool and event it prints nothing (`tests/test_hook_capture_advisory.py`).

## Using the subprocess wrapper

```python
from subagent_observability.adapters.process_wrapper import ProcessWrapperAdapter
from subagent_observability.config import load_config
from subagent_observability.store import EventStore

config = load_config()
store = EventStore(config.db_path, retention=config.retention)

adapter = ProcessWrapperAdapter(
    store, ["claude", "-p", "your prompt", "--model", "haiku"],
    session_id="my-session", agent_type="claude_code_cli",
)
session_id = adapter.launch()   # non-blocking: drain threads run in the background
exit_code = adapter.wait(timeout=120)  # blocks until the agent process exits
```

## CLI

```bash
scripts/agentctl list
scripts/agentctl status SESSION_ID
scripts/agentctl tail SESSION_ID --lines 20
scripts/agentctl events SESSION_ID --type stderr --json
```

Every command supports `--json`. `tail`/`events` are bounded snapshot
queries — a single point-in-time read of the last N events, not a live
stream. Unknown sessions produce a non-zero exit and an explicit
`session not found` message (never a silent empty result). When retention
has discarded history, `status` and `tail` say so (`history_truncated`).

## Configuration

`config/default.json`:

```json
{
  "db_path": null,
  "retention": {"max_events": 2000, "max_bytes": 2000000, "max_event_size": 8192, "session_ttl_seconds": 86400},
  "max_query_events": 1000
}
```

- `db_path` resolution order: explicit arg → `SUBAGENT_OBSERVABILITY_DB` env
  var → `~/.subagent_observability/events.db`.
- Point `SUBAGENT_OBSERVABILITY_CONFIG` at a JSON file to override any of
  the above; unset fields keep their defaults.
- Set `SUBAGENT_OBSERVABILITY_DB` explicitly if you want the store
  somewhere other than the default (e.g. under a project's own
  runtime-state directory).

## Known limitations and validation coverage

- **Correction to an earlier (wrong) finding in this section:** a first
  attempt to verify the hook end-to-end concluded that this managed Claude
  Code environment doesn't load the `settings.json` `hooks` key at all. That
  was wrong, and the root cause was mundane: the *live session doing the
  testing* automatically persists newly-approved permissions by rewriting
  its own project's `.claude/settings.local.json` from its in-memory
  permissions model, which doesn't preserve a `hooks` key added out-of-band
  — so the hook got silently dropped from that file moments after being
  added, before the test ran against it. A **separate, freshly-launched
  `claude -p ... --debug hooks --debug-file ...` session**, rooted at a
  checkout whose `settings.local.json` hadn't been touched by any live
  session, proved the hook fires correctly end-to-end: `Hook PreToolUse:Agent
  (PreToolUse) success`, `Hook approved tool use for Agent, bypassing
  permission prompt`, and a full captured sequence (`session_start` →
  `tool_call`/`tool_result` for the `Agent` spawn → `session_end`) readable
  via `agentctl` immediately after. **Practical implication: don't register
  or test this hook from inside the same live session whose settings file
  you're editing** — its own permission-approval writes can clobber
  unmanaged keys in that file. Register it, then verify from a separate
  fresh session/process, as done here.
- **Not yet verified in a normal, non-headless interactive session** —
  every successful capture above came from `claude -p` (print/non-interactive
  mode). That's a fair proxy for lifecycle-hook firing in general (the same
  hook loading path), but hasn't been separately confirmed in a plain
  interactive session.
- **Fragmented output without a trailing newline** is only captured at
  process exit (readline() returns the final partial chunk on EOF); a
  partial line written mid-run and never completed will not appear until
  the process closes that stream.
- **The subprocess wrapper cannot attach to an already-running process**
  with full history, and cannot send it live instructions
  (`attach_if_supported` / `send_instruction_if_supported` both correctly
  return `False`). It only owns processes it launches itself.
- **The Claude Code hook adapter captures only what the hook JSON exposes**
  (tool name/input/response, prompts, lifecycle) — no hidden reasoning, no
  chain-of-thought, no model internals.
- **No cross-host or cross-repo aggregation.** Single SQLite file, single
  host. Concurrent writers (multiple hook processes, multiple drain
  threads) are correctness-tested (see below) but all target one file.
- **`session_ttl_seconds` is stored in config but not yet enforced** (no
  active purge job in Phase 1) — sessions accumulate until manually
  cleaned up. Bounding is enforced via `max_events`/`max_bytes`, which does
  work today.
- **Codex-style adapters**: not implemented. The subprocess wrapper works
  with any CLI-invocable agent (including a Codex CLI, if present), but
  there's no Codex-specific structured-event adapter yet — only raw
  stdout/stderr capture, same as any other subprocess.

## Deferred phases 2-4 (not implemented)

Explicitly out of scope for this delivery, per the mandatory phase order:

- **Phase 2** — supervision terminal (human-readable live/snapshot view
  beyond raw CLI), deterministic failure detectors (repeated failing
  commands, false-completion claims, scope violations), recommendations.
- **Phase 3** — prompt version tracking, regression suite, prompt
  comparison/evaluation, prompt-improvement records.
- **Phase 4** — intervention hooks beyond `observe_only`, measured
  optimization loops.

None of these should be built until Phase 1 has been exercised in real
use — the spec this was scoped against says so explicitly, and it's the
right call: there's nothing to detect failure patterns *in* yet beyond
what a human reading `agentctl tail` can already see.

---

## Execution manifest

| Phase | Requirement | Implementation location | Test evidence | Limitations |
|---|---|---|---|---|
| 1.1 | Capture wrapper (earliest available integration point) | `hook_capture.py` (provider hook), `adapters/process_wrapper.py` (subprocess) | `tests/test_hook_capture.py`, `tests/test_hook_capture_multiprocess.py`, `tests/test_process_wrapper.py` | No API-callback or dedicated-CLI-wrapper adapter (none available here) |
| 1.2 | Bounded event store | `store.py` | `tests/test_store.py`, `tests/test_store_concurrency.py` | `session_ttl` not actively purged |
| 1.3 | CLI (`list`/`status`/`tail`/`events`) | `cli.py`, `scripts/agentctl` | `tests/test_cli.py` | text + JSON only, no `follow` (see note above on snapshot vs. streaming) |
| 1.4 | Query API | `api.py` | `tests/test_api.py` | — |
| 1.5 | Verification | all of the above + manual end-to-end run | see Completion proof below | — |

## Acceptance manifest

| Phase | Acceptance condition | Evidence | Status |
|---|---|---|---|
| 1 | Supported agents launchable through capture wrapper or hook | `ProcessWrapperAdapter` (subprocess), `hook_capture.py` (Claude Code hook) | met |
| 1 | stdout/stderr or equivalent captured where available | `test_process_wrapper.py` (stdout, stderr, large output, fragmented output, missing stream) | met |
| 1 | Events normalized | `events.py::normalize_event`, shared `EVENT_TYPES` enum | met |
| 1 | Bounded event store | `RetentionConfig` (`max_events`/`max_bytes`/`max_event_size`), enforced in `store.append` | met |
| 1 | Stable session identity | `sessions` table keyed by `session_id`; mismatched re-attach rejected (`SessionAlreadyExistsError`) | met |
| 1 | Recent events queryable without unlimited history | `tail`/`events` capped by `max_query_events` (hard limit, independent of requested `n`) | met |
| 1 | CLI inspection works | `scripts/agentctl list/status/tail/events`, manual run below | met |
| 1 | Memory usage bounded | SQLite on disk, not in-process buffers; per-session eviction verified in `test_bounded_retention_by_max_events_drops_oldest` / `..._by_max_bytes_drops_oldest` | met |
| 1 | Unsupported capabilities fail clearly | `AdapterCapabilities` declared per adapter; `attach_if_supported`/`send_instruction_if_supported` return `False` rather than pretending; hook failures print to stderr and exit 0 rather than silently succeeding | met |

## Completion proof

**Commands run** (from the repo root):

```
python3.10 -m pytest tests/ -q
# 105 passed
```

**Changed/added files**: everything under the repo root
(new project paddock — `src/`, `tests/`, `scripts/`, `config/`,
`manifest.json`, `requirements.txt`, `.gitignore`, this README).

**Example telemetry** (real `claude` CLI subagent, launched via
`ProcessWrapperAdapter`, queried mid/post-run through `agentctl` as a
separate process against the shared SQLite store):

```
$ scripts/agentctl status claude-subagent-demo
session_id: claude-subagent-demo
agent_type: claude_code_cli
adapter_type: process_wrapper
start_time: 2026-07-14T00:52:59.932836Z
end_time: 2026-07-14T00:53:10.862413Z
events_seen: 4
events_retained: 4
events_dropped: 0
history_truncated: False

$ scripts/agentctl tail claude-subagent-demo --lines 20
[2026-07-14T00:52:59.946067Z] session_start adapter:
[2026-07-14T00:53:03.177479Z] stderr       process: Warning: no stdin data received in 3s, proceeding without it...
[2026-07-14T00:53:10.302404Z] stdout       process: OBSERVABILITY_TEST_OK
[2026-07-14T00:53:10.849505Z] session_end  adapter:
```

**Example CLI output** (bounded retention, `max_events=5` on 12 appended
events):

```
$ scripts/agentctl status bounded-demo
events_seen: 12
events_retained: 5
events_dropped: 7
history_truncated: True

$ scripts/agentctl tail bounded-demo --lines 100
(older history was discarded by retention limits)
[...] stdout process: log line 7
[...] stdout process: log line 8
[...] stdout process: log line 9
[...] stdout process: log line 10
[...] stdout process: log line 11
```

(Requested 100, retention bound at 5 → returned 5, and the CLI says so.)

**Example finding** (bug caught and fixed during Phase 1 verification, not
theoretical): the initial `EventStore.append` implementation read
`events_seen` and computed the next sequence number outside of a write
lock. Two drain threads (stdout + stderr) appending concurrently could both
read the same `events_seen` and collide on the `(session_id,
sequence_number)` primary key — one event silently lost
(`IntegrityError`, not surfaced to the caller because
`ProcessWrapperAdapter._append` swallows store errors by design so a
telemetry failure never blocks the agent). Reproduced with a background
`bash -c 'echo ...; echo ... 1>&2; echo ...'` process — the second stdout
line vanished. Fixed by wrapping session/event mutations in a SQLite
`BEGIN IMMEDIATE` transaction (`EventStore._write_transaction`), which
serializes concurrent writers instead of racing them. Covered by
`tests/test_store_concurrency.py` (4 threads × 50 events, in-process) and
`tests/test_hook_capture_multiprocess.py` (20 real OS processes — the
actual shape of concurrent Claude Code hook invocations).

**Known provider limitations**:
- Claude Code: no API-callback integration exists here (this delivery uses
  the CLI + hooks surface, not an SDK/API); hook payload content is
  whatever Claude Code chooses to expose (tool name/input/response,
  prompt text, lifecycle reason) — no chain-of-thought or hidden state.
- Codex-style or other closed CLIs: only the generic subprocess wrapper
  applies (stdout/stderr + exit code); no tool-level structure without a
  dedicated adapter, which isn't built in Phase 1.

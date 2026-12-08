# Architecture

A short walkthrough of how BuildApp's main parts fit together. It names the files and symbols to start reading from; the code is the reference for details. Backend paths are relative to `backend/src/flow44/`, frontend paths to `frontend/src/`.

Diagrams: [`architecture.html`](architecture.html) (open it in a browser).

## 1. System map

| Part | What it is | Start at |
| --- | --- | --- |
| Browser IDE | React + Zustand stores, Monaco editor, xterm terminal, preview iframe | `stores/chat.ts`, `services/websocket/` |
| Nginx | Serves the IDE and forwards API, WebSocket, preview and published-app requests to the backend | `frontend/nginx/nginx.conf` |
| Backend | One FastAPI process: REST under `/api`, WebSockets under `/ws`, published apps under `/shared` | `main.py` |
| Postgres | Projects, chat messages, agent events, paused turns, run heartbeats; advisory locks and `LISTEN/NOTIFY` | `db/` |
| Sandbox | One workspace dir and Vite dev server per project, run by the backend process | `sandbox/manager.py` |
| S3 / MinIO | Published app builds | `integrations/s3.py` |
| LLM | Every call goes through the LiteLLM wrappers | `ai/core/provider.py` |
| FLAPI | External data sources the generated apps query | `integrations/flapi/` |
| Directory | Users and groups for sharing and platform access | `integrations/directory/` |

The backend is a single process (one pod in prod). Running agent tasks, live event subscriptions and sandbox registrations live in its memory, so a restart interrupts active runs. Run claims, locks and Stop go through Postgres. On startup (`lifespan`) it reconciles workspaces on disk against the projects table and starts the idle reaper, heartbeat reaper and abort listener.

## 2. A chat turn

A turn is one agent run started from the chat WebSocket (`chat_ws` in `api/chat.py`). At most one turn runs per project.

1. **Claim.** `_start_turn` claims the run by upserting a heartbeat row (`db/heartbeat.py`), refused when a run is already active. Only then does `versioning.check_turn_allowed` take the project's workspace lock and refuse when an old version is being previewed or there are unsaved user edits; a refusal clears the claim. Claiming first keeps the run visible as active while a new project's setup holds the lock. For the rest of the run the heartbeat row, not the lock, marks the project busy.
2. **Prepare.** Only after the claim, save the user message or clear the paused turn being resumed, so a refused turn leaves nothing behind.
3. **Run.** `_run_agent_safe` runs the agent as a background task while `_heartbeat_until_done` refreshes the heartbeat and enforces `AGENT_RUN_TIMEOUT`.
4. **End.** On finish or failure, `versioning.commit_turn` commits any workspace changes; a failure first reports `phase: idle` and an `error`. On Stop, `discard_agent_response` resets the workspace to the last commit and trims the events and messages after the request, which stays in history. A stopped Execute or interview re-pauses so the user can try again. The heartbeat is then cleared.

**Stop** (`services/run_abort.py`) sends `pg_notify('run_abort')`, which wakes the watcher in the heartbeat loop and cancels the run. **Crashed runs:** the heartbeat reaper deletes stale heartbeats and reports "Agent run was interrupted".

## 3. Agents

```
message ──► AgentRouter ─┬─ new project + interview mode ─► Interview ─┬─ questions ─► pause awaiting_interview
                         │                                             └─ none ──────► Plan
                         ├─ new project ──────────────────────────────────────────────► Plan ─► pause awaiting_approval
                         └─ existing project ─────────────────────────────────────────► FollowUp

plan_response accept ─► Execute        fix_error ─► FixError
```

- **Routing** (`ai/agents/routing.py`). A project is new until it has an `action_complete` event, so a first plan that was never approved still counts as new. Plan approval, interview answers and Fix skip the router and are wired directly in `chat_ws`.
- **Paused turns** (`db/paused_turn.py`). Interview and Plan end their run by saving their state as `awaiting_interview` or `awaiting_approval`. The user's reply starts a new turn that loads it.

### Engines

- **`Flow`** (`ai/core/flow.py`). Used by Plan, Execute and FixError. It is a machine of named async steps `state → state`, where the next step is given by name or chosen from the state. A run is capped at 50 steps. Flow has no error handling of its own, so each step decides what a failure means.
- **`ReActFlow`** (`ai/core/react_flow.py`). Used only by FollowUp. Each round it calls the model with tools, runs the requested tools one after another, and feeds their results back. It ends on a plain-text reply or after 15 rounds.
- **Prompts** are Jinja templates in `ai/agents/<name>/templates/`, with shared parts in `ai/agents/templates/`. Replies requested as JSON are parsed leniently (`parse_json_response` in `ai/helpers.py`), and a malformed reply becomes `{}`.

### Inside each agent

Each agent lives in `ai/agents/<name>/agent.py`.

| Agent | Steps |
| --- | --- |
| Interview | `ask`: one call writes multiple-choice questions, then the turn pauses. With no questions it goes straight on. `apply_answers` appends the answers to the request as "Clarifications"; a skipped question means "pick a sensible default". |
| Plan | `fetch_data_sources` → `design` (architecture and UX as two parallel calls; a failed call yields an empty design) → `build_overview` → `persist` (pauses with the `BuildState`). Modify (`rebuild_with_feedback`) rewrites only the overview. |
| Execute | `build_plan` creates a `WorkPlan` of tasks, each with its `files` and `depends_on`. `execute_tasks` runs the tasks concurrently with no cap, starting each one as soon as its own `depends_on` tasks have finished (`run_tasks_by_dependencies`). A task sees its dependencies' files in full and other files as exports only. Files outside its `files` list are rejected. `validate` runs `tsc --noEmit` and `pnpm build` in parallel. `fix_errors` rewrites whole files, up to 10 times. `summarize` saves the project summary. Execute saves no chat message. |
| FollowUp | Its context is the project summary, the file tree and the chat history. The history is trimmed from the oldest message once it passes `AI_HISTORY_CHAR_BUDGET` (600,000 characters). The ReAct loop runs over `grep`, `glob`, `read_file`, `write_file` and `edit_file`. The answer and every tool step are saved to the chat. |
| FixError | Runs only when the user clicks Fix: `discover` (the error's file, or up to 10 files in `src/`) → `generate` (search-and-replace edits, each of which must match exactly once) → `write` → `validate` (`pnpm build`) → `retry`, up to 3 times. It completes even if the build still fails. |

Build validation matches "error" or "failed" in the output, not exit codes (`run_build_command` in `sandbox/pnpm_mixin.py`), so a passing build that prints either word counts as failed.

### Guardrails and memory

- **Files.** Every sandbox path is checked to stay inside the workspace (`BaseSandbox._safe_path` in `sandbox/base.py`). Writes are also checked against the protected files, such as `package.json`, the Vite config, `.env*`, `src/api/**` and `src/auth/**` (`normalized_path_or_reject` in `ai/file_safety.py`).
- **Memory.** Only FollowUp reads `chat_messages`. Plan and Execute work from the request and the saved `BuildState`. After a build, the project summary is all later agents know about it.
- **Stop.** Stop cancels the agent's asyncio task wherever it is waiting. Agents don't check for cancellation themselves, and the rollback in `api/chat.py` cleans up.

**Data sources.** Picking a data source in chat sends its ids with the message. The agent fetches it from FLAPI, and a typed TS module is generated into `src/dataSources/` without the LLM (`ai/agents/analyze_data_source.py`). The generated app calls that module.

## 4. Events

Agents reach the browser only through events (`db/events.py`).

- `emit_event` stores an event in `agent_events` and pushes it live. `emit_transient` only pushes it: streamed file contents, `run_released`, version previews.
- On opening a project the frontend fetches the stored events and replays them all through the send-message handler (`stores/chat.ts`, `stores/chatHandlers.ts`). Stored events are the source of truth for chat history; the chat messages table is the LLM's conversation memory.

## 5. Sandbox and preview

`SandboxManager` (`sandbox/manager.py`) owns one sandbox per project:

- **Create:** copy `backend/pnpm-project-template`, stamp `vite.config.ts`, run `pnpm install`, start the dev server, commit "Version 0".
- **Wake:** take a free port and make sure `pnpm dev` is running. The chat socket and the preview proxy wake it.
- **Suspend:** the idle reaper kills the processes and frees the port after `SANDBOX_IDLE_TTL_SECONDS`. Files stay on disk.

`AIB_SANDBOX_MODE` picks the sandbox class: `local` (the default, used in prod) runs processes directly, `namespaced` runs them under nsjail. `backend/Dockerfile` sets `namespaced`, but prod overrides it.

**Preview** (`api/preview.py`) proxies the iframe to the dev server, shows a loading page while it starts, adds the preview toolbar for users with write access, and counts page views. Vite HMR goes through a WebSocket proxy that holds the workspace lock while forwarding updates to the browser, so the browser never sees a half-finished checkout.

Other per-project sockets: terminal (admins only in `local` mode), server log, and errors, which watches the dev-server log for build errors.

## 6. Versioning

Each workspace is a git repo on `main` (`services/versioning/`), and every operation runs under a per-project Postgres advisory lock.

- A turn that changes files commits a version and emits `version_committed`. A turn that changes nothing commits nothing.
- Edits the user makes in the editor must be saved as a "Your edits" commit or discarded before the next turn.
- Previewing checks out an old commit detached; turns and edits are refused until the user exits the preview.
- Restoring moves `main` back to that commit and trims later events and messages.
- Only shas recorded in `version_committed` events are accepted, so raw client input never reaches git.

## 7. Publish

Publishing (`logic/publish.py`) runs `pnpm build` in the sandbox, uploads `dist/` to S3 under `published/{project_id}/`, and saves the handle: the chosen slug or the project id. Files dropped since the last publish are tagged and expired by a bucket lifecycle rule.

`/shared/{handle}/…` (`api/shared.py`) needs no sign-in. It resolves the handle, serves the files from S3, falls back to `index.html` for client-side routes, and counts page views. The sandbox can be asleep.

## 8. Access

- The backend verifies JWTs from the `Authorization` header or the auth cookie; WebSockets use the cookie (`api/deps.py`).
- A project the user has no permission on returns 404, so private projects don't leak their existence.
- Roles (viewer, editor, publisher, maintainer, plus owner) are granted to users or directory groups (`auth/permissions.py`). System admins have access to every project.

## Where to start

1. `api/chat.py`: the turn lifecycle; everything else hangs off it.
2. `ai/agents/routing.py`, then the Plan and Execute agents: the build path.
3. `ai/core/flow.py` and `ai/core/react_flow.py`: the two agent engines.
4. `db/events.py` and `stores/chatHandlers.ts`: how the UI hears about it.
5. `services/versioning/service.py` and `sandbox/manager.py`.

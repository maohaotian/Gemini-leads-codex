---
name: lead-codex
description: >-
  Coordinate parallel OpenAI Codex workers through the bundled codex app-server
  MCP tools (`codex_start_worker`, `codex_resume_worker`, `codex_fork_worker`,
  `codex_steer_worker`, `codex_worker_status`, `codex_cancel_worker`,
  `codex_list_threads`, `codex_read_thread`, `codex_cleanup_worktree`) whenever
  coding, scripting, or analysis can be delegated.
---

# Lead Codex orchestration (v2.1 · `codex app-server` MCP)

All Codex delegation uses the bundled zero-dependency `codex` MCP server, which manages a persistent local `codex app-server` connection, saved worker aliases, and Git worktrees. You do **not** need to hand-craft `codex exec` shell pipelines.

## 1. Tool Reference

| Tool | Purpose |
| :--- | :--- |
| `codex_list_threads` | List local Codex threads (optionally filtered by `cwd` or `search_term`) with saved aliases and live running state. |
| `codex_start_worker` | Start a fresh Codex thread (for a new unrelated project, independent blind audit, or when no warm thread exists). Supports `alias`, `worktree=true`, `create_cwd=true`, `sandbox` (`workspace-write` / `read-only`), `writable_roots`, `effort`, `model`, `output_schema`, and `wait`. |
| `codex_resume_worker` | Continue an existing warm thread by `alias` or `thread_id` (preserving persistent prompt cache; accepts optional `cwd`, `sandbox`, `effort`, `model`, `output_schema` overrides). |
| `codex_fork_worker` | Fork an existing warm thread (`source_alias` or `source_thread_id`) into an independent parallel thread inheriting its prior context and prompt cache (`thread/fork`). Supports `alias`, `cwd`, `worktree=true`, `create_cwd=true`, `sandbox`, `writable_roots`, `effort`, `model`, `output_schema`, and `wait`. |
| `codex_steer_worker` | Inject mid-flight course corrections into a currently running worker's active turn (`turn/steer`) without restarting it. |
| `codex_worker_status` | Inspect one (`alias`/`thread_id`), several (`thread_ids`), or all tracked workers; set `wait_for_completion=true` to await a parallel batch. Includes `git_status` for worktree workers. |
| `codex_cancel_worker` | Cooperatively interrupt a running worker's active turn (`turn/interrupt`). |
| `codex_read_thread` | Read the recent user/assistant turns from any local Codex thread (including historical sessions). |
| `codex_cleanup_worktree` | Cleanly remove a finished managed worktree under `<repo>/.codex-tasks/worktrees/` (and optionally delete its `codex/*` branch). |

## 2. Cache-Aware Thread Lifecycle: `resume` vs. `fork` vs. `start`

Codex maintains persistent/extended prompt caching per thread. Reusing warm context avoids paying to re-explore files and schemas from scratch — think of workers as **context slots / Git branches**, not personas or one-off step names:

- **Name aliases after durable workstreams, not single steps** (e.g., `exp-main`, `backend`, `cli-tools` rather than `step1-build-tables` or `step2-fit-audit`).
- **Prefer `codex_resume_worker` (sequential work on the same project/experiment):**
  - Continuing to the next experimental stage, follow-up analysis, or iterative feature change on the same codebase/dataset (even in a new subdirectory — pass the new `cwd` to `codex_resume_worker` instead of spawning a fresh thread).
  - Hot-reworking a failed verification check or recovering an interrupted run.
- **Prefer `codex_fork_worker` (parallel branches sharing project context):**
  - Fanning out 2+ concurrent experiments, ablations, or multi-module code edits once a parent worker already understands the repo/dataset. Each forked worker inherits the parent's context and prompt cache while running independently in its own `worktree=true` or `create_cwd=true` directory.
- **Use `codex_start_worker` (fresh clean thread):**
  - Starting an unrelated project/topic or a completely disjoint subsystem with zero shared files.
  - Running an independent adversarial review / blind audit (never reuse the implementer's thread when auditing for bias or leakage).
  - Intentionally resetting after a thread's history has grown overly noisy or off-track.

## 3. Choose Isolation Mode & Write Crisp Briefs

| Assignment | How to Dispatch |
| :--- | :--- |
| **Concurrent Git code edits** | Call `codex_start_worker` with `cwd="<repo_root>"`, `worktree=true`, `alias="<short-name>"`, and `wait=false`. Each worker edits in its own managed worktree under `<repo_root>/.codex-tasks/worktrees/` (automatically excluded via `.git/info/exclude`). Workers leave working-tree edits for Lead review rather than committing inside the sandbox. |
| **Single-writer Git edit** | Same as above, or set `worktree=false` when only one worker touches the checkout. |
| **Analysis, scripting, or non-Git work** | Pass a dedicated `<worker_dir>` as `cwd` with `create_cwd=true` (or omit `cwd` with `create_cwd=true` to auto-create an isolated directory under `~/.gemini/codex-workers/`). Treat source data and tracked repo files as read-only inputs. |
| **Read-only code review / audit** | Set `sandbox="read-only"` so the worker cannot mutate files. |
| **Remote GPU server** | Run training, evaluation, or heavy inference directly on the remote host via SSH rather than staging locally. |

Every `prompt` brief MUST be self-contained and specify:
1. **Goal** — exact question, feature, fix, or deliverable and acceptance criteria.
2. **Inputs** — exact absolute paths and verified column/schema facts (worktree-relative paths for code edits).
3. **Outputs** — exact files and formats to produce (use `output_schema` when you want strict JSON in `last_message`).
4. **Guardrails** — stay within assigned scope; never fabricate unmeasured numbers; report exact test commands and outcomes (for code) or sample sizes, denominators, units, and exclusions (for data).
5. **Self-Verification** — instruct the worker to run tests/lint or reconcile totals/counts against source files before finishing.

Tune reasoning depth per task with `effort`: `"low"` or `"medium"` for straightforward scripts/boilerplate, `"high"` for subtle refactors or debugging. Only pass `model` when the user explicitly requests a specific Codex model.

## 4. Parallel Fan-Out, Mid-Flight Steering & Verification

1. **Parallel launch**: Call `codex_fork_worker(..., wait=false)` (when branching from a warm project worker to share prompt cache) or `codex_start_worker(..., wait=false)` (when starting fresh) for every ready independent slice in a single turn.
2. **Await & monitor**: Call `codex_worker_status(thread_ids=[...], wait_for_completion=true, timeout_seconds=150)` (keep per-call waits ≤ 150s to stay cleanly within MCP client timeouts; repeat if still running) to collect results once slices finish.
3. **Mid-flight steering / cancel**: If requirements change or a worker drifts while running, call `codex_steer_worker(alias=..., prompt=...)` to adjust course in-flight, or `codex_cancel_worker(alias=...)` to interrupt cleanly.
4. **Strict Lead verification**: Never trust `last_message` alone:
   - **Code**: Inspect `git status` and `git diff` in each worktree, verify tests actually ran and passed, integrate accepted edits into the main checkout, re-run cross-module tests, and call `codex_cleanup_worktree(alias=..., delete_branch=true, force=true)`.
   - **Data**: Independently reconcile sample counts, totals, units, NaNs, and metric signs (e.g., lower LPIPS vs. higher PSNR) against source files.
5. **Hot-rework on rejection**: Call `codex_resume_worker(alias=..., prompt=...)` pointing to the exact file/line, failing test, or numerical discrepancy, then re-verify before accepting.

## 5. Windows Sandbox Guardrails

- **Never pass giant multi-GB repositories or game-engine trees in `writable_roots`** (the MCP server also guards against large Git roots on Windows to prevent `icacls` sandbox ACL stalls).
- **Avoid placing worker `cwd` inside `%TEMP%` or `~/.codex/` on Windows**: Codex's Windows sandbox applies restricted DACLs there that can raise `Access is denied` when the host reads output files. Use a normal project path or `create_cwd=true` (which creates directories under `~/.gemini/codex-workers/` with standard inherited ACLs).
- Instruct workers to write output files directly into their destination directory (or via a temp file in that same directory), never via `os.replace()` from system `%TEMP%`.

## 6. Cross-Stream Synthesis

Lead with verified findings and decision-ready numbers/tables. Clearly note what each worker handled, any rejected/reworked checks, and link directly to verified files/reports (`file:///` links where supported).

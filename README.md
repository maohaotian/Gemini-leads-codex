<div align="center">
  <img src="./assets/logo.svg" width="96" alt="Gemini Leads Codex logo">
  <h1>Gemini Leads Codex</h1>
  <p><strong>Let Gemini (Antigravity) lead, plan, and verify — while a persistent OpenAI Codex <code>app-server</code> worker fleet does the coding.</strong></p>
  <p>
    <img src="https://img.shields.io/badge/Lead-Gemini%20(Antigravity)-5145a5" alt="Lead: Gemini (Antigravity)">
    <img src="https://img.shields.io/badge/Workers-Codex%20app--server%20MCP-087e80" alt="Workers: Codex app-server MCP">
    <img src="https://img.shields.io/badge/Version-2.1.1-2563eb" alt="Version 2.1.1">
    <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-238636" alt="MIT License"></a>
    <img src="https://img.shields.io/badge/OS-Windows%20%2F%20macOS%20%2F%20Linux-475569" alt="Windows / macOS / Linux">
  </p>
  <p><a href="./README.md">English</a> | <a href="./README.zh-CN.md">简体中文</a></p>
  <p>
    <a href="#installation">Install</a> ·
    <a href="#one-click-live-toggle">One-Click Toggle</a> ·
    <a href="#example-prompts">Examples</a> ·
    <a href="#works-well-with-optional">Works Well With</a> ·
    <a href="#references--acknowledgments">References</a>
  </p>
</div>

## Why Gemini as Lead + Codex as Workers?

Most coding workflows force one model to do everything in a single crowded chat window. **Gemini Leads Codex** splits the job cleanly by what each model does best:

- **Antigravity (Gemini) acts as Tech Lead.** It uses its large context window to understand your codebase, clarify requirements, split work into non-overlapping slices, steer workers mid-flight, independently inspect every diff and metric, and synthesize the final answer.
- **Persistent `codex app-server` MCP acts as your parallel worker fleet.** Instead of fragile shell escaping around one-shot `codex exec` calls, v2.0 ships a **zero-dependency Python 3 standard-library MCP server** bundled directly inside the plugin. Antigravity calls typed `codex_*` tools natively to start parallel workers, isolate Git worktrees, resume named sessions, steer running turns mid-flight, and interrupt gracefully.
- **Zero bloat.** No `pip install`, no heavyweight role personas, no `tmux` lock-in, and no manual background daemon setup — Antigravity starts and stops the bundled MCP server automatically when you toggle the plugin.

## How It Works

<p align="center">
  <img src="./assets/architecture.svg" alt="Gemini Leads Codex orchestration workflow" width="100%">
</p>

Gemini never takes a worker's summary at face value:

- **For code edits**, Gemini inspects `git diff` and `git status` inside each worker's managed Git worktree, verifies tests ran and passed, integrates accepted edits, and calls `codex_cleanup_worktree`.
- **For data & benchmarks**, Gemini reconciles counts, totals, units, and formulas directly against the source files.

## Key Features (v2.1)

| Feature | What It Gives You |
| :--- | :--- |
| **Native `codex app-server` MCP (`9 tools`)** | Zero-dependency Python 3 stdlib MCP server (`server/codex_mcp_server.py`) talking JSON-RPC 2.0 directly to persistent `codex app-server` — no fragile shell-quoting or `codex exec` cold-start overhead. |
| **Cache-preserving `resume` + `fork`** | Keep durable workstream threads warm via `codex_resume_worker` (even across subdirectories) to maximize Codex prompt cache hits, and fan out parallel work via `codex_fork_worker` (`thread/fork`) so parallel branches inherit parent context and cache instead of cold-starting. |
| **Mid-flight steering & graceful cancel** | Course-correct a running worker mid-turn via `codex_steer_worker` (`turn/steer`) without restarting, or stop it cleanly via `codex_cancel_worker` (`turn/interrupt`). |
| **Named worker aliases & full history** | Give workers durable workstream aliases (`alias="exp-main"`, `alias="backend"`), browse all local Codex threads (`codex_list_threads` + `codex_read_thread`), and resume or fork any thread by alias. |
| **Managed Git worktree isolation** | `codex_start_worker(worktree=true)` and `codex_fork_worker(worktree=true)` create isolated worktrees under `<repo>/.codex-tasks/worktrees/` (auto-excluded via `.git/info/exclude`) and clean them up with `codex_cleanup_worktree`. |
| **Strict JSON outputs & per-task effort** | Enforce machine-readable JSON via `output_schema` and tune reasoning depth per slice via `effort` (`low` / `medium` / `high` / `xhigh` / `max`). |
| **Hardcoded Windows guardrails** | Auto-selects native `codex.exe` (skipping `.cmd` shims), prevents `git` stdin pipe deadlocks, avoids `mkdtemp()` ACL stripping, guards against huge `writable_roots` `icacls` stalls, and releases handles cleanly on worktree removal. |
| **One-click live toggle** | Enable or disable the plugin anytime in Antigravity Customizations — Antigravity automatically starts and stops the bundled MCP server with zero restart. |

### Bundled MCP Tools

| Tool | Purpose |
| :--- | :--- |
| `codex_list_threads` | List/search all local Codex threads with saved aliases and live running state. |
| `codex_start_worker` | Start a fresh worker thread for a new unrelated project or independent blind audit (`wait=false`, optional `worktree=true`, `alias`, `effort`, `output_schema`). |
| `codex_resume_worker` | Continue an existing warm thread by `alias` or `thread_id` (reuses prompt cache; supports optional `cwd` switch). |
| `codex_fork_worker` | Fork an existing warm thread (`source_alias` / `source_thread_id`) into an independent parallel thread inheriting parent context and prompt cache (`thread/fork`, optional `worktree=true` / `create_cwd=true`). |
| `codex_steer_worker` | Inject mid-flight instructions into an active running turn (`turn/steer`). |
| `codex_worker_status` | Inspect or await (`wait_for_completion=true`) one, several, or all tracked workers, including worktree `git_status`. |
| `codex_cancel_worker` | Cooperatively interrupt a running turn (`turn/interrupt`). |
| `codex_read_thread` | Read recent turns from any local Codex thread (supports paginated history). |
| `codex_cleanup_worktree` | Remove a managed worktree (and optionally delete its `codex/*` branch). |

## Prerequisites

- **Google Antigravity** (App, IDE, or `agy` CLI)
- **Python 3.8+** on `PATH` (standard library only — **zero `pip` packages required**)
- **Git** (for managed worktree code edits and `git clone` installation)
- **OpenAI Codex CLI** installed and signed in (`codex login`)

```sh
npm install -g @openai/codex
codex login
```

> Make sure you are on a recent Codex CLI release supporting `codex app-server` v2. You can also set `CODEX_BIN` to point to a specific native `codex` binary, or set `CODEX_USE_DAEMON=1` if you run a shared `codex app-server daemon start` in an external terminal.

## Installation

### Option A · Antigravity CLI (Recommended)

```sh
agy plugin install https://github.com/maohaotian/Gemini-leads-codex
```

*(Note: The plugin package ID in `plugin.json` is `lead-codex` — display name **Lead Codex** — to comply with Antigravity Marketplace naming guidelines while linking directly to this repository.)*

### Option B · Manual Global Install

**macOS / Linux**

```sh
mkdir -p ~/.gemini/config/plugins
git clone "https://github.com/maohaotian/Gemini-leads-codex.git" ~/.gemini/config/plugins/gemini-leads-codex
```

**Windows PowerShell**

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.gemini\config\plugins" | Out-Null
git clone "https://github.com/maohaotian/Gemini-leads-codex.git" "$HOME\.gemini\config\plugins\gemini-leads-codex"
```

### Option C · Workspace-Only Install

Run inside a specific project root if you only want the plugin active for that repository:

```sh
git clone "https://github.com/maohaotian/Gemini-leads-codex.git" .agents/plugins/gemini-leads-codex
```

*(Note for macOS / Linux users: if your machine only provides `python3` without a `python` symlink, update `"command": "python"` in `mcp_config.json` to `"python3"`.)*

## Updating

- **Antigravity CLI install:**
  ```sh
  agy plugin install https://github.com/maohaotian/Gemini-leads-codex
  ```
- **Manual `git clone` install (global):**
  ```sh
  git -C ~/.gemini/config/plugins/gemini-leads-codex pull --ff-only
  ```
- **Workspace install:**
  ```sh
  git -C .agents/plugins/gemini-leads-codex pull --ff-only
  ```

> Watch this repository on GitHub (or subscribe to Releases) to get notified whenever a new version ships. Antigravity picks up updated files automatically without needing to reconfigure your toggle state.

## One-Click Live Toggle

Once installed, Antigravity discovers and loads **Gemini Leads Codex** (including its bundled MCP server) automatically — **no restart required**.

Open **Antigravity Customizations → Gemini Leads Codex** (or click [Gemini Leads Codex](customization://gemini-leads-codex) inside Antigravity) to flip the switch anytime:

- **ON** — Antigravity starts the bundled `codex app-server` MCP server; Gemini operates strictly as Tech Lead and automatically delegates coding, scripting, and heavy analysis to parallel Codex workers.
- **OFF** — Antigravity stops the bundled MCP server and immediately restores normal Gemini solo execution on the very next turn.
- **Single-turn escape hatch** — Even while ON, just add *"do this yourself directly without Codex"* to keep one quick task with Gemini without toggling the plugin off.

## Example Prompts

When the plugin is enabled, **you never need to micromanage workers, worktrees, or MCP tool names**. Just describe your task naturally — Gemini handles decomposition, parallel dispatch, steering, verification, and rework behind the scenes.

### 1. Multi-module feature implementation

> Add a `--dry-run` flag to the importer across `cli/` and `storage/`, update the tests, and verify on a fixture that it prints planned writes without touching the destination directory.

*What happens automatically:* Gemini maps the interface between `cli/` and `storage/`, launches two parallel `codex_start_worker(worktree=true, wait=false)` workers, awaits them with `codex_worker_status`, inspects both diffs and tests, hot-reworks any issue via `codex_resume_worker`, integrates accepted edits, and cleans up both worktrees.

### 2. Benchmark / data analysis

> Compare `baseline.csv` and `candidate.csv`. Each row is one request; count `status=ok` as success and keep timeouts in the denominator. Verify both success rates and tell me the delta in percentage points.

*What happens automatically:* Gemini assigns each CSV to an isolated worker directory with an `output_schema`, runs parallel workers, independently reconciles counts and denominators against the raw files, and returns a decision-ready table.

### 3. Single-turn Gemini-only override

> Please do this yourself directly without Codex. Read `cli/help.py` and tell me whether the help text already mentions `--dry-run`.

*(Short Q&A and 1–2 file lookups are also handled directly by Gemini, and jobs hosted on a remote GPU server are executed directly over SSH without local staging.)*

## Works Well With (Optional)

- **[Conductor](https://github.com/gemini-cli-extensions/conductor)** *(independent third-party plugin by `gemini-cli-extensions` — **not bundled** with Gemini Leads Codex)*

  **What it is:** Conductor is a standalone open-source plugin for **Spec-Driven Development**. Before writing code, it guides you to create persistent project context and per-feature `spec.md` / `plan.md` files inside your repository so long-running, multi-session projects stay on track.

  **Why they pair well:**
  - **Conductor** owns *what to build and how to track progress across sessions* (`spec.md` & `plan.md`).
  - **Gemini Leads Codex** owns *executing each implementation step via parallel Codex workers and verifying the output*.

  Install Conductor separately if you want both:
  ```sh
  agy plugin install https://github.com/gemini-cli-extensions/conductor
  ```

## Repository Structure

```text
gemini-leads-codex/
├── plugin.json                        # Antigravity plugin manifest (lead-codex · v2.1.1)
├── mcp_config.json                    # Bundled stdio MCP server configuration
├── server/
│   └── codex_mcp_server.py            # Zero-dependency Python 3 MCP bridge to codex app-server
├── tests/
│   └── test_mcp_server.py             # 27 unit tests + opt-in --live E2E suite
├── rules/
│   └── AGENTS.md                      # Always-on Tech Lead & delegation rules
├── skills/
│   └── lead-codex/
│       └── SKILL.md                   # v2.1 MCP orchestration runbook
├── assets/
│   ├── logo.svg                       # Gemini hub + 3 Codex workers vector icon
│   ├── architecture.svg               # English workflow architecture diagram
│   └── architecture-zh.svg            # Chinese workflow architecture diagram
├── README.md                          # English documentation
├── README.zh-CN.md                    # Simplified Chinese documentation
└── LICENSE                            # MIT License
```

## Testing

```sh
# Fast local unit tests (mocked app-server, zero API calls)
python tests/test_mcp_server.py

# Live end-to-end tests against local codex app-server (uses cheapest model + low effort)
python tests/test_mcp_server.py --live
```

## Windows Notes & Built-In Guardrails

- **Native `codex.exe` discovery**: Automatically resolves the native `codex.exe` binary (skipping `.cmd` / `.ps1` shims that break bidirectional stdio pipes on Windows).
- **Avoid `%TEMP%` and `~/.codex` as worker `cwd`**: Codex's Windows sandbox applies restricted DACLs to files created under `%TEMP%` or `~/.codex`, and Python's `tempfile.mkdtemp()` strips inherited user ACLs. `create_cwd=true` automatically places isolated worker folders under `~/.gemini/codex-workers/` using standard inherited ACLs.
- **Large Git roots in `writable_roots`**: Refuses huge multi-GB Git repositories in `writable_roots` to prevent `icacls` sandbox setup stalls.
- **Clean worktree removal**: Calls `thread/unsubscribe` (and recycles an idle `app-server` connection if needed) before `git worktree remove` + `prune` so Windows directory handles never block cleanup.

## References & Acknowledgments

- **[OpenAI Codex (`openai/codex`)](https://github.com/openai/codex)** — Persistent `codex app-server` v2 JSON-RPC engine (`thread/start`, `thread/resume`, `thread/list`, `thread/read`, `turn/start`, `turn/steer`, `turn/interrupt`).
- **[Google Antigravity Plugins Documentation](https://antigravity.google/docs/plugins)** — Official specification for `plugin.json`, `mcp_config.json`, `rules/`, and `skills/`.
- **[`lbc9168/antigravity-codex-worker`](https://github.com/lbc9168/antigravity-codex-worker)** — Inspired `.git/info/exclude` hygiene and per-task reasoning effort tuning.
- **[`openai/codex-plugin-cc`](https://github.com/openai/codex-plugin-cc)** & **[`vacuityv/codex-plugin-antigravity`](https://github.com/vacuityv/codex-plugin-antigravity)** — Reference patterns for cross-model delegation and independent review loops with Codex.
- **[`gemini-cli-extensions/conductor`](https://github.com/gemini-cli-extensions/conductor)** — Reference for Antigravity plugin repository layout and installation guide conventions (and recommended above as an optional spec-driven companion).

## License

Gemini Leads Codex is released under the [MIT License](./LICENSE).

<div align="center">
  <img src="./assets/logo.svg" width="96" alt="Gemini Leads Codex logo">
  <h1>Gemini Leads Codex</h1>
  <p><strong>Let Gemini (Antigravity) lead, plan, and verify — while parallel OpenAI Codex CLI workers do the coding.</strong></p>
  <p>
    <img src="https://img.shields.io/badge/Lead-Gemini%20(Antigravity)-5145a5" alt="Lead: Gemini (Antigravity)">
    <img src="https://img.shields.io/badge/Workers-OpenAI%20Codex%20CLI-087e80" alt="Workers: OpenAI Codex CLI">
    <img src="https://img.shields.io/badge/Version-1.2.0-2563eb" alt="Version 1.2.0">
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

- **Antigravity (Gemini) acts as Tech Lead.** It uses its large context window to understand your codebase, clarify requirements, split work into non-overlapping slices, write crisp task briefs, independently inspect every diff and metric, and synthesize the final answer.
- **OpenAI Codex CLI acts as your parallel worker fleet.** Sandboxed `codex exec` workers handle the hands-on implementation, scripting, test loops, and data crunching in parallel. All noisy build logs and trial-and-error stay isolated inside per-worker directories instead of bloating your main conversation.
- **Zero bloat.** Just native Antigravity plugin rules (`rules/AGENTS.md`) and one orchestration skill (`skills/gemini-leads-codex/SKILL.md`) driving native `codex exec`. No heavyweight role personas, no `tmux` dependency, no background daemon, and no MCP middleware.

## How It Works

```mermaid
flowchart TD
    goal["User Goal (natural language)"] --> lead["Antigravity Tech Lead (Gemini)<br/>Preflight, decompose & write briefs"]
    subgraph workers["Parallel OpenAI Codex CLI Workers"]
        code["Code Edits (Git Worktree)<br/>codex exec --worktree --json"]
        data["Analysis & Scripts (Isolated #60;worker_dir#62;)<br/>codex exec --json"]
    end
    lead --> code
    lead --> data
    code --> gate{"Strict Lead Verification<br/>Inspect actual diffs, tests & data"}
    data --> gate
    gate -->|Pass| deliver["Synthesize & Deliver"]
    gate -->|Reject| fix["Hot-Rework in Same Session<br/>codex exec resume #60;thread_id#62;"]
    fix --> gate
```

Every worker gets its own folder (`prompt.md`, `events.jsonl`, and `last_message.md` or schema-checked `summary.json`). Gemini never takes a worker's summary at face value:

- **For code edits**, Gemini inspects `git diff` and `git status` inside each worker's worktree, checks test results, and integrates only verified changes.
- **For data & benchmarks**, Gemini reconciles counts, totals, units, and formulas directly against the source files.

## Key Features (v1.2)

| Feature | What It Gives You |
| :--- | :--- |
| **Parallel code editing (`--worktree`)** | Each coding worker runs in its own managed Git worktree so parallel edits never collide. Analysis workers run in isolated `<worker_dir>` folders and treat source files as read-only. |
| **Zero-cold-start hot-rework (`resume`)** | Every run saves `--json` events and captures `thread_id`. If verification catches a bug or metric mismatch, Gemini pipes a targeted fix brief straight into `codex exec resume <thread_id> -` — reusing the worker's existing context and worktree. |
| **Strict JSON outputs on demand** | Pass `--output-schema` when a task needs machine-checkable metrics, checklists, or file summaries saved to `summary.json`. |
| **Clean Git status (`.git/info/exclude`)** | In-repo run directories (like `.codex-tasks/`) are excluded locally via `.git/info/exclude`, keeping `git status` spotless without touching the project's tracked `.gitignore`. |
| **Per-task reasoning depth** | Tune `-c model_reasoning_effort=low\|medium\|high` per slice — fast `low`/`medium` for routine scripts, `high` for subtle refactors or tricky bugs — with zero persona bloat. |
| **Battle-tested Windows guardrails** | Avoids the Windows `icacls` sandbox hang on large `--add-dir` trees and prevents sandbox-only DACL `Access is denied` errors caused by `%TEMP%` `os.replace()` moves. |
| **One-click live toggle** | Turn delegation on or off anytime in Antigravity Customizations with zero restart. |

## Prerequisites

- **Google Antigravity** (App, IDE, or `agy` CLI)
- **Git** (for parallel `--worktree` code edits and `git clone` installation)
- **OpenAI Codex CLI** installed on your `PATH` and signed in:

```sh
npm install -g @openai/codex
codex login
```

> Make sure you are on a recent Codex CLI release that supports `--worktree`, `--json`, `--output-schema`, and `codex exec resume` (verify with `codex exec --help` and `codex exec resume --help`).

## Installation

### Option A · Antigravity CLI (Recommended)

```sh
agy plugins install https://github.com/maohaotian/Gemini-leads-codex
```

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

## One-Click Live Toggle

Once installed, Antigravity discovers and loads **Gemini Leads Codex** automatically — **no restart required**.

Open **Antigravity Customizations → Gemini Leads Codex** (or click [Gemini Leads Codex](customization://gemini-leads-codex) inside Antigravity) to flip the switch anytime:

- **ON** — Gemini operates strictly as Tech Lead, automatically delegating coding, scripting, and heavy analysis to parallel Codex CLI workers and verifying every artifact.
- **OFF** — Immediately restores normal Gemini solo execution on the very next turn.
- **Single-turn escape hatch** — Even while ON, just add *"do this yourself directly without Codex"* to keep one quick task with Gemini without toggling the plugin off.

## Example Prompts

When the plugin is enabled, **you never need to micromanage workers, worktrees, or Codex commands**. Just describe your task naturally — Gemini handles decomposition, parallel dispatch, verification, and rework behind the scenes.

### 1. Multi-module feature implementation

> Add a `--dry-run` flag to the importer across `cli/` and `storage/`, update the tests, and verify on a fixture that it prints planned writes without touching the destination directory.

*What happens automatically:* Gemini maps the interface between `cli/` and `storage/`, launches two parallel `codex exec --worktree` workers, inspects both diffs and test results, hot-reworks any issue via `codex exec resume`, and presents the verified changes.

### 2. Benchmark / data analysis

> Compare `baseline.csv` and `candidate.csv`. Each row is one request; count `status=ok` as success and keep timeouts in the denominator. Verify both success rates and tell me the delta in percentage points.

*What happens automatically:* Gemini assigns each CSV to an isolated worker directory, runs parallel `codex exec` analysis scripts, independently reconciles counts and denominators against the raw files, and returns a decision-ready table.

### 3. Single-turn Gemini-only override

> Please do this yourself directly without Codex. Read `cli/help.py` and tell me whether the help text already mentions `--dry-run`.

*(Short Q&A and 1–2 file lookups are also handled directly by Gemini, and jobs hosted on a remote GPU server are executed directly over SSH without local staging.)*

## Works Well With (Optional)

- **[Conductor](https://github.com/gemini-cli-extensions/conductor)** *(independent third-party plugin by `gemini-cli-extensions` — **not bundled** with Gemini Leads Codex)*

  **What it is:** Conductor is a standalone open-source plugin for **Spec-Driven Development**. Before writing code, it guides you to create persistent project context and per-feature `spec.md` / `plan.md` files inside your repository so long-running, multi-session projects stay on track.

  **Why they pair well:** Conductor and Gemini Leads Codex solve two completely separate, non-overlapping halves of the workflow:
  - **Conductor** owns *what to build and how to track progress across sessions* (`spec.md` & `plan.md`).
  - **Gemini Leads Codex** owns *executing each implementation step via parallel Codex CLI workers and verifying the output*.

  If you work on multi-day projects and want both, install Conductor separately:
  ```sh
  agy plugins install https://github.com/gemini-cli-extensions/conductor
  ```

## Repository Structure

```text
gemini-leads-codex/
├── plugin.json                        # Antigravity plugin manifest
├── rules/
│   └── AGENTS.md                      # Always-on Tech Lead & delegation rules
├── skills/
│   └── gemini-leads-codex/
│       └── SKILL.md                   # Cross-platform orchestration runbook (Bash + PowerShell)
├── assets/
│   └── logo.svg                       # Gemini hub + 3 Codex workers vector icon
├── README.md                          # English documentation
├── README.zh-CN.md                    # Simplified Chinese documentation
└── LICENSE                            # MIT License
```

## Windows Troubleshooting

- **A worker hangs before running its first command.** Under `-s workspace-write`, passing a huge multi-GB repository or game engine tree to `--add-dir` can cause Windows sandbox ACL setup (`icacls`) to stall for minutes. For analysis tasks, set `-C "<worker_dir>"` (with `--skip-git-repo-check` if outside Git) and read source files from their existing paths — reserve `--add-dir` for small directories that actually require write access.
- **Opening a worker's output file fails with `Access is denied`.** Files moved from the sandbox `%TEMP%` directory via `os.replace()` can inherit sandbox-only DACLs on Windows. Always write deliverables directly inside `<worker_dir>` (or create temp files inside `<worker_dir>` before replacing).

## References & Acknowledgments

This plugin builds on official tooling and draws practical inspiration from the open-source AI coding community:

- **[OpenAI Codex CLI (`openai/codex`)](https://github.com/openai/codex)** — The underlying headless execution engine (`codex exec`, `--worktree`, `--json`, `--output-schema`, `codex exec resume`, and `-c model_reasoning_effort`).
- **[Google Antigravity Plugins Documentation](https://antigravity.google/docs/plugins)** — Official specification for `plugin.json`, always-on `rules/`, and on-demand `skills/`.
- **[`lbc9168/antigravity-codex-worker`](https://github.com/lbc9168/antigravity-codex-worker)** — Inspired two lightweight v1.2 touches: keeping temporary task directories out of `git status` via `.git/info/exclude`, and tuning `-c model_reasoning_effort` per task.
- **[`openai/codex-plugin-cc`](https://github.com/openai/codex-plugin-cc)** & **[`vacuityv/codex-plugin-antigravity`](https://github.com/vacuityv/codex-plugin-antigravity)** — Reference patterns for cross-model delegation and independent verification loops powered by Codex CLI.
- **[`gemini-cli-extensions/conductor`](https://github.com/gemini-cli-extensions/conductor)** — Referenced for Antigravity plugin repository layout and multi-method installation guide conventions (and recommended above as an optional spec-driven companion).

## License

Gemini Leads Codex is released under the [MIT License](./LICENSE).

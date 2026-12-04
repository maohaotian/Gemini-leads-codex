---
name: gemini-leads-codex
description: >-
  Coordinate parallel Codex CLI workers when coding, scripting, or analysis
  can be split into independent tasks. Brief each worker, verify its artifacts,
  resume it for corrections, and synthesize the accepted results.
---

# Gemini Leads Codex orchestration

## Choose the workstreams

Inspect the paths, schemas, or Git revision needed to define each assignment. Split the goal wherever workers can produce independently verifiable outputs with disjoint write scopes. Launch as many independent workers as the task, available CPU and memory, and API concurrency allow. Schedule dependent work after its inputs pass verification.

Give every worker a fresh `<worker_dir>/` for its brief, event log, and final message. A directory such as `.codex-tasks/worker_01_parser/` inside the checkout or a scratch directory outside it works for either mode.

| Assignment | Working directory and write scope |
| --- | --- |
| Mode A · Concurrent Git edits | Use `codex exec --worktree` with the source checkout as `-C`. Each worker edits its assigned files in its own managed worktree. Record the starting revision for the Lead's diff. |
| Mode B · Analysis, scripting, or non-Git work | Set `-C` to the dedicated worker directory. Write scripts and results there. Treat source datasets and tracked repository files as read-only inputs. |
| Remote GPU server | Run training, evaluation, or heavy inference directly on the remote host via SSH. Skip local staging, compilation, and trial runs. |

If the run directory is inside a Git checkout, run `git rev-parse --git-path info/exclude` from the repository root to locate `.git/info/exclude`, including in a linked worktree. Before launching workers, add `/.codex-tasks/` on its own line there if absent, or use the corresponding root-relative pattern for a different run directory. Check an actual brief with `git check-ignore -v -- .codex-tasks/worker_01_parser/prompt.md`. This keeps run files out of `git status` without editing the project's tracked `.gitignore`.

## Write each brief

Save a self-contained `prompt.md` in each worker directory. A worker should be able to start with that file alone.

| Section | What the worker needs |
| --- | --- |
| **Goal** | The precise question, feature, fix, or artifact and its acceptance criteria. |
| **Inputs** | Exact absolute paths and the revision, column names, types, or schema facts confirmed in preflight. Identify tracked inputs by worktree-relative path for Mode A. |
| **Outputs** | Name each file and its format. Specify worktree-relative edit targets for Mode A and exact destination paths for Mode B, such as `summary.json`, `counts.csv`, or `report.md` in the worker directory. |
| **Guardrails** | Limit writes to the assigned scope. Never invent or extrapolate unmeasured numbers. For metrics, define the units and denominator and report sample sizes and missing or filtered counts. For code, record the exact test commands and their outcomes. |
| **Self-Verification** | Reopen the deliverables. For code, run the applicable tests and lint checks. For data, reconcile row counts and totals against the source and account for NaNs and exclusions. |

## Launch the workers

Dispatch one `run_command` per ready worker in a single parallel turn. Start each command **in that worker's directory**, with its UTF-8 `prompt.md` already in place. Use `WaitMsBeforeAsync: 500` and `NotificationTimeoutSeconds: 300` where supported, extending the notification timeout for long runs. Keep each CLI process attached to its own command so the completion notification carries its exit status. Wait for those notifications.

Keep sessions persistent by default. Omit `--ephemeral` so a correction can reuse the same session. Feed the brief on stdin using `-`, redirect `--json` stdout to `events.jsonl`, and save the final response with `-o`. Keep stderr separate from the JSONL stream. The absolute `-o` path keeps the response with its brief even when the worker changes checkout.

The Windows blocks use PowerShell to pipe UTF-8 input and `cmd.exe` to redirect native stdout byte for byte. This produces UTF-8 JSONL on both Windows PowerShell 5.1 and PowerShell 7. Run each block in its own command process so it can return the worker's exit code.

### Mode A · Parallel Git code edits

Replace `<repo_root>` with the absolute path to the source checkout. Run the block once per worker, from its assigned worker directory.

**macOS / Linux (Bash)**

```bash
repo_root='<repo_root>'
codex exec -C "$repo_root" --worktree -s workspace-write --json \
  -o "$PWD/last_message.md" - < prompt.md > events.jsonl
```

**Windows (PowerShell)**

```powershell
$env:CODEX_WORKER_REPO = (Resolve-Path -LiteralPath '<repo_root>' -ErrorAction Stop).Path
$OutputEncoding = [Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath prompt.md -Raw -Encoding UTF8 -ErrorAction Stop |
    cmd.exe /d /v:off /c 'codex exec -C "%CODEX_WORKER_REPO%" --worktree -s workspace-write --json -o "%CD%\last_message.md" - > events.jsonl'
exit $LASTEXITCODE
```

### Mode B · Isolated analysis or scripting

**macOS / Linux (Bash)**

```bash
codex exec -C "$PWD" -s workspace-write --skip-git-repo-check --json \
  -o "$PWD/last_message.md" - < prompt.md > events.jsonl
```

**Windows (PowerShell)**

```powershell
$OutputEncoding = [Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath prompt.md -Raw -Encoding UTF8 -ErrorAction Stop |
    cmd.exe /d /v:off /c 'codex exec -C "%CD%" -s workspace-write --skip-git-repo-check --json -o "%CD%\last_message.md" - > events.jsonl'
exit $LASTEXITCODE
```

### Options by assignment

- For a structured final response, put a JSON Schema in `<worker_dir>/output_schema.json`. Pass `--output-schema "<worker_dir>/output_schema.json"` and change the `-o` target to `"<worker_dir>/summary.json"`. Use the worker's absolute paths and validate the result against that schema.
- A single writer can edit the source checkout directly by omitting `--worktree`. Use `-s read-only` for reviews and audits that need no worker-written files. The launcher still captures the JSONL log and the `-o` response.
- Add `--skip-git-repo-check` when `-C` is outside a Git repository. Use `--add-dir "<extra_dir>"` only for a small additional directory that requires write access. Data the sandbox can already read outside `-C` needs no writable grant.
- Set reasoning effort per task with `-c model_reasoning_effort=low`, `-c model_reasoning_effort=medium`, or `-c model_reasoning_effort=high`. Low or medium suits routine scripts and boilerplate. High suits subtle debugging and refactoring. Pass `-m <model>` only when the user explicitly requests a model.

### Windows sandbox guardrails

- Never pass a giant directory tree to `--add-dir` under `-s workspace-write`. With multi-GB monorepos or game engine trees, Windows sandbox ACL setup can hang for minutes while `icacls` walks the tree. Use the worker directory as `-C` for analysis and read the necessary source files in place.
- Write deliverables directly into their assigned destination. If a worker needs an atomic replacement, create the temporary file in the destination directory. Never move a file from system `%TEMP%` into the output directory with `os.replace()`. The moved file can retain a sandbox-only DACL and give readers outside the sandbox `Access is denied`.

## Strict Lead verification

1. Check the command's exit code. Inspect `events.jsonl` for the worker's `thread_id`, errors, and a closing `turn.completed`. Read `last_message.md` or validate `summary.json` against the requested schema. Open every promised artifact and compare it with the brief.
2. For code, inspect the worker's actual worktree. Use `git status --short --untracked-files=all`, compare `git diff <starting-revision>` with the assigned scope, and open new files. Check the recorded commands and results, then run the acceptance checks on the proposed changes before integrating them. After combining worktrees, rerun checks that span the edits.
3. For data, independently reconcile sample, window, and group counts with the source. Check totals, formulas, denominators, units, missing values, and silent row drops. Check the direction of each metric, such as lower LPIPS and higher PSNR.

### Hot-rework · Resume the worker that failed a check

Write `fix_prompt.md` in the same worker directory. Identify the exact file and line, failing test, or metric discrepancy, give the expected result, and specify the check to repeat. Extract the `thread_id` from that worker's original `thread.started` event. Run the fix from the same worker directory. The examples use the suffix `_fix` for the first retry. Give both output files a fresh suffix on each subsequent attempt.

**macOS / Linux (Bash, with Python 3 for JSON parsing)**

```bash
thread_id=$(python3 -c '
import json, sys
for line in sys.stdin:
    event = json.loads(line)
    if event.get("type") == "thread.started" and event.get("thread_id"):
        print(event["thread_id"])
        break
else:
    sys.exit("No thread_id in events.jsonl")
' < events.jsonl) || exit 1

codex exec resume --all --skip-git-repo-check --json \
  -o "$PWD/last_message_fix.md" "$thread_id" - < fix_prompt.md > events_fix.jsonl
```

**Windows (PowerShell)**

```powershell
$started = Get-Content -LiteralPath events.jsonl -Encoding UTF8 -ErrorAction Stop |
    ForEach-Object { $_ | ConvertFrom-Json -ErrorAction Stop } |
    Where-Object { $_.type -eq 'thread.started' } |
    Select-Object -First 1
if (-not $started.thread_id) { throw 'No thread_id in events.jsonl' }
$env:CODEX_WORKER_THREAD = [guid]::Parse($started.thread_id).ToString()
$OutputEncoding = [Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath fix_prompt.md -Raw -Encoding UTF8 -ErrorAction Stop |
    cmd.exe /d /v:off /c 'codex exec resume --all --skip-git-repo-check --json -o "%CD%\last_message_fix.md" "%CODEX_WORKER_THREAD%" - > events_fix.jsonl'
exit $LASTEXITCODE
```

**Do not pass `-C`, `-s`, or `--add-dir` to `codex exec resume`.** It inherits those settings and the worktree context from the persisted session. The examples include `--skip-git-repo-check` for a non-Git run or a launcher outside the checkout. It is optional when both are inside Git. Reapply `--output-schema` and use a fresh JSON output path if the fix requires structured output. Verify the corrected artifacts against the original acceptance criteria.

## Cross-stream synthesis

Lead with the findings that passed verification. Combine comparable results using their definitions, units, and sample sizes. Explain any disagreement, unresolved check, or correction that affects the decision. Link directly to the verified changes, reports, and JSON or CSV files using clickable artifact links (`file:///` links where supported). Close with the decision or action the evidence supports.

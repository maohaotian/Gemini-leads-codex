"""Expose local Codex app-server workers over MCP stdio."""

import concurrent.futures
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field


NAME = "lead-codex"
VERSION = "2.1.2"
GIT_TIMEOUT = 30
LIST_PREVIEW_LIMIT = 200


class WorkerError(Exception):
    """Error suitable for reporting as an MCP tool result."""


class ConnectionLost(WorkerError):
    pass


def find_codex_binary():
    override = os.environ.get("CODEX_BIN")
    if override:
        binary = Path(override).expanduser()
        if not binary.is_file():
            located = shutil.which(override)
            if not located:
                raise WorkerError("CODEX_BIN does not point to a usable executable.")
            binary = Path(located)
        if binary.suffix.lower() in {".cmd", ".bat", ".ps1"}:
            raise WorkerError("Set CODEX_BIN to the native Codex executable.")
        return str(binary.resolve())

    if os.name == "nt":
        home = Path(os.environ.get("USERPROFILE") or Path.home())
        daemon_binary = home / ".codex/packages/app-server-daemon/current/bin/codex.exe"
        if daemon_binary.is_file():
            return str(daemon_binary)
        shim = shutil.which("codex.cmd")
        npm_directories = []
        if shim:
            npm_directories.append(Path(shim).parent / "node_modules/@openai")
        if os.environ.get("APPDATA"):
            npm_directories.append(Path(os.environ["APPDATA"]) / "npm/node_modules/@openai")
        architecture = (os.environ.get("PROCESSOR_ARCHITEW6432")
                        or os.environ.get("PROCESSOR_ARCHITECTURE", "")).lower()
        preferred = "arm64" if architecture == "arm64" else "x64"
        for directory in npm_directories:
            package = directory / "codex"
            architectures = (preferred, "x64") if preferred == "arm64" else ("x64",)
            for arch in architectures:
                name = "codex-win32-" + arch
                for vendor in (package / "vendor", package / "node_modules/@openai" / name / "vendor",
                               directory / name / "vendor"):
                    for target in ("pc-windows-msvc", "pc-windows-gnu"):
                        target_dir = vendor / (arch + "-" + target)
                        for executable in ("codex/codex.exe", "bin/codex.exe", "codex.exe"):
                            binary = target_dir / executable
                            if binary.is_file():
                                return str(binary)
        binary = shutil.which("codex.exe")
    else:
        daemon_binary = Path.home() / ".codex/packages/app-server-daemon/current/bin/codex"
        if daemon_binary.is_file() and os.access(daemon_binary, os.X_OK):
            return str(daemon_binary)
        binary = shutil.which("codex")
    if not binary:
        raise WorkerError("Codex executable not found. Set CODEX_BIN to its native executable.")
    return binary


def rpc_result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def json_line(value):
    # ASCII escaping also works when the MCP host inherits a legacy Windows code page.
    return json.dumps(value, allow_nan=False, separators=(",", ":")) + "\n"


def present(**values):
    return {key: value for key, value in values.items() if value is not None}


@dataclass
class PendingRequest:
    done: threading.Event = field(default_factory=threading.Event)
    response: dict = None


@dataclass
class AppServerConnection:
    process: subprocess.Popen
    pending: dict = field(default_factory=dict)
    closed: bool = False
    next_id: int = 1


class AppServerClient:
    def __init__(self, request_timeout=90, command=None, on_notification=None, on_disconnect=None):
        self.request_timeout = request_timeout
        self.command = command
        self.on_notification = on_notification
        self.on_disconnect = on_disconnect
        self._connection = None
        self._stopped = False
        self._lifecycle = threading.Lock()
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()

    def _start(self, suffix, timeout):
        command = list(self.command) if self.command is not None else [find_codex_binary()]
        process = subprocess.Popen(
            command + ["app-server", suffix], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            encoding="utf-8", errors="replace", bufsize=1,
        )
        connection = AppServerConnection(process)
        with self._lock:
            self._connection = connection
            stopped = self._stopped
        if stopped:
            self._stop(connection)
            raise ConnectionLost("The MCP server is shutting down.")
        threading.Thread(target=self._read, args=(connection,), daemon=True).start()
        try:
            self._request(connection, "initialize", {
                "clientInfo": {"name": NAME, "version": VERSION},
            }, timeout)
            self._write(connection, {"jsonrpc": "2.0", "method": "initialized"})
        except BaseException:
            self._stop(connection)
            raise
        return connection

    def _connect(self):
        with self._lifecycle:
            with self._lock:
                if self._stopped:
                    raise ConnectionLost("The MCP server is shutting down.")
                connection = self._connection
            if connection is not None:
                if not connection.closed and connection.process.poll() is None:
                    return connection
                self._stop(connection)
            if os.environ.get("CODEX_USE_DAEMON") == "1":
                try:
                    return self._start("proxy", 1.5)
                except (OSError, WorkerError):
                    pass
            return self._start("--stdio", self.request_timeout)

    def _write(self, connection, message):
        try:
            with self._write_lock:
                connection.process.stdin.write(json_line(message))
                connection.process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise ConnectionLost("Codex app-server disconnected.") from exc

    def _read(self, connection):
        try:
            with connection.process.stdout as stdout:
                for line in stdout:
                    try:
                        message = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(message, dict):
                        continue
                    if "method" in message:
                        if "id" in message:
                            self._write(connection, rpc_error(
                                message["id"], -32601, "This client declines server requests.",
                            ))
                        elif self.on_notification is not None:
                            self.on_notification(message["method"], message.get("params", {}))
                    elif "id" in message:
                        with self._lock:
                            request = connection.pending.get(message["id"])
                            if request is not None and not request.done.is_set():
                                request.response = message
                                request.done.set()
        except (OSError, ConnectionLost):
            pass
        finally:
            self._disconnect(connection)

    def _disconnect(self, connection):
        with self._lock:
            if connection.closed:
                return
            connection.closed = True
            if self.on_disconnect is not None:
                self.on_disconnect()
            for request in connection.pending.values():
                request.done.set()

    def _request(self, connection, method, params, timeout):
        request = PendingRequest()
        with self._lock:
            if connection.closed:
                raise ConnectionLost("Codex app-server disconnected before " + method + ".")
            request_id = connection.next_id
            connection.next_id += 1
            connection.pending[request_id] = request
        try:
            self._write(connection, {
                "jsonrpc": "2.0", "id": request_id, "method": method, "params": params,
            })
            if not request.done.wait(timeout):
                raise WorkerError("Codex app-server timed out during " + method + ".")
            response = request.response
            if response is None:
                raise ConnectionLost("Codex app-server disconnected during " + method + ".")
            if "error" in response:
                raise WorkerError(method + ": " + response["error"]["message"])
            return response["result"]
        finally:
            with self._lock:
                connection.pending.pop(request_id, None)

    def request(self, method, params, timeout=None):
        timeout = self.request_timeout if timeout is None else timeout
        connection = self._connect()
        try:
            return self._request(connection, method, params, timeout)
        except ConnectionLost:
            self._disconnect(connection)
            # Read-only calls can be replayed. Mutations may already have executed.
            if method in {"thread/list", "thread/read", "thread/turns/list", "thread/items/list"}:
                return self._request(self._connect(), method, params, timeout)
            raise

    def _stop(self, connection):
        self._disconnect(connection)
        process = connection.process
        try:
            with self._write_lock:
                process.stdin.close()
        except OSError:
            pass
        for action in (None, process.terminate, process.kill):
            try:
                if action is not None and process.poll() is None:
                    action()
                process.wait(timeout=0.5)
                break
            except (OSError, subprocess.TimeoutExpired):
                continue

    def close(self):
        with self._lock:
            self._stopped = True
            connection = self._connection
        if connection is not None:
            self._stop(connection)


class AliasStore:
    def __init__(self, path=None):
        self.path = path or Path.home() / ".codex/gemini_leads_codex_aliases.json"
        self._lock = threading.Lock()

    def read(self):
        try:
            with self.path.open(encoding="utf-8") as source:
                entries = json.load(source)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise WorkerError("Cannot read worker aliases: " + str(exc)) from exc
        if not isinstance(entries, dict) or any(
            not isinstance(entry, dict) or not isinstance(entry.get("thread_id"), str)
            for entry in entries.values()
        ):
            raise WorkerError("Invalid worker alias file.")
        return entries

    @contextlib.contextmanager
    def _file_lock(self):
        lock_path = self.path.with_suffix(".lock")
        with lock_path.open("a+b") as handle:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def update(self, change):
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._file_lock():
                entries = self.read()
                change(entries)
                # The staging file must be on the same volume, even on Windows.
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=str(self.path.parent),
                    prefix=".gemini-aliases-", delete=False,
                ) as destination:
                    staging_file = Path(destination.name)
                    try:
                        json.dump(entries, destination, indent=2)
                        destination.write("\n")
                        destination.close()
                        self._replace(staging_file)
                    finally:
                        staging_file.unlink(missing_ok=True)

    def _replace(self, staging_file):
        # An alias reader on Windows may briefly hold a handle without delete sharing.
        deadline = time.monotonic() + 0.25
        while True:
            try:
                os.replace(str(staging_file), str(self.path))
                return
            except PermissionError:
                if os.name != "nt" or time.monotonic() >= deadline:
                    raise
                time.sleep(0.025)


def git(cwd, *args):
    result = subprocess.run(
        ["git", "-C", str(cwd), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode:
        raise WorkerError("git " + args[0] + ": " + (result.stderr.strip() or result.stdout.strip()))
    return result.stdout.rstrip("\r\n")


class Worktrees:
    def __init__(self):
        self._lock = threading.Lock()
        self._repo_locks = {}

    def _repo_lock(self, repo):
        key = str(repo)
        with self._lock:
            lock = self._repo_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._repo_locks[key] = lock
            return lock

    def create(self, cwd, alias):
        repo = Path(git(cwd, "rev-parse", "--show-toplevel")).resolve()
        parent = repo / ".codex-tasks" / "worktrees"
        if parent.resolve() != parent:
            raise WorkerError("The managed worktree directory must be inside the repository.")
        exclude = repo / git(repo, "rev-parse", "--git-path", "info/exclude")
        prefix = re.sub(r"[^a-z0-9_-]+", "-", (alias or "worker").lower()).strip("-_")
        slug = (prefix[:36] or "worker") + "-" + uuid.uuid4().hex[:12]
        branch = "codex/" + slug
        path = parent / slug
        with self._repo_lock(repo):
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a+b") as handle:
                handle.seek(0)
                content = handle.read()
                if b"/.codex-tasks/" not in content.splitlines():
                    if content and not content.endswith(b"\n"):
                        handle.write(b"\n")
                    handle.write(b"/.codex-tasks/\n")
            parent.mkdir(parents=True, exist_ok=True)
            git(repo, "worktree", "add", "-b", branch, str(path), "HEAD")
        return str(path), branch

    def describe(self, path):
        path = Path(path).resolve()
        repo = path.parent.parent.parent
        if path.parent != repo / ".codex-tasks" / "worktrees":
            raise WorkerError("The path is outside the managed worktree directory.")
        if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
            raise WorkerError("Cannot locate the repository that owns the worktree.")
        for entry in git(repo, "worktree", "list", "--porcelain", "-z").split("\0\0"):
            fields = entry.split("\0")
            if fields[0].startswith("worktree ") and Path(fields[0][9:]).resolve() == path:
                return repo, path
        raise WorkerError("The path is not a registered Git worktree.")

    def remove(self, repo, path, force=False, release_handles=None):
        def on_rm_error(func, target, _exc_info):
            try:
                os.chmod(target, stat.S_IWRITE)
                func(target)
            except OSError:
                pass

        try:
            git(repo, "worktree", "remove", *(["--force"] if force else []), str(path))
        except WorkerError as exc:
            if os.name != "nt" or "Permission denied" not in str(exc):
                raise
            # On Windows, git worktree remove can remove the .git link before
            # an app-server or child tool handle releases the directory shell.
            for attempt in range(4):
                if not path.exists():
                    break
                shutil.rmtree(path, onerror=on_rm_error)
                if not path.exists():
                    break
                if attempt == 1 and release_handles is not None:
                    release_handles()
                time.sleep(0.25)
            git(repo, "worktree", "prune")
            if path.exists():
                raise

    def delete_branch(self, repo, path, branch):
        branch = branch or "codex/" + path.name
        if branch != "codex/" + path.name:
            raise WorkerError("The branch does not belong to the managed worktree.")
        git(repo, "branch", "-D", branch)


def directory(value, create=False):
    if not value or not value.strip():
        if not create:
            raise WorkerError("Provide a non-empty cwd or enable create_cwd.")
        # Keep auto-created worker directories outside both %TEMP% and ~/.codex
        # and avoid tempfile.mkdtemp() on Windows (which strips inherited user ACLs).
        parent = Path.home() / ".gemini/codex-workers"
        parent.mkdir(parents=True, exist_ok=True)
        created = parent / ("worker-" + uuid.uuid4().hex[:12])
        created.mkdir(exist_ok=False)
        return str(created)
    path = Path(value).expanduser().resolve()
    if create:
        path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        raise WorkerError("Directory does not exist: " + str(path))
    return str(path)


def large_directory(root, max_entries=10000, max_bytes=1024 ** 3):
    pending = [root]
    entries = size = 0
    while pending:
        with os.scandir(pending.pop()) as children:
            for child in children:
                info = child.stat(follow_symlinks=False)
                entries += 1
                size += info.st_size
                if entries > max_entries or size > max_bytes:
                    return True
                if child.is_dir(follow_symlinks=False) and not (
                    getattr(info, "st_file_attributes", 0) & 0x400  # Windows reparse point
                ):
                    pending.append(child.path)
    return False


def sandbox_policy(sandbox, roots):
    if roots is None:
        return None
    if sandbox == "read-only":
        raise WorkerError("writable_roots requires the workspace-write sandbox.")
    paths = [directory(root) for root in roots]
    if os.name == "nt":
        for path in paths:
            if (Path(path) / ".git").is_dir() and large_directory(path):
                raise WorkerError("Choose narrower writable_roots for this large Git directory: " + path)
    return {"type": "workspaceWrite", "writableRoots": paths, "networkAccess": False}


def text_input(prompt):
    return [{"type": "text", "text": prompt}]


def assistant_message(items):
    candidates = [item for item in items if item["type"] == "agentMessage"
                  and item.get("phase") != "commentary"]
    final = [item for item in candidates if item.get("phase") == "final_answer"]
    return (final or candidates)[-1] if candidates else None


@dataclass
class TurnRun:
    done_event: threading.Event = field(default_factory=threading.Event)
    result: dict = None
    turn_requested: bool = False


@dataclass
class Worker:
    thread_id: str
    cwd: str = None
    worktree_path: str = None
    branch: str = None
    alias: str = None
    updated_at: float = field(default_factory=time.time)
    status: str = "idle"
    active_turn_id: str = None
    last_turn_id: str = None
    last_message: str = None
    last_error: str = None
    deltas: list = field(default_factory=list)
    assistant_items: dict = field(default_factory=dict)
    run: TurnRun = field(default_factory=TurnRun)

    def snapshot(self):
        return {
            "thread_id": self.thread_id, "cwd": self.cwd, "worktree_path": self.worktree_path,
            "branch": self.branch, "alias": self.alias, "updated_at": self.updated_at,
            "status": self.status, "active_turn_id": self.active_turn_id,
            "last_turn_id": self.last_turn_id, "streamed_text": "".join(self.deltas),
            "last_message": self.last_message, "last_error": self.last_error,
        }

    def begin(self):
        self.status = "running"
        self.updated_at = time.time()
        self.last_message = self.last_error = None
        self.deltas.clear()
        self.assistant_items.clear()
        self.run = TurnRun()
        return self.run

    def finish(self, status):
        self.status = status
        self.last_turn_id = self.active_turn_id or self.last_turn_id
        self.active_turn_id = None
        self.updated_at = time.time()
        self.run.result = self.snapshot()
        self.run.done_event.set()


class WorkerService:
    def __init__(self, client=None, aliases=None):
        self.client = client if client is not None else AppServerClient()
        self.client.on_notification = self.notification
        self.client.on_disconnect = self.disconnected
        self.aliases = aliases if aliases is not None else AliasStore()
        self.worktrees = Worktrees()
        self.workers = {}
        self._state = threading.Lock()
        self._mutations = threading.Lock()
        self._reserved_aliases = set()
        self._starting_worktrees = set()

    def _worker(self, thread_id, alias=None):
        entries = self.aliases.read()
        if alias is not None:
            entry = entries.get(alias)
            if entry is None:
                raise WorkerError("Unknown worker alias: " + alias)
            if thread_id is not None and thread_id != entry["thread_id"]:
                raise WorkerError("thread_id and alias identify different workers.")
            thread_id = entry["thread_id"]
        elif thread_id is not None:
            alias = next((name for name, entry in entries.items()
                          if entry["thread_id"] == thread_id), None)
        else:
            raise WorkerError("Provide thread_id or alias.")
        with self._state:
            if thread_id not in self.workers:
                entry = entries.get(alias, {})
                self.workers[thread_id] = Worker(thread_id, alias=alias, **present(
                    cwd=entry.get("cwd"), worktree_path=entry.get("worktree_path"),
                    branch=entry.get("branch"), updated_at=entry.get("updated_at"),
                ))
            return self.workers[thread_id]

    def _save(self, worker, new=False):
        if worker.alias is None:
            return
        data = {key: getattr(worker, key) for key in
                ("thread_id", "cwd", "worktree_path", "branch", "updated_at")}

        def change(entries):
            existing = entries.get(worker.alias)
            if existing and (new or existing["thread_id"] != worker.thread_id):
                raise WorkerError("Worker alias already exists: " + worker.alias)
            entries[worker.alias] = data

        self.aliases.update(change)

    def notification(self, method, params):
        if method not in {"turn/started", "turn/completed", "item/completed",
                          "item/agentMessage/delta", "error"}:
            return
        thread_id = params["threadId"]
        turn = params.get("turn")
        turn_id = turn["id"] if turn is not None else params["turnId"]
        with self._state:
            worker = self.workers.get(thread_id)
            if worker is None or worker.status != "running" or not worker.run.turn_requested:
                return
            if turn_id == worker.last_turn_id or worker.active_turn_id not in (None, turn_id):
                return
            worker.active_turn_id = turn_id
            worker.updated_at = time.time()
            if method == "item/agentMessage/delta":
                worker.deltas.append(params["delta"])
            elif method == "item/completed":
                self._record_items(worker, [params["item"]])
            elif method == "error" and not params["willRetry"]:
                worker.last_error = params["error"]["message"]
            elif method == "turn/completed":
                self._record_items(worker, turn["items"])
                error = turn.get("error")
                if error is not None:
                    worker.last_error = error["message"]
                worker.finish(turn["status"])

    @staticmethod
    def _record_items(worker, items):
        for item in items:
            if item["type"] == "agentMessage":
                worker.assistant_items[item["id"]] = item
        message = assistant_message(worker.assistant_items.values())
        if message is not None:
            worker.last_message = message["text"]

    def disconnected(self):
        with self._state:
            for worker in self.workers.values():
                if worker.status == "running" and worker.run.turn_requested:
                    worker.last_error = "Codex app-server disconnected during the turn."
                    worker.finish("failed")

    @staticmethod
    def _summarize_thread(thread, alias, running):
        raw_preview = thread.get("preview")
        if isinstance(raw_preview, str):
            compact = " ".join(raw_preview.split())
            if len(compact) > LIST_PREVIEW_LIMIT:
                preview = compact[:LIST_PREVIEW_LIMIT - 3].rstrip() + "..."
            else:
                preview = compact
        else:
            preview = None
        status = thread.get("status")
        if isinstance(status, dict):
            status = status.get("type")
        return {
            "id": thread["id"],
            "alias": alias,
            "running": running,
            "cwd": thread.get("cwd"),
            "name": thread.get("name"),
            "preview": preview,
            "status": status,
            "model": thread.get("model"),
            "forked_from": thread.get("forkedFromId"),
            "updated_at": thread.get("updatedAt"),
            "created_at": thread.get("createdAt"),
        }

    def list_threads(self, cwd=None, search_term=None, limit=20, cursor=None):
        if cwd is not None:
            cwd = directory(cwd)
        result = self.client.request("thread/list", present(
            limit=limit, cwd=cwd, searchTerm=search_term, cursor=cursor,
        ))
        alias_entries = self.aliases.read()
        aliases = {entry["thread_id"]: name for name, entry in alias_entries.items()}
        with self._state:
            threads = []
            for thread in result["data"]:
                worker = self.workers.get(thread["id"])
                running = worker.status == "running" if worker else thread.get("status", {}).get("type") == "active"
                threads.append(self._summarize_thread(thread, aliases.get(thread["id"]), running))
            saved_aliases = []
            for name, entry in alias_entries.items():
                entry_cwd = entry.get("cwd")
                if cwd is not None:
                    if not entry_cwd or Path(entry_cwd).expanduser().resolve() != Path(cwd):
                        continue
                worker = self.workers.get(entry["thread_id"])
                saved_aliases.append({
                    "alias": name,
                    "thread_id": entry["thread_id"],
                    "cwd": entry_cwd,
                    "running": worker.status == "running" if worker else False,
                    "updated_at": entry.get("updated_at"),
                })
        threads.sort(key=lambda item: item["alias"] is None)
        saved_aliases.sort(key=lambda item: item.get("updated_at") or 0, reverse=True)
        return {
            "threads": threads,
            "saved_aliases": saved_aliases,
            "next_cursor": result.get("nextCursor"),
        }

    def _fail_pending_run(self, worker, run, error):
        # An early notification may already have completed this run or confirmed an active turn.
        with self._state:
            if run.result is None and worker.active_turn_id is None:
                worker.last_error = str(error)
                worker.finish("failed")

    def _start_turn(self, worker, run, prompt, effort, model, output_schema, policy=None):
        with self._state:
            run.turn_requested = True
        result = self.client.request("turn/start", present(
            threadId=worker.thread_id, input=text_input(prompt), effort=effort,
            model=model, outputSchema=output_schema, sandboxPolicy=policy,
        ))
        with self._state:
            if run.result is None:
                worker.active_turn_id = result["turn"]["id"]

    def _wait_result(self, worker, run, wait, deadline):
        if wait:
            run.done_event.wait(max(0, deadline - time.monotonic()))
        with self._state:
            result = dict(run.result if run.result is not None else worker.snapshot())
            if wait and run.result is None:
                result["timed_out"] = True
        return result

    def start_worker(self, prompt, cwd=None, alias=None, worktree=False, create_cwd=False,
                     sandbox="workspace-write", writable_roots=None, effort=None, model=None,
                     output_schema=None, wait=False, timeout_seconds=300):
        return self._launch_worker(None, prompt, cwd, alias, worktree, create_cwd, sandbox,
                                   writable_roots, effort, model, output_schema, wait, timeout_seconds)

    def fork_worker(self, prompt, source_thread_id=None, source_alias=None, alias=None, cwd=None,
                    worktree=False, create_cwd=False, sandbox=None, writable_roots=None,
                    effort=None, model=None, output_schema=None, wait=False, timeout_seconds=300):
        if (source_thread_id is None) == (source_alias is None):
            raise WorkerError("Provide exactly one of source_thread_id or source_alias.")
        with self._mutations:
            source = self._worker(source_thread_id, source_alias)
        result = self._launch_worker(source, prompt, cwd, alias, worktree, create_cwd, sandbox,
                                     writable_roots, effort, model, output_schema, wait, timeout_seconds)
        result["forked_from"] = source.thread_id
        return result

    def _launch_worker(self, source, prompt, cwd, alias, worktree, create_cwd, sandbox,
                       writable_roots, effort, model, output_schema, wait, timeout_seconds):
        deadline = time.monotonic() + timeout_seconds
        if alias is not None and (not alias.strip() or alias != alias.strip()):
            raise WorkerError("Provide an alias without leading or trailing whitespace.")
        policy = sandbox_policy(sandbox or "workspace-write", writable_roots) if writable_roots is not None else None
        if alias is not None:
            with self._state:
                if alias in self._reserved_aliases or alias in self.aliases.read():
                    raise WorkerError("Worker alias already exists: " + alias)
                self._reserved_aliases.add(alias)
        path = branch = None
        run = None
        try:
            if worktree:
                if cwd is None and source is not None:
                    cwd = source.cwd
                    if not cwd:
                        raise WorkerError("Provide cwd when forking a worktree from a thread without a recorded cwd.")
                path, branch = self.worktrees.create(directory(cwd), alias)
                actual_cwd = path
                with self._state:
                    self._starting_worktrees.add(Path(path))
            elif source is not None and cwd is None and not create_cwd:
                actual_cwd = source.cwd
            else:
                actual_cwd = directory(cwd, create_cwd)
            params = present(
                cwd=actual_cwd, sandbox=sandbox, approvalPolicy="never", model=model,
                ephemeral=False,
            )
            if source is None:
                thread = self.client.request("thread/start", params)["thread"]
            else:
                params.update(threadId=source.thread_id, excludeTurns=True)
                thread = self.client.request("thread/fork", params)["thread"]
                if thread["id"] == source.thread_id:
                    raise WorkerError("Codex returned the source thread ID instead of a new fork.")
                actual_cwd = thread.get("cwd") or actual_cwd
            worker = Worker(thread["id"], actual_cwd, path, branch, alias)
            # Publish the alias and its running worker together before allowing a resume.
            with self._mutations:
                self._save(worker, new=True)
                with self._state:
                    self.workers[worker.thread_id] = worker
                    run = worker.begin()
            self._start_turn(worker, run, prompt, effort, model, output_schema, policy)
        except Exception as exc:
            if run is not None:
                self._fail_pending_run(worker, run, exc)
            elif path is not None:
                try:
                    repo, managed_path = self.worktrees.describe(path)
                    self.worktrees.remove(repo, managed_path)
                    self.worktrees.delete_branch(repo, managed_path, branch)
                except (OSError, WorkerError, subprocess.TimeoutExpired) as cleanup_error:
                    raise WorkerError(str(exc) + "; worktree rollback failed: " + str(cleanup_error)) from exc
            raise
        finally:
            with self._state:
                self._reserved_aliases.discard(alias)
                if path is not None:
                    self._starting_worktrees.discard(Path(path))
        return self._wait_result(worker, run, wait, deadline)

    def resume_worker(self, prompt, thread_id=None, alias=None, cwd=None, sandbox=None,
                      effort=None, model=None, output_schema=None, wait=False, timeout_seconds=300):
        deadline = time.monotonic() + timeout_seconds
        with self._mutations:
            worker = self._worker(thread_id, alias)
            with self._state:
                if worker.status == "running":
                    raise WorkerError("This worker already has an active turn. Use codex_steer_worker.")
                effective_cwd = cwd if cwd is not None else worker.cwd
                run = worker.begin()
        try:
            if effective_cwd is not None:
                effective_cwd = directory(effective_cwd)
            result = self.client.request("thread/resume", present(
                threadId=worker.thread_id, cwd=effective_cwd, sandbox=sandbox,
                approvalPolicy="never", model=model,
            ))
            thread = result["thread"]
            if thread["id"] != worker.thread_id:
                raise WorkerError("Codex resumed a different thread.")
            with self._state:
                worker.cwd = thread.get("cwd") or effective_cwd
                worker.updated_at = time.time()
            self._save(worker)
            self._start_turn(worker, run, prompt, effort, model, output_schema)
        except Exception as exc:
            self._fail_pending_run(worker, run, exc)
            raise
        return self._wait_result(worker, run, wait, deadline)

    def _active(self, thread_id, alias):
        worker = self._worker(thread_id, alias)
        with self._state:
            if worker.status != "running" or worker.active_turn_id is None:
                raise WorkerError("This worker has no active turn.")
            return worker.thread_id, worker.active_turn_id

    def steer_worker(self, prompt, thread_id=None, alias=None):
        thread_id, turn_id = self._active(thread_id, alias)
        result = self.client.request("turn/steer", {
            "threadId": thread_id, "expectedTurnId": turn_id, "input": text_input(prompt),
        })
        return {"thread_id": thread_id, "turn_id": result["turnId"]}

    def cancel_worker(self, thread_id=None, alias=None):
        thread_id, turn_id = self._active(thread_id, alias)
        self.client.request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})
        return {"thread_id": thread_id, "turn_id": turn_id, "cancellation_requested": True}

    def worker_status(self, thread_id=None, alias=None, thread_ids=None,
                      wait_for_completion=False, timeout_seconds=180):
        deadline = time.monotonic() + timeout_seconds
        if thread_ids is not None:
            if thread_id is not None or alias is not None:
                raise WorkerError("Use thread_ids on its own.")
            workers = [self._worker(value) for value in dict.fromkeys(thread_ids)]
        elif thread_id is not None or alias is not None:
            workers = [self._worker(thread_id, alias)]
        else:
            for name in self.aliases.read():
                self._worker(None, name)
            with self._state:
                workers = list(self.workers.values())
        with self._state:
            observations = [(worker, worker.run if worker.status == "running" else None)
                            for worker in workers]
        statuses = []
        for worker, run in observations:
            if run is not None:
                status = self._wait_result(worker, run, wait_for_completion, deadline)
            else:
                with self._state:
                    status = worker.snapshot()
            if status["worktree_path"] is not None:
                try:
                    status["git_status"] = git(status["worktree_path"], "status", "--short")
                except (OSError, WorkerError, subprocess.TimeoutExpired) as exc:
                    status["git_status_error"] = str(exc)
            statuses.append(status)
        return {"workers": statuses}

    def read_thread(self, thread_id=None, alias=None, max_turns=5):
        thread_id = self._worker(thread_id, alias).thread_id
        thread = self.client.request("thread/read", {
            "threadId": thread_id, "includeTurns": True,
        })["thread"]
        turns = thread["turns"][-max_turns:]
        if thread.get("historyMode") == "paginated" and (
            len(turns) < max_turns or any(turn.get("itemsView") != "full" for turn in turns)
        ):
            page = self.client.request("thread/turns/list", {
                "threadId": thread_id, "limit": max_turns, "itemsView": "full",
            })
            turns = list(reversed(page["data"]))
        return {"thread_id": thread_id, "cwd": thread.get("cwd"),
                "turns": [self._summarize_turn(turn) for turn in turns]}

    @staticmethod
    def _summarize_turn(turn):
        messages = []
        for item in turn["items"]:
            if item["type"] == "userMessage":
                parts = [part["text"] for part in item["content"] if part["type"] == "text"]
                if parts:
                    messages.append({"role": "user", "text": "\n".join(parts)})
            elif item["type"] == "agentMessage" and item.get("phase") != "commentary":
                messages.append({"role": "assistant", "text": item["text"]})
        error = turn.get("error")
        return {"turn_id": turn["id"], "status": turn["status"], "messages": messages,
                "error": error["message"] if error else None}

    def cleanup_worktree(self, worktree_path=None, alias=None, delete_branch=False, force=False):
        with self._mutations:
            worker = self._worker(None, alias) if alias is not None else None
            if worker is not None:
                if not worker.worktree_path:
                    raise WorkerError("This alias has no managed worktree.")
                if worktree_path is not None and Path(worktree_path).expanduser().resolve() != Path(worker.worktree_path):
                    raise WorkerError("worktree_path and alias identify different worktrees.")
                worktree_path = worker.worktree_path
            if not worktree_path:
                raise WorkerError("Provide worktree_path or alias.")
            repo, path = self.worktrees.describe(Path(worktree_path).expanduser())
            with self._state:
                affected = [worker for worker in self.workers.values() if worker.worktree_path
                            and Path(worker.worktree_path).resolve() == path]
                if path in self._starting_worktrees or any(worker.status == "running" for worker in affected):
                    raise WorkerError("Wait for the active turn before removing its worktree.")

            # Release any open app-server directory handles on Windows before removing the worktree.
            for affected_worker in affected:
                try:
                    self.client.request("thread/unsubscribe", {"threadId": affected_worker.thread_id})
                except (WorkerError, OSError):
                    pass

            def release_idle_connection():
                with self._state:
                    any_running = bool(self._starting_worktrees) or any(
                        w.status == "running" for w in self.workers.values()
                    )
                if not any_running and isinstance(self.client, AppServerClient):
                    with self.client._lifecycle:
                        with self.client._lock:
                            conn = self.client._connection
                            self.client._connection = None
                        if conn is not None:
                            self.client._stop(conn)

            self.worktrees.remove(repo, path, force, release_handles=release_idle_connection)

            def clear(entries):
                for entry in entries.values():
                    saved_path = entry.get("worktree_path")
                    if saved_path and Path(saved_path).resolve() == path:
                        entry.update(worktree_path=None, branch=None, updated_at=time.time())

            if self.aliases.read():
                self.aliases.update(clear)
            with self._state:
                for affected_worker in affected:
                    affected_worker.worktree_path = affected_worker.branch = None
                    affected_worker.updated_at = time.time()
            if delete_branch:
                self.worktrees.delete_branch(repo, path, None)
            return {"worktree_path": str(path), "removed": True, "branch_deleted": delete_branch}


def schema(kind, **keywords):
    return {"type": kind, **keywords}


STRING = schema("string", minLength=1)
FLAG = schema("boolean", default=False)
STRINGS = schema("array", items=STRING)
SANDBOX = schema("string", enum=["workspace-write", "read-only"])
SELECTOR = {"thread_id": STRING, "alias": STRING}
TURN_OPTIONS = {
    "prompt": STRING, "effort": STRING, "model": STRING, "output_schema": schema("object"),
    "wait": FLAG, "timeout_seconds": schema("number", minimum=0, default=300),
}


def tool(name, description, properties, required=()):
    return {
        "name": "codex_" + name,
        "description": description,
        "inputSchema": schema("object", properties=properties, required=list(required),
                              additionalProperties=False),
    }


TOOLS = [
    tool("list_threads", "List local Codex threads with saved worker aliases, running state, and optional cursor pagination.", {
        "cwd": STRING, "search_term": schema("string"), "cursor": STRING,
        "limit": schema("integer", minimum=1, maximum=4294967295, default=20),
    }),
    tool("start_worker", "Start a fresh thread for a new project, topic, or independent blind review. "
         "Prefer codex_resume_worker for sequential follow-ups and codex_fork_worker for parallel "
         "branches sharing context and prompt cache.", {
        **TURN_OPTIONS, "cwd": STRING, "alias": STRING, "worktree": FLAG, "create_cwd": FLAG,
        "sandbox": dict(SANDBOX, default="workspace-write"), "writable_roots": STRINGS,
    }, ("prompt",)),
    tool("resume_worker", "Continue a warm thread by ID or alias, reusing its prompt cache. "
         "Optionally switch cwd.", {
        **TURN_OPTIONS, **SELECTOR, "cwd": STRING, "sandbox": SANDBOX,
    }, ("prompt",)),
    tool("fork_worker", "Fork a warm thread by source_thread_id or source_alias into an independent "
         "thread for parallel work, inheriting context and prompt cache. Optionally isolate it in "
         "a Git worktree or directory.", {
        **TURN_OPTIONS, "source_thread_id": STRING, "source_alias": STRING, "alias": STRING,
        "cwd": STRING, "worktree": FLAG, "create_cwd": FLAG, "sandbox": SANDBOX, "writable_roots": STRINGS,
    }, ("prompt",)),
    tool("steer_worker", "Send a prompt to a worker's active turn.", {**SELECTOR, "prompt": STRING}, ("prompt",)),
    tool("worker_status", "Inspect one, several, or all tracked workers and optionally await completion.", {
        **SELECTOR, "thread_ids": STRINGS, "wait_for_completion": FLAG,
        "timeout_seconds": schema("number", minimum=0, default=180),
    }),
    tool("cancel_worker", "Request interruption of a worker's active turn.", SELECTOR),
    tool("read_thread", "Read recent user and assistant messages from a local Codex thread.", {
        **SELECTOR, "max_turns": schema("integer", minimum=1, maximum=4294967295, default=5),
    }),
    tool("cleanup_worktree", "Remove a managed Git worktree and optionally delete its branch.", {
        "worktree_path": STRING, "alias": STRING, "delete_branch": FLAG, "force": FLAG,
    }),
]
TOOL_SCHEMAS = {entry["name"]: entry["inputSchema"] for entry in TOOLS}


def validate(value, rules, label):
    kind = rules["type"]
    types = {
        "object": (dict,), "array": (list,), "string": (str,), "boolean": (bool,),
        "integer": (int,), "number": (int, float),
    }
    if type(value) not in types[kind]:
        raise WorkerError(label + " must be of type " + kind + ".")
    if "enum" in rules and value not in rules["enum"]:
        raise WorkerError(label + " must be one of: " + ", ".join(rules["enum"]))
    if "minLength" in rules and len(value) < rules["minLength"]:
        raise WorkerError(label + " cannot be empty.")
    if kind in {"integer", "number"}:
        if not rules.get("minimum", float("-inf")) <= value <= rules.get("maximum", float("inf")):
            raise WorkerError(label + " is outside the permitted range.")
        if value == float("inf") or value == float("-inf"):
            raise WorkerError(label + " must be finite.")
    if kind == "object" and "properties" in rules:
        properties = rules["properties"]
        for field_name in rules["required"]:
            if field_name not in value:
                raise WorkerError("Missing argument: " + field_name)
        for field_name, field_value in value.items():
            if field_name not in properties:
                raise WorkerError("Unknown argument: " + field_name)
            validate(field_value, properties[field_name], field_name)
    if kind == "array":
        for index, item in enumerate(value):
            validate(item, rules["items"], "{}[{}]".format(label, index))


PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_VERSIONS = {"2024-11-05", "2025-03-26", PROTOCOL_VERSION}


class MCPServer:
    def __init__(self, workers, output):
        self.workers = workers
        self.output = output
        self._output_lock = threading.Lock()
        self._stopping = threading.Event()

    def send(self, message):
        with self._output_lock:
            self.output.write(json_line(message))
            self.output.flush()

    def dispatch(self, message):
        request_id = message.get("id") if isinstance(message, dict) else None
        if (not isinstance(message, dict) or message.get("jsonrpc") != "2.0"
                or not isinstance(message.get("method"), str)):
            self.send(rpc_error(request_id, -32600, "Invalid Request"))
            return
        if "id" not in message:
            return
        method = message["method"]
        params = message.get("params", {})
        if not isinstance(params, dict):
            self.send(rpc_error(request_id, -32602, "Expected named parameters."))
            return
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if isinstance(requested, str) and requested in SUPPORTED_VERSIONS else PROTOCOL_VERSION
            result = {
                "protocolVersion": version, "capabilities": {"tools": {}},
                "serverInfo": {"name": NAME, "version": VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in TOOL_SCHEMAS:
                self.send(rpc_error(request_id, -32602, "Unknown tool."))
                return
            if self._stopping.is_set():
                return
            result = self._call_tool(name, params.get("arguments", {}))
        else:
            self.send(rpc_error(request_id, -32601, "Method not found."))
            return
        self.send(rpc_result(request_id, result))

    def _call_tool(self, name, arguments):
        try:
            validate(arguments, TOOL_SCHEMAS[name], "arguments")
            value = getattr(self.workers, name[len("codex_"):])(**arguments)
            content = {"type": "text", "text": json.dumps(value, ensure_ascii=False, allow_nan=False)}
            return {"content": [content]}
        except (WorkerError, OSError, subprocess.TimeoutExpired, ValueError, OverflowError) as exc:
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        except Exception as exc:
            print("MCP tool failed: " + repr(exc), file=sys.stderr)
            return {"content": [{"type": "text", "text": "Unexpected Codex MCP server error."}], "isError": True}

    def serve(self, source):
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as handlers:
            try:
                for line in source:
                    try:
                        message = json.loads(line)
                    except ValueError:
                        self.send(rpc_error(None, -32700, "Parse error."))
                        continue
                    if isinstance(message, dict) and message.get("method") == "tools/call":
                        handlers.submit(self.dispatch, message)
                    else:
                        self.dispatch(message)
            finally:
                self._stopping.set()
                self.workers.client.close()


def main():
    def stop(signum, _frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, stop)
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    MCPServer(WorkerService(), sys.stdout).serve(sys.stdin)


if __name__ == "__main__":
    main()

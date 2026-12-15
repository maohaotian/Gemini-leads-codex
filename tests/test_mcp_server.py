"""Local unit tests and opt-in MCP tests against the installed Codex binary."""

import concurrent.futures
import json
import os
from pathlib import Path
import queue
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server/codex_mcp_server.py"
sys.path.insert(0, str(SERVER.parent))
import codex_mcp_server as mcp


TOOL_NAMES = {
    "codex_fork_worker",
    "codex_list_threads", "codex_start_worker", "codex_resume_worker", "codex_steer_worker",
    "codex_worker_status", "codex_cancel_worker", "codex_read_thread", "codex_cleanup_worktree",
}


def seed_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    mcp.git(path, "init", "-q")
    mcp.git(path, "config", "user.name", "MCP Tests")
    mcp.git(path, "config", "user.email", "mcp-tests@example.invalid")
    mcp.git(path, "config", "commit.gpgSign", "false")
    (path / "base.txt").write_text("base\n", encoding="utf-8")
    mcp.git(path, "add", "base.txt")
    tree = mcp.git(path, "write-tree")
    revision = mcp.git(path, "commit-tree", tree, "-m", "Seed test repository")
    mcp.git(path, "update-ref", "HEAD", revision)
    return revision


def fake_app():
    """Use real pipes to exercise the transport without starting Codex."""
    if sys.argv[-1] == "proxy" and os.environ.get("TEST_FAKE_PROXY_READY") != "1":
        for _ in sys.stdin:
            pass
        return
    initialized = False
    buffered = None
    approval = None

    def send(message):
        sys.stdout.write(mcp.json_line(message))
        sys.stdout.flush()

    for line in sys.stdin:
        request = json.loads(line)
        method = request.get("method")
        request_id = request.get("id")
        if method == "initialize":
            assert request == {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"clientInfo": {"name": mcp.NAME, "version": mcp.VERSION}},
            }
            send(mcp.rpc_result(request_id, {}))
        elif method == "initialized":
            assert set(request) == {"jsonrpc", "method"}
            initialized = True
        elif method == "test/exit":
            assert initialized
            return
        elif method == "test/reverse":
            assert initialized
            if buffered is None:
                buffered = request
            else:
                send(mcp.rpc_result(request_id, request["params"]))
                send(mcp.rpc_result(buffered["id"], buffered["params"]))
                buffered = None
        elif method == "test/approval":
            assert initialized
            approval = request_id
            send({"jsonrpc": "2.0", "id": "approval", "method": "item/requestApproval", "params": {}})
        elif request_id == "approval":
            assert "error" in request
            send(mcp.rpc_result(approval, request["error"]["code"]))
        else:
            assert initialized
            send(mcp.rpc_result(request_id, request["params"]))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.command = [sys.executable, str(Path(__file__).resolve()), "--fake-app"]
        self.client = mcp.AppServerClient(request_timeout=5, command=self.command)
        self.addCleanup(self.client.close)
        env_patch = patch.dict(os.environ, {"CODEX_USE_DAEMON": "0"})
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def test_correlation_approval_decline_and_restart(self):
        self.assertIsNone(self.client._connection)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as handlers:
            first = handlers.submit(self.client.request, "test/reverse", {"value": 1})
            second = handlers.submit(self.client.request, "test/reverse", {"value": "你好"})
            self.assertEqual(first.result(), {"value": 1})
            self.assertEqual(second.result(), {"value": "你好"})
        original = self.client._connection.process
        self.assertEqual(self.client.request("test/approval", {}), -32601)
        self.assertIs(self.client._connection.process, original)
        with self.assertRaises(mcp.ConnectionLost):
            self.client.request("test/exit", {})
        self.assertEqual(self.client.request("test/ping", {"restart": True}), {"restart": True})
        replacement = self.client._connection.process
        self.assertIsNot(replacement, original)
        self.client.close()
        self.assertEqual(replacement.poll(), 0)

    def test_request_timeout(self):
        with self.assertRaisesRegex(mcp.WorkerError, "timed out"):
            self.client.request("test/reverse", {}, timeout=0.05)
        self.assertEqual(self.client.request("test/ping", {}), {})

    def test_daemon_handshake_timeout_falls_back(self):
        with patch.dict(os.environ, {"CODEX_USE_DAEMON": "1"}):
            self.assertEqual(self.client.request("test/ping", {"stdio": True}), {"stdio": True})
        self.assertEqual(self.client._connection.process.args[-1], "--stdio")

    def test_daemon_proxy_is_kept_after_successful_handshake(self):
        with patch.dict(os.environ, {"CODEX_USE_DAEMON": "1", "TEST_FAKE_PROXY_READY": "1"}):
            self.assertEqual(self.client.request("test/ping", {}), {})
            self.assertEqual(self.client.request("test/ping", {}), {})
        self.assertEqual(self.client._connection.process.args[-1], "proxy")


class BinaryFinderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enter_temp_directory())
        self.which = patch.object(mcp.shutil, "which")
        self.find_on_path = self.which.start()
        self.addCleanup(self.which.stop)

    def enter_temp_directory(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return temp.name

    def binary(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        path.chmod(0o700)
        return path

    def platform(self, name, **env):
        # Change the module's OS view only. pathlib still uses the actual host.
        return patch.multiple(mcp, os=MockOS(name, env))

    def test_override_is_first_and_rejects_shims(self):
        override = self.binary("custom/codex.exe")
        with self.platform("nt", CODEX_BIN=str(override)):
            self.assertEqual(mcp.find_codex_binary(), str(override.resolve()))
        self.find_on_path.assert_not_called()
        shim = self.binary("codex.cmd")
        with self.platform("nt", CODEX_BIN=str(shim)):
            with self.assertRaisesRegex(mcp.WorkerError, "native"):
                mcp.find_codex_binary()

    def test_windows_daemon_then_npm_then_path(self):
        self.find_on_path.side_effect = lambda name: str(self.root / "npm" / name)
        daemon = self.binary(".codex/packages/app-server-daemon/current/bin/codex.exe")
        native = self.binary("npm/node_modules/@openai/codex-win32-x64/vendor/x64-pc-windows-msvc/codex/codex.exe")
        with self.platform("nt", USERPROFILE=str(self.root)):
            self.assertEqual(mcp.find_codex_binary(), str(daemon))
            daemon.unlink()
            self.assertEqual(mcp.find_codex_binary(), str(native))
            native.unlink()
            self.assertEqual(mcp.find_codex_binary(), str(self.root / "npm/codex.exe"))

    def test_posix_daemon_then_path(self):
        binary = self.binary(".codex/packages/app-server-daemon/current/bin/codex")
        with self.platform("posix"), patch.object(mcp.Path, "home", return_value=self.root):
            self.assertEqual(mcp.find_codex_binary(), str(binary))
            binary.unlink()
            self.find_on_path.return_value = "/usr/bin/codex"
            self.assertEqual(mcp.find_codex_binary(), "/usr/bin/codex")
            self.find_on_path.return_value = None
            with self.assertRaisesRegex(mcp.WorkerError, "not found"):
                mcp.find_codex_binary()


class MockOS:
    def __init__(self, name, env):
        self.name = name
        self.environ = env

    def __getattr__(self, name):
        return getattr(os, name)


class ProtocolClient:
    """Return v2 responses and emit notifications in controllable order."""

    def __init__(self):
        self.calls = []
        self.next_turn = 0
        self.finish_before_response = True
        self.history = []
        self.cwd = None

    def request(self, method, params):
        self.calls.append((method, params))
        if method == "thread/list":
            return {"data": [{"id": "thread-1", "status": {"type": "idle"}}], "nextCursor": None}
        if method == "thread/fork":
            return {"thread": {"id": uuid.uuid4().hex, "cwd": params.get("cwd", self.cwd)}}
        if method in {"thread/start", "thread/resume"}:
            self.cwd = params.get("cwd", self.cwd)
            return {"thread": {"id": "thread-1", "cwd": self.cwd}}
        if method == "thread/read":
            return {"thread": {"id": "thread-1", "cwd": self.cwd, "turns": self.history}}
        if method == "turn/start":
            if params["threadId"] != "thread-1":
                turn = {"id": uuid.uuid4().hex, "status": "completed", "items": []}
                self.on_notification("turn/completed", {"threadId": params["threadId"], "turn": turn})
                return {"turn": turn}
            self.next_turn += 1
            turn = {"id": "turn-" + str(self.next_turn), "status": "inProgress", "items": []}
            self.notify("turn/started", turn=turn)
            if self.finish_before_response:
                self.notify("item/agentMessage/delta", turnId=turn["id"], itemId="answer", delta="stream")
                for item_id, phase, text in [
                    ("comment", "commentary", "Working..."), ("answer", "final_answer", "Final"),
                    ("partial", "partial_answer", "Partial"),
                ]:
                    item = {"id": item_id, "type": "agentMessage", "phase": phase, "text": text}
                    self.notify("item/completed", turnId=turn["id"], item=item, completedAtMs=0)
                self.notify("error", turnId=turn["id"], error={"message": "Retrying"}, willRetry=True)
                self.finish(turn["id"], "completed", [
                    {"id": "user", "type": "userMessage", "content": params["input"]},
                    {"id": "answer", "type": "agentMessage", "phase": "final_answer", "text": "Final"},
                ])
            return {"turn": turn}
        if method == "turn/steer":
            return {"turnId": params["expectedTurnId"]}
        if method == "turn/interrupt":
            self.finish(params["turnId"], "interrupted", [])
            return {}
        if method == "thread/unsubscribe":
            return {"status": "unsubscribed"}
        raise AssertionError("Unexpected method " + method)

    def finish(self, turn_id, status, items, error=None):
        turn = {"id": turn_id, "status": status, "items": items, "error": error}
        self.history.append(turn)
        self.notify("turn/completed", turn=turn)

    def notify(self, method, **params):
        self.on_notification(method, dict(params, threadId="thread-1"))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = ProtocolClient()
        self.aliases = mcp.AliasStore(self.root / ".codex/gemini_leads_codex_aliases.json")
        self.workers = mcp.WorkerService(self.client, self.aliases)

    def test_parallel_starts_overlap_in_worktree_creation_and_both_rpcs(self):
        # Neither call can pass a barrier until both workers have reached that step.
        worktree_add = threading.Barrier(2, timeout=5)
        thread_start = threading.Barrier(2, timeout=5)
        turn_start = threading.Barrier(2, timeout=5)

        def create(cwd, alias):
            worktree_add.wait()
            return str(Path(cwd) / alias), "codex/" + alias

        def request(method, params):
            if method == "thread/start":
                thread_start.wait()
                return {"thread": {"id": "thread-" + Path(params["cwd"]).name}}
            self.assertEqual(method, "turn/start")
            turn_start.wait()
            return {"turn": {"id": "turn-" + params["threadId"]}}

        names = ("alpha", "beta")
        with patch.object(self.workers.worktrees, "create", side_effect=create), \
                patch.object(self.client, "request", side_effect=request), \
                concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            starts = [pool.submit(self.workers.start_worker, "Go", cwd=str(self.root),
                                  alias=name, worktree=True) for name in names]
            results = [future.result() for future in starts]
        saved = self.aliases.read()
        for name, result in zip(names, results):
            self.assertEqual(saved[name]["thread_id"], "thread-" + name)
            self.assertEqual(result["active_turn_id"], "turn-thread-" + name)

    def test_failed_start_releases_alias_and_rolls_back_worktree(self):
        repo = self.root / "repo"
        seed_repo(repo)

        def fail_start(method, params):
            self.assertEqual(method, "thread/start")
            with self.assertRaisesRegex(mcp.WorkerError, "already exists"):
                self.workers.start_worker("Duplicate", cwd=str(repo), alias="reserved")
            with self.assertRaisesRegex(mcp.WorkerError, "active turn"):
                self.workers.cleanup_worktree(worktree_path=params["cwd"])
            raise mcp.WorkerError("Failed to start thread")

        with patch.object(self.client, "request", side_effect=fail_start):
            with self.assertRaisesRegex(mcp.WorkerError, "Failed to start thread"):
                self.workers.start_worker("First", cwd=str(repo), alias="reserved", worktree=True)
        self.assertEqual(mcp.git(repo, "branch", "--list", "codex/*"), "")
        self.assertEqual(list((repo / ".codex-tasks/worktrees").iterdir()), [])
        self.assertEqual(self.aliases.read(), {})
        retry = self.workers.start_worker("Retry", cwd=str(repo), alias="reserved")
        self.assertEqual(retry["status"], "completed")

    def test_fork_by_alias_and_id_forwards_thread_and_turn_options(self):
        self.workers.start_worker("Remember", cwd=str(self.root), alias="parent")
        for selector, cwd in [({"source_alias": "parent"}, None),
                              ({"source_thread_id": "thread-1"}, str(self.root / "new"))]:
            with self.subTest(selector=selector):
                child = self.workers.fork_worker("Recall", **selector, cwd=cwd, create_cwd=cwd is not None,
                                                 sandbox="workspace-write", writable_roots=[str(self.root)],
                                                 model="test", effort="low", output_schema={"type": "object"},
                                                 wait=True, timeout_seconds=1)
                self.assertEqual(child["forked_from"], "thread-1")
                self.assertNotEqual(child["thread_id"], "thread-1")
                self.assertEqual(child["status"], "completed")
                self.assertTrue(Path(child["cwd"]).is_dir())
                self.assertEqual(self.client.calls[-2], ("thread/fork", {
                    "threadId": "thread-1", "approvalPolicy": "never", "ephemeral": False,
                    "excludeTurns": True, "cwd": str(Path(cwd or self.root).resolve()), "sandbox": "workspace-write",
                    "model": "test",
                }))
                self.assertEqual(self.client.calls[-1], ("turn/start", {
                    "threadId": child["thread_id"], "input": mcp.text_input("Recall"),
                    "effort": "low", "model": "test", "outputSchema": {"type": "object"},
                    "sandboxPolicy": {"type": "workspaceWrite", "writableRoots": [str(self.root.resolve())],
                                      "networkAccess": False},
                }))

    def test_fork_unknown_cwd_and_default_sandbox(self):
        self.client.cwd = str(self.root)
        child = self.workers.fork_worker("Go", source_thread_id="remote", writable_roots=[])
        self.assertEqual(self.client.calls[0], ("thread/fork", {
            "threadId": "remote", "approvalPolicy": "never", "ephemeral": False, "excludeTurns": True,
        }))
        self.assertEqual(child["cwd"], str(self.root))
        self.assertEqual(self.client.calls[1][1]["sandboxPolicy"]["type"], "workspaceWrite")
        with self.assertRaisesRegex(mcp.WorkerError, "Provide cwd"):
            self.workers.fork_worker("Go", source_thread_id="remote", worktree=True)

    def test_fork_rejects_invalid_selectors_aliases_and_reused_thread_id(self):
        for selector in [{}, {"source_thread_id": "parent", "source_alias": "p"}]:
            with self.assertRaisesRegex(mcp.WorkerError, "source_thread_id.*source_alias"):
                self.workers.fork_worker("Go", **selector)
        for alias in ["", " ", " leading", "trailing "]:
            with self.assertRaisesRegex(mcp.WorkerError, "alias"):
                self.workers.fork_worker("Go", source_thread_id="parent", alias=alias)
        self.assertEqual(self.client.calls, [])
        with patch.object(self.client, "request", return_value={"thread": {"id": "parent"}}):
            with self.assertRaisesRegex(mcp.WorkerError, "source thread"):
                self.workers.fork_worker("Go", source_thread_id="parent", alias="child")
        self.assertEqual(self.aliases.read(), {})

    def test_fork_worktrees_use_inherited_or_explicit_repo_and_persist_aliases(self):
        seed_repo(self.root / "parent")
        seed_repo(self.root / "other")
        self.workers.start_worker("Go", cwd=str(self.root / "parent"), alias="parent")
        for name, cwd in [("parent", None), ("other", str(self.root / "other"))]:
            alias = "child-" + name
            child = self.workers.fork_worker("Go", source_alias="parent", alias=alias, cwd=cwd, worktree=True)
            path = Path(child["worktree_path"])
            self.assertEqual(path.parent, self.root.resolve() / name / ".codex-tasks/worktrees")
            self.assertTrue(path.is_dir())
            self.assertEqual(self.client.calls[-2][1]["cwd"], str(path))
            saved = self.aliases.read()[alias]
            for key in ("thread_id", "cwd", "worktree_path", "branch"):
                self.assertEqual(saved[key], child[key])
            self.workers.cleanup_worktree(alias=alias, delete_branch=True)

    def test_failed_fork_rolls_back_worktree_and_releases_alias(self):
        repo = self.root / "repo"
        seed_repo(repo)

        def fail_fork(method, params):
            self.assertEqual(method, "thread/fork")
            with self.assertRaisesRegex(mcp.WorkerError, "already exists"):
                self.workers.fork_worker("Duplicate", source_thread_id="parent", alias="child")
            with self.assertRaisesRegex(mcp.WorkerError, "active turn"):
                self.workers.cleanup_worktree(worktree_path=params["cwd"])
            raise mcp.WorkerError("Fork failed")

        with patch.object(self.client, "request", side_effect=fail_fork):
            with self.assertRaisesRegex(mcp.WorkerError, "Fork failed"):
                self.workers.fork_worker("Go", source_thread_id="parent", alias="child",
                                         cwd=str(repo), worktree=True)
        self.assertEqual(mcp.git(repo, "branch", "--list", "codex/*"), "")
        self.assertEqual(list((repo / ".codex-tasks/worktrees").iterdir()), [])
        self.assertEqual(self.aliases.read(), {})
        self.workers.fork_worker("Retry", source_thread_id="parent", alias="child")
        with self.assertRaisesRegex(mcp.WorkerError, "already exists"):
            self.workers.fork_worker("Duplicate", source_thread_id="parent", alias="child")

    def test_parallel_forks_overlap_and_publish_distinct_aliases(self):
        barriers = {method: threading.Barrier(2, timeout=5) for method in ("thread/fork", "turn/start")}
        request = self.client.request

        def overlap(method, params):
            barriers[method].wait()
            return request(method, params)

        with patch.object(self.client, "request", side_effect=overlap), \
                concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            forks = [pool.submit(self.workers.fork_worker, "Go", source_thread_id="parent", alias=name)
                     for name in ("alpha", "beta")]
            children = [future.result() for future in forks]
        self.assertNotEqual(children[0]["thread_id"], children[1]["thread_id"])
        saved = self.aliases.read()
        for name, child in zip(("alpha", "beta"), children):
            self.assertEqual(saved[name]["thread_id"], child["thread_id"])
            self.assertEqual(child["forked_from"], "parent")

    def test_resumes_overlap_but_same_worker_is_reserved_until_failure(self):
        entered = threading.Barrier(3, timeout=5)
        release = threading.Event()

        def request(method, params):
            self.assertEqual(method, "thread/resume")
            entered.wait()
            self.assertTrue(release.wait(timeout=5))
            raise mcp.WorkerError("Resume failed")

        with patch.object(self.client, "request", side_effect=request), \
                concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(self.workers.resume_worker, "Resume", thread_id=thread_id)
                        for thread_id in ("thread-1", "thread-2")]
            try:
                entered.wait()
                with self.assertRaisesRegex(mcp.WorkerError, "active turn"):
                    self.workers.resume_worker("Duplicate", thread_id="thread-1")
                pending = self.workers.worker_status()["workers"]
                self.assertEqual([worker["status"] for worker in pending], ["running", "running"])
            finally:
                release.set()
            for attempt in attempts:
                with self.assertRaisesRegex(mcp.WorkerError, "Resume failed"):
                    attempt.result()
        failed = self.workers.worker_status(wait_for_completion=True, timeout_seconds=0)["workers"]
        self.assertEqual([worker["status"] for worker in failed], ["failed", "failed"])
        self.assertEqual(self.workers.resume_worker("Retry", thread_id="thread-1")["status"], "completed")

    def test_start_resume_alias_persistence_list_and_read(self):
        started = self.workers.start_worker(
            "First", cwd=str(self.root), alias="sample", wait=True,
            effort="low", model="demo-model", output_schema={"type": "object"},
            writable_roots=[str(self.root)],
        )
        self.assertEqual(started["status"], "completed")
        self.assertIsNone(started["active_turn_id"])
        self.assertIsNone(started["last_error"])
        self.assertEqual(started["last_turn_id"], "turn-1")
        self.assertEqual(started["last_message"], "Final")
        self.assertEqual(started["streamed_text"], "stream")
        self.assertEqual(self.client.calls[:2], [
            ("thread/start", {"cwd": str(self.root.resolve()), "sandbox": "workspace-write",
                              "approvalPolicy": "never", "model": "demo-model", "ephemeral": False}),
            ("turn/start", {"threadId": "thread-1", "input": [{"type": "text", "text": "First"}],
                            "effort": "low", "model": "demo-model", "outputSchema": {"type": "object"},
                            "sandboxPolicy": {"type": "workspaceWrite",
                                              "writableRoots": [str(self.root.resolve())],
                                              "networkAccess": False}}),
        ])
        self.assertEqual(self.aliases.read()["sample"]["thread_id"], "thread-1")
        self.assertEqual(list(self.aliases.path.parent.glob(".gemini-aliases-*")), [])
        reopened = mcp.WorkerService(self.client, mcp.AliasStore(self.aliases.path))
        with self.assertRaisesRegex(mcp.WorkerError, "already exists"):
            reopened.start_worker("Duplicate", cwd=str(self.root), alias="sample")
        with self.assertRaisesRegex(mcp.WorkerError, "different"):
            reopened.worker_status(thread_id="other", alias="sample")
        self.assertEqual(reopened.resume_worker("Second", alias="sample", wait=True)["last_turn_id"], "turn-2")
        self.assertEqual(self.client.calls[-2], (
            "thread/resume", {"threadId": "thread-1", "cwd": str(self.root.resolve()), "approvalPolicy": "never"},
        ))
        self.assertNotIn("sandboxPolicy", self.client.calls[-1][1])
        self.assertEqual(reopened.list_threads(search_term="sample")["threads"][0]["alias"], "sample")
        self.assertEqual(self.client.calls[-1], ("thread/list", {"limit": 20, "searchTerm": "sample"}))
        recent = reopened.read_thread(alias="sample", max_turns=1)["turns"]
        self.assertEqual(self.client.calls[-1], ("thread/read", {"threadId": "thread-1", "includeTurns": True}))
        self.assertEqual(recent, [{"turn_id": "turn-2", "status": "completed", "error": None,
                                   "messages": [{"role": "user", "text": "Second"},
                                                {"role": "assistant", "text": "Final"}]}])

    def test_list_threads_trims_huge_previews_and_prioritizes_aliases(self):
        self.aliases.update(lambda entries: entries.update({
            "exp-main": {"thread_id": "t-aliased", "cwd": str(self.root)},
        }))
        huge_preview = "Paper text   " + ("lorem ipsum " * 10000)
        raw_threads = [
            {
                "id": "t-huge", "cwd": "/zotero", "preview": huge_preview,
                "status": {"type": "notLoaded"}, "model": "gpt-test", "updatedAt": 200,
                "extra": {"blob": "x" * 5000}, "turns": [{"id": "huge"}], "gitInfo": {"sha": "abc"},
            },
            {
                "id": "t-aliased", "cwd": str(self.root), "preview": "Short\n  task\tprompt",
                "status": {"type": "idle"}, "model": "gpt-test", "forkedFromId": "t-parent", "updatedAt": 100,
            },
        ]
        with patch.object(self.client, "request", return_value={"data": raw_threads, "nextCursor": "c2"}):
            result = self.workers.list_threads(limit=20)
        threads = result["threads"]
        self.assertEqual([t["id"] for t in threads], ["t-aliased", "t-huge"])
        self.assertEqual(threads[0]["alias"], "exp-main")
        self.assertEqual(threads[0]["preview"], "Short task prompt")
        self.assertEqual(threads[0]["forked_from"], "t-parent")
        self.assertIsNone(threads[1]["alias"])
        self.assertLessEqual(len(threads[1]["preview"]), mcp.LIST_PREVIEW_LIMIT)
        self.assertTrue(threads[1]["preview"].endswith("..."))
        for noisy in ("extra", "turns", "gitInfo"):
            self.assertNotIn(noisy, threads[1])
        self.assertLess(len(json.dumps(result)), 2000)

    def test_list_threads_paginates_with_cursor_to_reach_aliased_thread(self):
        self.aliases.update(lambda entries: entries.update({
            "exp-main": {"thread_id": "t-exp-main", "cwd": str(self.root), "updated_at": 150},
        }))
        seen_params = []

        def paged_list(method, params):
            self.assertEqual(method, "thread/list")
            seen_params.append(params)
            if "cursor" not in params:
                return {
                    "data": [
                        {"id": "t-u1", "cwd": "/other", "preview": "Unnamed 1", "status": {"type": "idle"}},
                        {"id": "t-u2", "cwd": "/other", "preview": "Unnamed 2", "status": {"type": "idle"}},
                    ],
                    "nextCursor": "c2",
                }
            self.assertEqual(params["cursor"], "c2")
            return {
                "data": [
                    {"id": "t-u3", "cwd": "/other", "preview": "Unnamed 3", "status": {"type": "idle"}},
                    {"id": "t-exp-main", "cwd": str(self.root), "preview": "Main exp", "status": {"type": "idle"}},
                ],
                "nextCursor": None,
            }

        with patch.object(self.client, "request", side_effect=paged_list):
            page1 = self.workers.list_threads(limit=2)
            self.assertEqual([t["id"] for t in page1["threads"]], ["t-u1", "t-u2"])
            self.assertTrue(all(t["alias"] is None for t in page1["threads"]))
            self.assertEqual(page1["next_cursor"], "c2")
            self.assertEqual([a["alias"] for a in page1["saved_aliases"]], ["exp-main"])

            page2 = self.workers.list_threads(limit=2, cursor=page1["next_cursor"])
            self.assertEqual([t["id"] for t in page2["threads"]], ["t-exp-main", "t-u3"])
            self.assertEqual(page2["threads"][0]["alias"], "exp-main")
            self.assertIsNone(page2["next_cursor"])

        self.assertEqual(seen_params, [{"limit": 2}, {"limit": 2, "cursor": "c2"}])
        mcp.validate({"cursor": "c2"}, mcp.TOOL_SCHEMAS["codex_list_threads"], "arguments")
        with self.assertRaisesRegex(mcp.WorkerError, "cursor"):
            mcp.validate({"cursor": ""}, mcp.TOOL_SCHEMAS["codex_list_threads"], "arguments")

    def test_steer_cancel_wait_and_ignore_stale_notifications(self):
        self.client.finish_before_response = False
        started = self.workers.start_worker("Hold", cwd=str(self.root), alias="held")
        self.assertEqual(started["status"], "running")
        self.assertEqual(started["active_turn_id"], "turn-1")
        self.assertTrue(self.workers.list_threads()["threads"][0]["running"])
        self.assertEqual(self.workers.steer_worker("Change", alias="held")["turn_id"], "turn-1")
        self.assertEqual(self.client.calls[-1], ("turn/steer", {
            "threadId": "thread-1", "expectedTurnId": "turn-1", "input": [{"type": "text", "text": "Change"}],
        }))
        pending = self.workers.worker_status(alias="held", wait_for_completion=True, timeout_seconds=0)
        self.assertTrue(pending["workers"][0]["timed_out"])
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as handlers:
            waited = handlers.submit(self.workers.worker_status, thread_ids=["thread-1", "thread-1"],
                                     wait_for_completion=True, timeout_seconds=5)
            self.assertTrue(self.workers.cancel_worker(alias="held")["cancellation_requested"])
            self.assertEqual(self.client.calls[-1], ("turn/interrupt", {
                "threadId": "thread-1", "turnId": "turn-1",
            }))
            self.assertEqual([result["status"] for result in waited.result()["workers"]], ["interrupted"])
        resumed = self.workers.resume_worker("Hold again", alias="held")
        self.client.finish("turn-1", "failed", [], {"message": "stale"})
        self.client.notify("error", turnId="turn-2", error={"message": "Fatal"}, willRetry=False)
        self.client.finish("turn-2", "failed", [], {"message": "Final error"})
        status = self.workers.worker_status()["workers"][0]
        self.assertEqual(resumed["active_turn_id"], "turn-2")
        self.assertEqual((status["status"], status["last_error"]), ("failed", "Final error"))

    def test_disconnect_releases_worker_wait(self):
        self.client.finish_before_response = False
        self.workers.start_worker("Hold", cwd=str(self.root))
        self.client.on_disconnect()
        worker = self.workers.worker_status(wait_for_completion=True)["workers"][0]
        self.assertEqual(worker["status"], "failed")
        self.assertIn("disconnected", worker["last_error"])

    def test_paginated_history_hydrates_recent_turns(self):
        def request(method, params):
            if method == "thread/read":
                self.assertEqual(params, {"threadId": "thread-1", "includeTurns": True})
                return {"thread": {"id": "thread-1", "historyMode": "paginated", "turns": []}}
            self.assertEqual(method, "thread/turns/list")
            self.assertEqual(params, {"threadId": "thread-1", "limit": 2, "itemsView": "full"})
            return {"data": [{"id": turn_id, "status": "completed", "items": []}
                             for turn_id in ("latest", "earlier")]}

        with patch.object(self.client, "request", side_effect=request):
            turns = self.workers.read_thread(thread_id="thread-1", max_turns=2)["turns"]
        self.assertEqual([turn["turn_id"] for turn in turns], ["earlier", "latest"])

    def test_alias_updates_from_independent_stores_are_serialized(self):
        barrier = threading.Barrier(2)

        def save(name):
            store = mcp.AliasStore(self.aliases.path)
            barrier.wait(timeout=5)
            store.update(lambda entries: entries.update({name: {"thread_id": name}}))

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as handlers:
            futures = [handlers.submit(save, name) for name in ("first", "second")]
            for future in futures:
                future.result()
        self.assertEqual(set(self.aliases.read()), {"first", "second"})

    def test_directory_validation_and_isolated_create(self):
        with self.assertRaisesRegex(mcp.WorkerError, "non-empty cwd"):
            self.workers.start_worker("Missing")
        with self.assertRaisesRegex(mcp.WorkerError, "does not exist"):
            self.workers.start_worker("Missing", cwd=str(self.root / "missing"))
        with self.assertRaisesRegex(mcp.WorkerError, "workspace-write"):
            self.workers.start_worker("Wrong sandbox", cwd=str(self.root), sandbox="read-only", writable_roots=[])
        with patch.object(mcp.Path, "home", return_value=self.root):
            first = Path(mcp.directory(None, create=True))
            second = Path(mcp.directory(None, create=True))
        self.assertEqual(first.parent, self.root / ".gemini/codex-workers")
        self.assertNotEqual(first, second)
        with self.assertRaisesRegex(mcp.WorkerError, "rev-parse"):
            self.workers.start_worker("Not Git", cwd=str(first), worktree=True)

    def test_windows_large_git_root_requires_narrower_scope(self):
        (self.root / ".git").mkdir()
        (self.root / "data").write_bytes(b"1234")
        self.assertTrue(mcp.large_directory(str(self.root), max_bytes=3))
        with patch.object(mcp, "os", MockOS("nt", {})), patch.object(mcp, "large_directory", return_value=True):
            with self.assertRaisesRegex(mcp.WorkerError, "narrower writable_roots"):
                mcp.sandbox_policy("workspace-write", [str(self.root)])

    def test_git_worktree_creation_status_dirty_cleanup_and_alias(self):
        revision = seed_repo(self.root / "repo")
        repo = self.root / "repo"
        ignore = repo / ".gitignore"
        ignore.write_text("# local test\n", encoding="utf-8")
        started = self.workers.start_worker("Worktree", cwd=str(repo), alias="Git Worker", worktree=True, wait=True)
        path = Path(started["worktree_path"])
        self.assertEqual(path.parent, repo.resolve() / ".codex-tasks/worktrees")
        branch = started["branch"]
        self.assertEqual(started["cwd"], str(path))
        self.assertEqual(self.client.calls[0][1]["cwd"], str(path))
        self.assertEqual(mcp.git(path, "branch", "--show-current"), branch)
        self.assertEqual(mcp.git(path, "rev-parse", "HEAD"), revision)
        self.assertIn("/.codex-tasks/", (repo / ".git/info/exclude").read_text(encoding="utf-8").splitlines())
        self.assertEqual(ignore.read_text(encoding="utf-8"), "# local test\n")
        (path / "untracked.txt").write_text("test\n", encoding="utf-8")
        self.assertEqual(self.workers.worker_status(alias="Git Worker")["workers"][0]["git_status"],
                         "?? untracked.txt")
        with self.assertRaisesRegex(mcp.WorkerError, "git worktree"):
            self.workers.cleanup_worktree(alias="Git Worker")
        self.assertTrue(path.exists())
        result = self.workers.cleanup_worktree(alias="Git Worker", force=True, delete_branch=True)
        self.assertTrue(result["branch_deleted"])
        self.assertFalse(path.exists())
        self.assertEqual(mcp.git(repo, "branch", "--list", branch), "")
        self.assertIsNone(self.aliases.read()["Git Worker"]["worktree_path"])
        self.assertIsNone(self.aliases.read()["Git Worker"]["branch"])
        self.assertIsNone(self.workers.worker_status(alias="Git Worker")["workers"][0]["worktree_path"])


class MCPProcess:
    def __init__(self):
        self.process = subprocess.Popen(
            [sys.executable, str(SERVER)], cwd=str(ROOT), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, encoding="utf-8", bufsize=1,
        )
        self.responses = queue.Queue()
        self.received = {}
        self.next_id = 1
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        with self.process.stdout as stream:
            for line in stream:
                try:
                    self.responses.put(json.loads(line))
                except ValueError:
                    self.responses.put(ValueError("Invalid MCP stdout JSON line: " + line))
        self.responses.put(EOFError("MCP subprocess closed stdout."))

    def send(self, method, params=None, notification=False):
        request = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            request["params"] = params
        if not notification:
            request["id"] = self.next_id
            self.next_id += 1
        self.process.stdin.write(mcp.json_line(request))
        self.process.stdin.flush()
        return request.get("id")

    def result(self, request_id, timeout=15):
        deadline = time.monotonic() + timeout
        while request_id not in self.received:
            try:
                message = self.responses.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise TimeoutError("MCP request did not respond.") from None
            if isinstance(message, Exception):
                raise message
            self.received[message["id"]] = message
        return self.received.pop(request_id)

    def initialize(self):
        request = self.send("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "codex-mcp-tests", "version": "1.0.0"},
        })
        result = self.result(request)["result"]
        self.send("notifications/initialized", notification=True)
        return result

    def send_tool(self, name, **arguments):
        return self.send("tools/call", {"name": name, "arguments": arguments})

    def tool_result(self, request_id, timeout=15):
        response = self.result(request_id, timeout)
        if "error" in response:
            raise AssertionError(response["error"])
        result = response["result"]
        content = result["content"][0]["text"]
        if result.get("isError"):
            raise AssertionError(content)
        return json.loads(content)

    def call(self, name, response_timeout=15, **arguments):
        return self.tool_result(self.send_tool(name, **arguments), response_timeout)

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        finally:
            self.reader.join(timeout=5)


class MCPProtocolTests(unittest.TestCase):
    def test_live_fixture_cleans_its_workspace_and_only_its_own_aliases(self):
        with tempfile.TemporaryDirectory() as home, \
                patch.object(Path, "home", return_value=Path(home)), \
                patch.object(sys.modules[__name__], "MCPProcess") as peer:
            fixture = LiveTests()
            store = mcp.AliasStore()
            unrelated = {"personal": {"thread_id": "other"}, "mcp-live-other-task": {"thread_id": "other-run"}}
            store.update(lambda entries: entries.update(unrelated))
            try:
                fixture.setUp()
                self.assertEqual(fixture.root.parent, Path(home) / ".gemini/codex-workers/live_tests")
                self.assertTrue(fixture.root.is_dir())
                aliases = {fixture.prefix + "-" + role: {"thread_id": role} for role in ("control", "cancel")}
                store.update(lambda entries: entries.update(aliases))
            finally:
                fixture.doCleanups()
            peer.return_value.close.assert_called_once_with()
            self.assertFalse(fixture.root.exists())
            self.assertEqual(store.read(), unrelated)

    def test_stdio_initialize_and_list_tools(self):
        peer = MCPProcess()
        self.addCleanup(peer.close)
        self.assertEqual(peer.initialize(), {
            "protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
            "serverInfo": {"name": mcp.NAME, "version": mcp.VERSION},
        })
        tools = peer.result(peer.send("tools/list"))["result"]["tools"]
        self.assertEqual(len(tools), 9)
        self.assertEqual({entry["name"] for entry in tools}, TOOL_NAMES)
        for entry in tools:
            with self.subTest(tool=entry["name"]):
                self.assertTrue(entry["description"])
                self.assert_input_schema(entry["inputSchema"])
        self.assertEqual(peer.result(peer.send("ping"))["result"], {})
        self.assertEqual(peer.result(peer.send("not-a-method"))["error"]["code"], -32601)
        invalid = peer.result(peer.send_tool("codex_start_worker", prompt=42))["result"]
        self.assertTrue(invalid["isError"])
        self.assertIn("prompt must be of type string", invalid["content"][0]["text"])

    def assert_input_schema(self, schema):
        self.assertEqual(schema["type"], "object")
        self.assertIs(schema["additionalProperties"], False)
        self.assertIsInstance(schema["properties"], dict)
        self.assertIsInstance(schema["required"], list)
        self.assertEqual(len(set(schema["required"])), len(schema["required"]))
        self.assertTrue(set(schema["required"]).issubset(schema["properties"]))
        for prop in schema["properties"].values():
            self.assertIn(prop["type"], {"string", "object", "array", "boolean", "integer", "number"})
            if prop["type"] == "array":
                self.assertEqual(prop["items"], {"type": "string", "minLength": 1})
            if "default" in prop:
                mcp.validate(prop["default"], prop, "default")
            if "enum" in prop:
                self.assertEqual(len(set(prop["enum"])), len(prop["enum"]))
                for value in prop["enum"]:
                    mcp.validate(value, prop, "enum")


LIVE = os.environ.get("RUN_LIVE_TESTS") == "1" or "--live" in sys.argv
LIVE_MODEL = {"model": "gpt-5.6-luna", "effort": "low"}


@unittest.skipUnless(LIVE, "requires --live or RUN_LIVE_TESTS=1")
class LiveTests(unittest.TestCase):
    def setUp(self):
        parent = Path.home() / ".gemini" / "codex-workers" / "live_tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.root = parent / ("codex-mcp-live-" + uuid.uuid4().hex[:8])
        self.root.mkdir(exist_ok=False)
        def clean_root(target):
            def on_rm_error(func, p, _exc_info):
                try:
                    os.chmod(p, stat.S_IWRITE)
                    func(p)
                except OSError:
                    pass
            if Path(target).exists():
                shutil.rmtree(target, onerror=on_rm_error)

        self.addCleanup(clean_root, self.root)
        self.prefix = "mcp-live-" + uuid.uuid4().hex[:10]
        # Cleanups run in reverse order, so the server closes before we edit its alias file.
        self.addCleanup(self.remove_test_aliases)
        self.peer = MCPProcess()
        self.addCleanup(self.peer.close)
        self.peer.initialize()

    def remove_test_aliases(self):
        def remove(entries):
            for name in list(entries):
                if name.startswith(self.prefix + "-"):
                    del entries[name]

        mcp.AliasStore().update(remove)

    def test_list_start_with_structured_output_and_resume_by_alias(self):
        self.assertIsInstance(self.peer.call("codex_list_threads", cwd=str(self.root))["threads"], list)
        alias = self.prefix + "-arithmetic"
        output_schema = {
            "type": "object", "properties": {"answer": {"type": "integer"}},
            "required": ["answer"], "additionalProperties": False,
        }
        started = self.peer.call(
            "codex_start_worker", response_timeout=190, wait=True, timeout_seconds=180,
            prompt="Calculate 6 * 7. Write the integer only to answer.txt in the working directory. "
                   "Then report the result using the configured output schema.",
            cwd=str(self.root), alias=alias, output_schema=output_schema, **LIVE_MODEL,
        )
        self.assertEqual(started["status"], "completed", started)
        self.assertEqual(json.loads(started["last_message"]), {"answer": 42})
        self.assertEqual((self.root / "answer.txt").read_text(encoding="utf-8").strip(), "42")
        resumed = self.peer.call(
            "codex_resume_worker", response_timeout=190, wait=True, timeout_seconds=180,
            alias=alias, prompt="Replace the contents of answer.txt with 43. Reply with the result.",
            **LIVE_MODEL,
        )
        self.assertEqual(resumed["status"], "completed", resumed)
        self.assertEqual(resumed["thread_id"], started["thread_id"])
        self.assertNotEqual(resumed["last_turn_id"], started["last_turn_id"])
        self.assertEqual((self.root / "answer.txt").read_text(encoding="utf-8").strip(), "43")
        threads = self.peer.call("codex_list_threads", cwd=str(self.root))["threads"]
        self.assertTrue(any(thread["id"] == started["thread_id"] and thread["alias"] == alias for thread in threads))
        history = self.peer.call("codex_read_thread", alias=alias, max_turns=2)
        self.assertEqual([turn["turn_id"] for turn in history["turns"]],
                         [started["last_turn_id"], resumed["last_turn_id"]])

    def test_fork_worker_inherits_parent_memory_in_parallel_isolation(self):
        codeword = uuid.uuid4().hex
        parent_alias = self.prefix + "-parent"
        parent = self.peer.call(
            "codex_start_worker", cwd=str(self.root), alias=parent_alias,
            wait=True, timeout_seconds=180, response_timeout=190,
            prompt=f"Remember the codeword {codeword} for later turns. Do not write files. Reply READY.",
            **LIVE_MODEL,
        )
        self.assertEqual(parent["status"], "completed", parent)
        specs = [
            ("alpha", {"source_alias": parent_alias}),
            ("beta", {"source_thread_id": parent["thread_id"]}),
        ]
        requests = [self.peer.send_tool(
            "codex_fork_worker", alias=self.prefix + "-" + tag,
            cwd=str(self.root / tag), create_cwd=True, wait=False,
            prompt=f"Recall the codeword from our earlier turn. In your current directory write exactly "
                   f"the codeword followed by :{tag} to result.txt. Reply DONE.",
            **selector, **LIVE_MODEL,
        ) for tag, selector in specs]
        children = [self.peer.tool_result(request, timeout=90) for request in requests]
        ids = [child["thread_id"] for child in children]
        self.assertEqual(len(set(ids + [parent["thread_id"]])), 3)
        for child in children:
            self.assertEqual(child["forked_from"], parent["thread_id"])
        statuses = self.peer.call(
            "codex_worker_status", thread_ids=ids, wait_for_completion=True,
            timeout_seconds=240, response_timeout=250,
        )["workers"]
        self.assertCountEqual([worker["thread_id"] for worker in statuses], ids)
        for worker in statuses:
            self.assertEqual(worker["status"], "completed", worker)
        for (tag, _), child in zip(specs, children):
            self.assertEqual(Path(child["cwd"]), self.root / tag)
            self.assertEqual((self.root / tag / "result.txt").read_text(encoding="utf-8").strip(),
                             f"{codeword}:{tag}")
        self.assertFalse((self.root / "result.txt").exists())

    def test_parallel_worktrees_edit_in_isolation_and_cleanup(self):
        repo = self.root / "repo"
        base = seed_repo(repo)
        names = ("alpha", "beta")
        requests = [self.peer.send_tool(
            "codex_start_worker", cwd=str(repo), alias=self.prefix + "-" + name, worktree=True, wait=False,
            prompt="In this Git worktree, write exactly " + name + " to " + name + ".txt. "
                   "Do not run git add or git commit; leave the working tree change for Lead review and reply DONE.",
            **LIVE_MODEL,
        ) for name in names]
        started = [self.peer.tool_result(request, timeout=90) for request in requests]
        statuses = self.peer.call(
            "codex_worker_status", response_timeout=250, wait_for_completion=True, timeout_seconds=240,
            thread_ids=[worker["thread_id"] for worker in started],
        )["workers"]
        paths = [Path(worker["worktree_path"]) for worker in statuses]
        self.assertNotEqual(paths[0], paths[1])
        for index, (name, worker, worktree) in enumerate(zip(names, statuses, paths)):
            self.assertEqual(worker["status"], "completed", worker)
            self.assertIn(name + ".txt", worker["git_status"])
            self.assertEqual((worktree / (name + ".txt")).read_text(encoding="utf-8").strip(), name)
            self.assertFalse((worktree / (names[1 - index] + ".txt")).exists())
            self.assertFalse((repo / (name + ".txt")).exists())
            self.assertTrue(self.peer.call(
                "codex_cleanup_worktree", alias=worker["alias"], delete_branch=True, force=True,
            )["removed"])
            self.assertFalse(worktree.exists())
            self.assertEqual(mcp.git(repo, "branch", "--list", worker["branch"]), "")
        self.assertEqual(mcp.git(repo, "rev-parse", "HEAD"), base)
        self.assertEqual(mcp.git(repo, "status", "--short"), "")

    def test_steer_active_turn_and_cancel_next_turn(self):
        alias = self.prefix + "-control"
        hold_prompt = (
            "Use shell commands to read hold.txt 20 times, one separate tool call per read. "
            "Pause one second before each read. After finishing, reply with ORIGINAL. "
            "If a later user message changes the task, follow the later message."
        )
        (self.root / "hold.txt").write_text("hold", encoding="utf-8")
        started = self.peer.call(
            "codex_start_worker", response_timeout=90, cwd=str(self.root), alias=alias, wait=False,
            prompt=hold_prompt, **LIVE_MODEL,
        )
        self.assertEqual(started["status"], "running", started)
        steered = self.peer.call("codex_steer_worker", alias=alias,
                                 prompt="Stop the reads now and reply with only the marker MCP_STEERED.")
        self.assertEqual(steered["turn_id"], started["active_turn_id"])
        finished = self.await_worker(alias)
        self.assertEqual(finished["status"], "completed", finished)
        self.assertIn("MCP_STEERED", finished["last_message"])
        cancel_alias = self.prefix + "-cancel"
        fresh = self.peer.call(
            "codex_start_worker", response_timeout=90, cwd=str(self.root), alias=cancel_alias, wait=False,
            prompt="Run a single shell command that sleeps for 25 seconds, then reply DONE.",
            **LIVE_MODEL,
        )
        self.assertNotEqual(fresh["thread_id"], started["thread_id"])
        self.assertEqual(fresh["status"], "running", fresh)
        self.assertIsNotNone(fresh["active_turn_id"])
        time.sleep(1.5)
        cancelled = self.peer.call("codex_cancel_worker", alias=cancel_alias)
        self.assertTrue(cancelled["cancellation_requested"])
        self.assertEqual(cancelled["turn_id"], fresh["active_turn_id"])
        stopped = self.await_worker(cancel_alias)
        self.assertEqual(stopped["status"], "interrupted", stopped)
        self.assertEqual(stopped["last_turn_id"], fresh["active_turn_id"])
        self.assertIsNone(stopped["active_turn_id"])

    def await_worker(self, alias):
        return self.peer.call("codex_worker_status", alias=alias, wait_for_completion=True,
                              timeout_seconds=120, response_timeout=130)["workers"][0]


if __name__ == "__main__":
    if "--fake-app" in sys.argv:
        fake_app()
    else:
        unittest.main(argv=[arg for arg in sys.argv if arg != "--live"], verbosity=2)

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/pair/scripts"
sys.path.insert(0, str(SCRIPTS))
from gates import compare

THREAD = "00000000-1111-4222-8333-000000000001"
FAKE = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
prompt = sys.stdin.read()
Path("../call").write_text(json.dumps([args, prompt]))
mode = os.getenv("MODE")
if mode == "launch-error":
    sys.exit(1)
thread = "00000000-1111-4222-8333-000000000001"
if mode == "other":
    thread = "00000000-1111-4222-8333-000000000002"
print(json.dumps({"type": "thread.started", "thread_id": thread}), flush=True)
if mode == "interrupt":
    sys.exit(1)
report = dict(status="ready", summary="implemented", changed_files=[], criteria=[],
              tests=[], commands=[], limitations=[], blockers=[])
if mode == "invalid":
    del report["criteria"]
if mode == "blocked":
    report.update(status="blocked", blockers=["missing runtime"])
Path(args[args.index("-o")+1]).write_text(json.dumps(report))
'''


def row(count=10, code=0, failures=()):
    return {"tests": {"exit": code, "count": count, "failures": list(failures)}}


class Gates(unittest.TestCase):
    def test_baseline_identity(self):
        before = row(10, 1, ["test_a: assert 1", "test_b: timeout"])
        for after, expected in [
            (before, "PRE_EXISTING"), (row(11, 1, ["test_b: timeout"]), "PRE_EXISTING"),
            (row(10, 1, ["test_a: assert 2", "test_b: timeout"]), "REGRESSION"),
            (row(10, 1, ["test_c", "test_b: timeout"]), "REGRESSION"),
            (row(10, 1), "UNAVAILABLE"), (row(9), "REGRESSION"), (row(), "PASS")
        ]:
            with self.subTest(after=after):
                self.assertEqual(compare(before, after)["tests"], expected)

    def test_missing_and_empty(self):
        self.assertEqual(compare(row(), row(0))["tests"], "REGRESSION")
        self.assertEqual(compare(row(), row(None))["tests"], "UNAVAILABLE")
        na = {"lint": {"na": "no lint command"}}
        self.assertEqual(compare(na, na)["lint"], "NOT_APPLICABLE")
        self.assertEqual(compare(row(), na)["tests"], "UNAVAILABLE")
        self.assertEqual(compare(row(), row(10, 1))["tests"], "REGRESSION")
        with self.assertRaises(ValueError):
            compare(row(), {})


class Pair(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.env = dict(os.environ, XDG_STATE_HOME=str(self.base / "state"),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "tester@example.org")
        (self.repo / "lib.py").write_text("answer = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature")
        self.fake = self.base / "fake codex"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o700)
        (self.base / "plan").write_text("feature task")
        (self.base / "baseline").write_text(json.dumps(row()))

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, text=True)

    def pair(self, *args, code=0, mode="", feedback="fix $(touch injected)"):
        run = subprocess.run([sys.executable, "-B", SCRIPTS / "pair.py", *args],
                             env=dict(self.env, MODE=mode), cwd=self.repo, text=True,
                             input=feedback, capture_output=True, timeout=15)
        self.assertEqual(run.returncode, code, run.stderr + run.stdout)
        return run

    def init(self, profile="standard", code=0):
        return self.pair("init", "--profile", profile, "--base", "main",
                         "--base-sha", self.git("rev-parse", "main").strip(), "--add-dir", self.base / "cache",
                         "--baseline", "../baseline", "--handoff", "../plan", "--codex", self.fake, code=code)

    def status(self):
        return json.loads(self.pair("status").stdout)

    def test_interrupted_thread_recovers(self):
        self.init()
        self.pair("turn", "start", mode="interrupt", code=1)
        state = self.status()
        self.assertEqual(state["thread_id"], THREAD)
        self.assertEqual(state["phase"], "interrupted")
        folder = Path(state["folder"])
        self.assertNotIn(self.repo, folder.parents)
        self.assertEqual(folder.stat().st_mode & 0o077, 0)
        self.assertEqual((folder / "handoff.md").read_text(), "feature task")
        self.pair("turn", "continue")
        args, prompt = json.loads((self.base / "call").read_text())
        self.assertEqual(args[:8], ["exec", "-s", "workspace-write", "-c",
                                    "approval_policy=never", "--add-dir", str(self.base / "cache"), "resume"])
        self.assertEqual(args[8], THREAD)
        self.assertNotIn("--last", args)
        self.assertIn("$(touch injected)", prompt)
        self.assertFalse((self.repo / "injected").exists())
        self.assertEqual(self.status()["phase"], "gates")

    def test_missing_session_and_error_cap(self):
        self.init()
        self.pair("turn", "start", mode="launch-error", code=1)
        self.pair("turn", "continue", code=1)
        self.pair("retry")
        self.pair("turn", "start", mode="launch-error", code=1)
        self.pair("retry", code=1)

    def test_invalid_report_and_thread_mismatch(self):
        self.init()
        self.pair("turn", "start", mode="invalid", code=1)
        self.pair("turn", "continue", mode="other", code=1)
        self.assertEqual(self.status()["thread_id"], THREAD)
        self.pair("turn", "continue", code=1)

    def test_surviving_worker_blocks_replay(self):
        self.init()
        state = self.status()
        path = Path(state["folder"]) / "state.json"
        saved = json.loads(path.read_text())
        saved.update(phase="running", worker_pid=os.getpid(), thread_id=THREAD, turn="start")
        path.write_text(json.dumps(saved))
        result = self.pair("turn", "continue", code=1)
        self.assertIn("still running", result.stderr)
        self.assertFalse((self.base / "call").exists())

    def test_dirty_start_and_duplicate_task(self):
        (self.repo / "pending").write_text("mine")
        self.init(code=1)
        self.git("stash", "push", "-qu")
        self.init()
        self.pair("turn", "start")
        self.init(code=1)
        self.assertEqual(self.status()["thread_id"], THREAD)

    def test_fast_skips_review(self):
        self.init("fast")
        self.pair("turn", "start")
        self.git("commit", "--allow-empty", "-qm", "fast")
        self.pair("checkpoint")
        self.pair("turn", "review", code=1)
        self.pair("finish")
        self.assertEqual(self.status()["phase"], "done")

    def test_branch_and_head_drift(self):
        self.init()
        self.git("switch", "-q", "main")
        self.pair("status", code=1)
        self.git("switch", "-q", "feature")
        self.git("commit", "--allow-empty", "-qm", "unexpected")
        self.pair("turn", "start", code=1)
        self.pair("checkpoint", code=1)

    def test_blocked_and_round_caps(self):
        self.init()
        self.pair("turn", "start", mode="blocked")
        self.pair("turn", "gate", code=1)
        self.pair("turn", "continue")
        self.pair("turn", "gate", mode="blocked")
        self.assertEqual(self.status()["gate"], 0)
        self.pair("turn", "continue")
        self.pair("turn", "gate")
        self.pair("turn", "gate", code=1)
        for i in range(3):
            self.git("commit", "--allow-empty", "-qm", str(i))
            self.pair("checkpoint")
            self.pair("turn", "review", code=1 if i == 2 else 0)
        self.assertEqual(self.status()["review"], 2)
        self.pair("finish")
        self.assertEqual(self.status()["phase"], "done")
        self.pair("turn", "start", code=1)

    def test_strict_preserves_user_state_and_uses_original_base(self):
        self.init("strict")
        self.pair("turn", "start")
        (self.repo / "lib.py").write_text("answer = 2\n")
        self.git("commit", "-qam", "implementation")
        self.pair("checkpoint")
        self.pair("turn", "review")
        (self.repo / "lib.py").write_text("user edit")
        self.git("stash", "push", "-qm", "unrelated")
        (self.repo / "new.py").write_text("untracked implementation")
        (self.repo / "test.py").write_text(
            'from lib import answer\nfrom pathlib import Path\n'
            'assert Path("new.py").exists() == (answer == 2)\nassert answer == 2, "expected two"\n')
        self.git("add", "test.py")
        (self.repo / "test2.py").write_text("untracked test")
        def snapshot():
            return (self.git("stash", "list"), self.git("worktree", "list"),
                    self.git("status", "--porcelain"), self.git("diff", "--cached"))
        before = snapshot()
        check = self.pair("strict", "--test", "test.py", "--test", "test2.py", "--",
                          sys.executable, "-B", "test.py", code=1)
        self.assertIn("AssertionError: expected two", check.stderr)
        subprocess.run([sys.executable, "-B", "test.py"], cwd=self.repo, check=True)
        self.pair("strict", "--test", "../plan", "--", "true", code=1)
        self.assertEqual(snapshot(), before)
        self.assertEqual((self.repo / "new.py").read_text(), "untracked implementation")

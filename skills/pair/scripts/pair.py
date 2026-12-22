"""Local checkpoints and a thread-bound Codex bridge for /pair (macOS/Linux)."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

from gates import validate

SCHEMA = Path(__file__).resolve().with_name("report.schema.json")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def location():
    root = Path(git("rev-parse", "--show-toplevel")).resolve()
    os.chdir(root)
    branch = git("symbolic-ref", "--short", "HEAD")
    home = os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state"
    key = hashlib.sha256(os.fsencode(root) + b"\0" + os.fsencode(branch)).hexdigest()
    folder = (Path(home) / "claude-codex-pair" / key).resolve()
    if root == folder or root in folder.parents:
        raise ValueError("choose a state directory outside the repository")
    return root, branch, folder


def initialize(args, root, branch, folder):
    head = git("rev-parse", "HEAD")
    if (args.base == branch or head != args.base_sha
            or git("rev-parse", "--verify", "refs/heads/" + args.base) != head):
        raise ValueError("start on a new feature branch at the base tip")
    binary = shutil.which(args.codex)
    if not binary:
        raise ValueError("Codex executable missing")
    plan = Path(args.handoff).read_text(encoding="utf-8")
    if not plan.strip():
        raise ValueError("empty handoff")
    baseline = validate(json.loads(Path(args.baseline).read_text(encoding="utf-8")))
    if git("status", "--porcelain"):
        raise ValueError("start with a clean worktree")
    state = dict(root=str(root), branch=branch, base=args.base, base_sha=head, head=head,
                 profile=args.profile, phase="planned", thread_id=None, codex=os.path.abspath(binary),
                 gate=0, review=0, errors=0, attempt=0, commits=[],
                 caches=[str(Path(p).resolve()) for p in args.add_dir])
    if folder.exists():
        raise ValueError("existing task; inspect /pair status before reusing this branch")
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "handoff.md").write_text(plan, encoding="utf-8")
    (folder / "lock").touch()
    save(folder / "baseline.json", baseline)
    save(folder / "state.json", state)
    print(folder)


def validate_report(report):
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or set(report) != set(schema["required"]):
        raise ValueError("incomplete Codex report")
    for name, spec in schema["properties"].items():
        value = report[name]
        if spec["type"] == "array":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError("invalid report list: " + name)
        elif not isinstance(value, str) or value not in spec.get("enum", [value]):
            raise ValueError("invalid report field: " + name)
    if not report["summary"].strip() or (report["status"] == "blocked") != bool(report["blockers"]):
        raise ValueError("missing summary or inconsistent blockers")


def run_codex(args, state, path):
    kind = args.kind
    phase = state["phase"]
    if state["errors"] >= 2:
        raise ValueError("two consecutive Codex errors; stop for human review")
    if kind == "start":
        if phase != "planned" or state["thread_id"]:
            raise ValueError("task already started")
        prompt = path.with_name("handoff.md").read_text(encoding="utf-8")
    else:
        if not state["thread_id"]:
            raise ValueError("no saved thread; never guess a session")
        allowed = {"gate": ("gates",), "review": ("review",),
                   "continue": ("blocked", "interrupted", "running")}
        if phase not in allowed[kind]:
            raise ValueError(f"cannot run {kind} from {phase}")
        prompt = sys.stdin.read()
        if not prompt.strip():
            raise ValueError("provide feedback on stdin")
    if kind == "continue":
        kind = state["turn"]
    if kind in ("gate", "review") and state[kind] >= 2:
        raise ValueError(f"{kind} repair limit reached")
    cmd = [state["codex"], "exec", "-s", "workspace-write", "-c", "approval_policy=never"]
    for cache in state["caches"]:
        cmd.extend(["--add-dir", cache])
    if state["thread_id"]:
        cmd.extend(["resume", state["thread_id"]])
    state["attempt"] += 1
    output = path.with_name(f"report-{state['attempt']}.json")
    cmd.extend(["--json", "--output-schema", str(SCHEMA), "-o", str(output), "-"])
    prompt += ("\nReturn the requested JSON report. Include exact commands, exit codes and test "
               "counts, evidence per criterion, limitations and any blockers. Use blocked for "
               "a required human decision. Never commit, push or weaken existing tests.\n")
    state.pop("report", None)
    state.update(phase="running", turn=kind)
    save(path, state)
    try:
        with tempfile.TemporaryFile() as data:
            data.write(prompt.encode())
            data.seek(0)
            with subprocess.Popen(cmd, stdin=data, stdout=subprocess.PIPE) as proc:
                try:
                    state["worker_pid"] = proc.pid
                    save(path, state)
                    seen = False
                    for line in proc.stdout:
                        event = json.loads(line)
                        if event["type"] == "thread.started":
                            thread = str(uuid.UUID(event["thread_id"]))
                            if state["thread_id"] and state["thread_id"] != thread:
                                raise ValueError("Codex returned a different thread")
                            state["thread_id"] = thread
                            seen = True
                            save(path, state)
                        elif event["type"] == "turn.failed":
                            raise ValueError(str(event.get("error", "turn failed")))
                    if proc.wait() or not seen:
                        raise ValueError("Codex failed or did not identify the thread")
                except BaseException:
                    proc.kill()
                    raise
        report = json.loads(output.read_text(encoding="utf-8"))
        validate_report(report)
    except BaseException:
        state.pop("worker_pid", None)
        state.update(phase="interrupted", errors=state["errors"] + 1)
        save(path, state)
        raise
    state.pop("worker_pid", None)
    if report["status"] == "ready" and kind in ("gate", "review"):
        state[kind] += 1
    state.update(phase="gates" if report["status"] == "ready" else "blocked",
                 report=output.name, errors=0)
    save(path, state)
    print(json.dumps(report, indent=2))


def strict_check(args, state):
    if state["profile"] != "strict" or state["phase"] != "gates":
        raise ValueError("strict checks require a strict task at gates")
    if not args.command or args.command[0] != "--" or len(args.command) < 2:
        raise ValueError("provide -- followed by the test command")
    files = [Path(name) for name in args.test]
    for src in files:
        if (src.is_absolute() or ".." in src.parts or ".git" in src.parts
                or not src.is_file() or src.resolve() != Path.cwd() / src):
            raise ValueError(f"unsafe or missing test file: {src}")
    if args.timeout <= 0:
        raise ValueError("timeout must be positive")
    with tempfile.TemporaryDirectory(prefix="pair-red-") as tmp:
        tree = Path(tmp) / "base"
        git("worktree", "add", "--quiet", "--detach", str(tree), state["base_sha"])
        try:
            for src in files:
                dest = tree / src
                if dest.resolve() != tree.resolve() / src or dest.is_dir():
                    raise ValueError(f"unsafe test destination: {src}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
            result = subprocess.run(args.command[1:], cwd=tree, timeout=args.timeout)
            print(f"Baseline test exit: {result.returncode}", file=sys.stderr)
            return result.returncode
        finally:
            git("worktree", "remove", "--force", str(tree))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init")
    init.add_argument("--profile", choices=["fast", "standard", "strict"], required=True)
    for key in ("base", "base-sha", "handoff", "baseline"):
        init.add_argument("--" + key, required=True)
    init.add_argument("--codex", default="codex")
    turn = commands.add_parser("turn")
    turn.add_argument("kind", choices=["start", "gate", "review", "continue"])
    init.add_argument("--add-dir", action="append", default=[])
    strict = commands.add_parser("strict")
    strict.add_argument("--test", action="append", required=True)
    strict.add_argument("--timeout", type=int, default=300)
    strict.add_argument("command", nargs=argparse.REMAINDER)
    for name in ("status", "checkpoint", "finish", "retry"):
        commands.add_parser(name)
    args = parser.parse_args()
    os.umask(0o077)
    root, branch, folder = location()
    if args.action == "init":
        return initialize(args, root, branch, folder)
    path = folder / "state.json"
    if not path.is_file():
        raise ValueError(f"no saved task for {root} on {branch}")
    with folder.joinpath("lock").open("r") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads(path.read_text(encoding="utf-8"))
        head = git("rev-parse", "HEAD")
        if state["root"] != str(root) or state["branch"] != branch:
            raise ValueError("wrong task location")
        if args.action == "status":
            print(json.dumps(dict(state, folder=str(folder), current_head=head), indent=2))
            return
        # Codex can spawn long-lived helpers. Keep the lock in this process only.
        if state.get("worker_pid"):
            try:
                os.kill(state["worker_pid"], 0)
            except ProcessLookupError:
                state.pop("worker_pid")
            else:
                raise ValueError("previous Codex worker is still running")
        if args.action == "checkpoint":
            if state["phase"] != "gates" or git("show", "-s", "--format=%P", head) != state["head"]:
                raise ValueError("expected one reviewed checkpoint commit after gates")
            state["commits"].append(head)
            state.update(head=head, phase="finish" if state["profile"] == "fast" else "review")
        elif head != state["head"]:
            raise ValueError("HEAD drifted; inspect history before continuing")
        elif args.action == "turn":
            return run_codex(args, state, path)
        elif args.action == "strict":
            return strict_check(args, state)
        elif args.action == "retry":
            if state["phase"] not in ("interrupted", "running") or state["thread_id"] or state["errors"] >= 2:
                raise ValueError("only retry a failed launch without a thread")
            state["phase"] = "planned"
        elif args.action == "finish":
            if state["phase"] not in ("review", "finish") or git("status", "--porcelain"):
                raise ValueError("finish requires a clean, committed checkpoint")
            state["phase"] = "done"
        save(path, state)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(f"pair: {exc}")

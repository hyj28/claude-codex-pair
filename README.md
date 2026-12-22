# claude-codex-pair

<p align="center">
  <img src="docs/assets/pair-hero.svg" alt="claude-codex-pair — Two agents, separate contexts, deterministic gates" width="100%">
</p>

<p align="center">
  <a href="https://github.com/hyj28/claude-codex-pair/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/hyj28/claude-codex-pair/ci.yml?branch=main&amp;style=flat-square&amp;label=CI"></a>
  <a href="https://github.com/hyj28/claude-codex-pair/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/hyj28/claude-codex-pair?display_name=tag&amp;sort=semver&amp;style=flat-square&amp;color=a855f7"></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/github/license/hyj28/claude-codex-pair?style=flat-square&amp;color=22c55e"></a>
  <a href="https://www.gnu.org/software/bash/"><img alt="Bash" src="https://img.shields.io/badge/Bash-skill%20installer-293137?style=flat-square&amp;logo=gnubash&amp;logoColor=white"></a>
  <a href="https://github.com/hyj28/claude-codex-pair/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/hyj28/claude-codex-pair?style=flat-square&amp;logo=github&amp;color=f59e0b"></a>
</p>

<p align="center">
  <strong>Claude Code plans and reviews. Codex implements. Git is automated. You decide what merges.</strong>
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="WORKFLOW.md">Design doc</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="https://github.com/hyj28/claude-codex-pair/releases">Releases</a>
</p>

---

A lightweight, **opt-in** dual-agent development workflow for [Claude Code](https://claude.com/claude-code) + [Codex CLI](https://github.com/openai/codex).

| Claude Code | Deterministic gates | Codex |
|:--|:--|:--|
| Clarifies intent, writes the handoff, reviews in fresh context | Format, lint, typecheck, test integrity, and real run scenarios | Implements headlessly in an explicitly pinned workspace sandbox |

> [!NOTE]
> This is not a resident framework and it never auto-activates. Installing it changes
> nothing about normal Claude Code or Codex usage; the workflow exists only when you type
> `/pair` or `/pair-review`.

## Why pair them?

- **Context isolation:** the implementer never shares a conversation with the fresh,
  read-only reviewer.
- **Evidence over claims:** exit codes, test counts, test-diff integrity, and runtime
  scenarios decide whether a checkpoint is green.
- **Bounded autonomy:** fix and review loops stop after two rounds instead of spinning.
- **Human ownership:** the workflow can branch and commit, but merging, pushing, migrations,
  destructive changes, auth, payments, and breaking APIs stop with you.

## Quick start

Requires macOS or Linux, Git, Python 3.9+ (standard library), Claude Code and a Codex CLI supporting `exec` and `exec resume` with `--json`, `--output-schema` and `-o`.

```bash
git clone https://github.com/hyj28/claude-codex-pair.git
cd claude-codex-pair
./install.sh
```

Then open Claude Code in any project:

```text
/pair Add CSV export with tests at the CLI boundary
/pair strict Add role-based access control
/pair-review codex base main
```

To inspect or resume a task, return to its branch in the same checkout and run
`/pair status` or `/pair resume`. Recovery starts after the approved handoff and baseline
are saved. See
[WORKFLOW.md](WORKFLOW.md) for the complete design and safety boundaries.

## How it works

```
you: /pair <task>
 │
 ▼
Claude Code — clarifies (only if ambiguous), writes a short handoff:
              goal + constraints + acceptance criteria. No implementation details.
 │
 ▼
git checkout -b <slug>
 │
 ▼
Codex implements headlessly:
              pair.py turn start → sandboxed Codex → saved thread ID + JSON report
 │
 ▼
Deterministic quality gates:  format → lint → typecheck → test
              compare exit codes and failure identities with baseline
              + test count vs. the pre-handoff baseline (a suite that
                collected nothing also exits 0)
              + test-diff integrity (deleted assertions, new mocks,
                tautological expectations = red gate)
              + it actually runs: a fresh subagent that never saw the diff
                drives the program through the scenarios agreed before the
                handoff — or records why there was nothing to run
 │  fail → pair.py turn gate on saved thread  (max 2 rounds)
 ▼
gates allow commit → commit the implementation
 │
 ▼
Fresh-context, read-only Claude subagent reviews the diff
 │  (judges the tests too — a tautological or mocked-out test is a defect)
 │  findings → pair.py turn review on saved thread     (max 2 rounds)
 │  each round: gates allow commit → commit
 ▼
Report to you: commits, diffstat, gate results, review outcome.
Merge / push / PR: always your call.
```

Key mechanics:

- **No manual context shuttling** — the handoff goes to Codex via stdin; fix rounds resume the recorded thread ID. The JSON report is independently checked against the diff and actual command output.
- **Implementer/reviewer isolation** — the reviewer is a fresh subagent with read-only tools; it shares no conversation history with the planner and cannot "helpfully" edit code.
- **The gate proves more than "green"** — a passing suite only shows nothing already-working broke. The gate also asserts the test count held against a baseline taken *before* the handoff, and that the diff didn't buy its green by deleting assertions, mocking out the thing under test, or writing expectations that recompute the code's own answer. New behavior with a flat test count is a red gate. The handoff asks for tests at named **seams**, and strict mode runs new tests against the original base in an isolated worktree. Known failures are identified by test and symptom and reported separately. See [gate rules](skills/pair/GATES.md).
- **Somebody actually runs it** — compiling and passing tests still leaves "crashes on launch" unchecked, so a fourth gate starts the program and walks the scenarios written down before any code existed. The driver is a fresh subagent that is deliberately not shown the diff — having read the implementation is what stops you from behaving like a user. It reports a table of command, verbatim output, expected, match/mismatch; "ran it, works" is refused. Nothing to run? The gate resolves to a substitute surface (a throwaway consumer of the named seam) or to *not applicable* with a stated reason — and "the tests cover it" is not one of the reasons.
- **Bounded loops** — fix/review cycles cap at 2 rounds each, then stop and report.
- **A commit per gated step** — Claude Code commits (never Codex) when gates permit committing: one for the implementation, one per review round. The branch keeps a readable trail and is meant to be merged as-is, no squashing or history surgery.
- **Dependencies, tiered** — Codex sets up the project's own environment and installs its declared dependencies (repo-local only, with the package-manager cache dirs granted explicitly). Anything system-level — `brew`, global installs, `sudo`, new runtimes, containers — stops and asks; the sandbox denies it anyway, and approvals are off, so it can't be escalated.
- **Human gates** — merges, migrations, data deletion, auth/payment logic, and breaking API changes always stop and ask, regardless of profile.

## Commands

| Command | When | What runs |
|---|---|---|
| *(nothing)* | Small edits, questions | Normal Claude Code / Codex chat — the workflow doesn't exist until invoked |
| `/pair fast <task>` | Small task, but let Codex do it | One-paragraph instruction → Codex → gates → commit |
| `/pair <task>` | Medium feature (default: standard) | Handoff doc → branch → Codex → gates → commit → read-only review loop |
| `/pair strict <task>` | Risky / complex change | Standard + human plan approval + dual review (Claude subagent **and** `codex exec review`) |
| `/pair status` | Inspect a task | Show the saved phase, commits, repair budget and next action |
| `/pair resume` | Continue after interruption | Check branch and HEAD, inspect partial changes and restore the recorded phase |
| `/pair-review` | Just want a second pair of eyes | Fresh read-only subagent reviews uncommitted changes; add `codex` to also run Codex's native review, `base <branch>` to review a branch diff |

### Local task records

The helper stores handoffs, baselines, reports and progress under
`$XDG_STATE_HOME/claude-codex-pair` (default `~/.local/state/claude-codex-pair`),
keyed by checkout path and branch. These files can contain project information.
Keep secrets out. Completed records remain until you remove them. Use the folder
shown by `/pair status` to archive a completed record before reusing that exact
branch. See [recovery rules](skills/pair/RECOVERY.md).

## Install

The installer copies both skills. Existing skill directories are replaced on reinstall.

```bash
./install.sh          # copies skills/ into ~/.claude/skills/
```

Or manually:

```bash
cp -R skills/pair skills/pair-review ~/.claude/skills/
cp WORKFLOW.md ~/.claude/skills/pair/
```

Then `/pair` and `/pair-review` are available in every project. Installing changes nothing about normal usage — the skills explicitly refuse to auto-activate and only run when you type the command.

## License

[MIT](LICENSE)

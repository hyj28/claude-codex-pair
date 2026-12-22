# Gate evidence

Use identical commands, environment, runner settings and collection scope at
preflight and after each turn. Save baseline observations before implementation.
Write fresh observations to a separate scratch file. The keys are exact commands.

```json
{
  "make lint": {"exit": 0, "count": "n/a", "failures": []},
  "pytest -q": {"exit": 1, "count": 100, "failures": ["tests/test_old.py::test_a | AssertionError | expected 42, got 0"]},
  "build": {"na": "no build target"}
}
```

Use total collected tests, including failures, from the runner. Preserve the raw
count line in the evidence log. Use `null` for unknown count or unavailable exit,
and `"n/a"` only for non-test commands. For failures include every stable test ID
or diagnostic location **and its failure reason**. Ignore only volatile timestamps
and temporary roots. If the list is incomplete or identities cannot be established,
leave it empty and report uncertainty. Never infer an identity from a count.

## 1–2. Command results and test counts

```bash
python3 -B "$S/gates.py" "$TASK/baseline.json" < "$CURRENT"
```

Inspect the per-command JSON. Exit 0 means only PASS or NOT_APPLICABLE, 1 flags
a regression or invalid input, 2 requires investigation of existing or unavailable
checks. A tool error or malformed observation is never a product failure.

| Result | Action |
|---|---|
| PASS | Successful exit and comparable count, including a previously failing command now fixed. |
| REGRESSION | New failure, empty suite or lower count. Diagnose and send task-related defects through the fix loop. |
| PRE_EXISTING | Same nonzero exit with only previously observed signatures and no count loss. Inspect raw logs for new symptoms or hidden collection errors. Record the debt and do not spend a fix round. |
| UNAVAILABLE | Missing evidence, changed scope, ambiguous failure or unknown count. Resolve or explicitly report. Never send the implementer to fix unrelated infrastructure. |
| NOT_APPLICABLE | Same documented reason at both checkpoints. Verify it still holds. |

A previously failing suite can mask a new failure. For PRE_EXISTING, run focused
checks for the changed behavior. Permit a commit only if the remaining failures
are demonstrably unrelated and the focused checks pass. Otherwise pause for a
human decision. Never report the whole suite as passing. An unavailable required
check (including a runtime scenario) blocks automatic commit pending resolution
or explicit acceptance of that gap. An unknown count alone may be replaced by
verified test enumeration with identities, recorded in the evidence log.

## 3. Test integrity

Inspect `git diff <base_sha> -- <test paths>` and read new tests listed by
`git ls-files --others --exclude-standard` before staging. Reject deleted coverage,
loosened assertions, newly skipped cases, internal mocks that bypass the behavior
and expected values recomputed by the same algorithm. New behavior still needs
new tests and a higher count when measurable.

**Strict only**, when tests were added or extended, run affected cases in a
detached temporary worktree at the original base SHA. Explicitly list only the
reviewed test files and test-only fixtures, including new files. Example:

```bash
python3 -B "$S/pair.py" strict --test tests/test_export.py -- python3 -m pytest -q tests/test_export.py
```

Use the project's own runner with paths relative to the temporary tree. Ensure
imports and build outputs resolve there. Do not use an editable installation of
the feature tree. The helper copies the listed files, forwards the command's exit
code and removes its own worktree on normal return, errors and timeouts.
Never stash user changes. For each new case confirm the **intended behavior**
fails on base and passes on the feature tree. A missing dependency, timeout,
unrelated failure, import error or collection error is inconclusive. A new case
that passes without its required implementation must be investigated and fixed.
Record an explicit reason when no new cases apply.

## Fix and commit rules

For a regression, integrity failure or Gate 4 mismatch, write the reproduction,
actual and expected output and required fix to a private feedback file. Preserve
existing tests. Add a regression test for a runtime mismatch. Run
`PAIR turn gate < "$FEEDBACK"` and repeat all gates.
Two completed gate repairs total across the task, separate from two review
repairs. Stop at the cap with the evidence. An interrupted or blocked turn
continues the same attempt.

Commit only after **all** applicable checks, including Gate 4 for standard/strict,
are eligible. Document any explicit exceptions and their scope. Never commit
a regression, an integrity failure or unreviewed user edits.

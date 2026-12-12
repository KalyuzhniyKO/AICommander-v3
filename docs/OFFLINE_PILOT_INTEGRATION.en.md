# Integrated offline pilot

[Русский](OFFLINE_PILOT_INTEGRATION.md) · [Hermes budget checks](HERMES_BUDGET_ACCEPTANCE.en.md)

## Integration order

1. #69 is a standalone specification and can land separately on `main`.
2. #74 includes #68, the #70 → #71 → #72 chain and #73 branching from #71.
   Integrate these once through #74, preserving commit ancestry. Verify all
   five source commits are ancestors of `main` before retiring the source PRs.
3. #75 adds the route checks and operator checklist. Keep the #74 branch until
   you verify or change the #75 base to `main` after #74 lands. Recheck the
   remaining diff, exact SHA and CI on that base.

Each merge requires owner approval. The pilot never merges automatically.

## Reproduce the checks

Install the dependencies in `requirements-ui.txt` and the Playwright Chromium
build with `python -m playwright install chromium`. Run from the repository root.

```bash
python -m pytest -q tests/test_integrated_offline_pilot.py tests/test_live_acceptance.py
python -m pytest -q --ignore=tests/ui
RUN_UI_TESTS=1 python -m pytest -q tests/ui
```

The test creates a task through HTTP, obtains a synthetic Hermes v2 plan and
records an owner decision. It explicitly calls the local handoff with the
approved edits and base SHA. A disposable worktree runs pytest, Django checks
and migration checks. The test reads the evidence via `GET /local-reviews/{run_id}`
and binds a fixture review statement to the requirements, diff and QA report.
A separate test verifies that an unverified route creates no tasks, dispatches,
reservations or approvals.

The server does not start QA automatically. A handoff instance remembers prior
attempts only in memory. The review statement proves artifact identity but
does not authenticate the reviewer. Live inference, Warehouse integration,
publication, merge and deployment remain outside this test.

# Reviewing a test project change

[Русский](INVENTORY_PILOT.md) · [Roadmap](ROADMAP.en.md)

Disabled by default. This pilot accepts one synthetic example and one inventory.py edit. The browser cannot supply shell commands, paths, repositories, credentials or executable code. Use an isolated POSIX installation with synthetic data only. Keep production projects, real tasks and paid API access out of this environment.

## Persistence and accounting

Taskflow migration 4 claims each QA run once in SQLite before worktree creation and stores the bundle ID and manifest SHA-256 afterwards. Interrupted attempts remain claimed. SQLite backups include claims and unresolved counts. Back up the pilot directory separately while stopped and restore it alongside the matching database. Investigate mismatches manually. Never delete a claim to retry.

After a single complete HTTP 200 followed by an SDK failure, the bridge can preserve counters without response text. Reconciliation requires the fixed local OmniRoute Nemotron route, NVIDIA, zero USD, bounded usage, matching operation, context, policy and all three holds. At settlement or recovery the financial state becomes completed with a verified_zero_receipt event. Quota day is preserved. Task status remains separate and may need owner resolution. Timeouts, partial streams, historical unknowns without evidence, other models and nonzero amounts remain blocked. No request is replayed.

## Isolated setup

1. Provide an empty owner-only PILOT_ROOT (0700) and absolute paths for PILOT_PYTHON (direct executable with pytest and Django, no symlinks), PILOT_CODEX (trusted CLI), PILOT_LOGIN (dedicated ChatGPT subscription profile) and PILOT_SCRATCH (private scratch directory). Remove API key variables. Explicitly requesting Codex may consume subscription quota.
2. For publication configure PILOT_REPOSITORY as OWNER/aicommander-inventory-fixture, PILOT_BASE as the reviewed full main SHA, PILOT_GH as an absolute gh path and PILOT_CHECKS as comma-separated exact GitHub Actions job names without extra spaces **before QA**. Use a dedicated public test repository with trusted workflows, no secrets or deployment, and gh access scoped to that repository. Match inventory.py to the baseline in backend/app/localrun/demo.py. Without publication configuration stop at local QA.
3. An administrator provisions PILOT_ROOT/allowed_signers with only the independent reviewer's public key under identity inventory-reviewer. The reviewer retains the private key. Administrators must enforce separation of duties.

## From a Mac over the SSH tunnel

- Create a synthetic Hermes task with the sole acceptance criterion `receive(5, 3) must return 8.` and obtain a positive plan review. Verify the free route, fallback prohibition, ledger, caps and policy expiry before live calls. Stop on uncertainty.
- Check the test project stage and request a Codex proposal. Only the fixed exercise is sent. Inspect the plan, SHA and subtraction-to-addition edit. Use the dedicated approve-and-run-QA action before ordinary plan closure. QA runs pytest, Django check and migration checks.
- The reviewer compares requirements, diff and report in PILOT_ROOT/RUN/fixture/evidence/BUNDLE against the manifest and checks the repository and base in RUN/approval. Only after approval sign an exact local copy with `ssh-keygen -Y sign -f REVIEWER_KEY -n aicommander-review approval`. Return only approval.sig to RUN. Refresh the stage.
- The owner can publish a draft. Only the fixed change and manifest hash are published. The system checks the original file, base and head and reads CI. Refresh CI through completion. Passing checks never authorize merge. Inspect the branch and PR manually after an interruption. Repeat publication is blocked.

Offline testing uses disposable databases and Git with model calls, signature verification and GitHub substituted. Run `python -m pytest -q tests/test_integrated_offline_pilot.py tests/test_hermes_handoff.py tests/test_runtime_spending.py tests/test_hermes_transport.py`. Fedora and actual reviewer authorization require separate acceptance.

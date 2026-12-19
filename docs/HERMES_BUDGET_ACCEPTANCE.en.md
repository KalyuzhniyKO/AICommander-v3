# Budget-aware Hermes acceptance preparation

[Русский](HERMES_BUDGET_ACCEPTANCE.md)

The explicit live_acceptance CLI checks synthetic three/four-role planning chains,
owner approval, credential-free replay in a separate process, and max_steps=1.
At most eight bridge calls; no retries or fallback. Code execution and QA remain false.
The prior uncommitted live-readiness harness was preserved.

RuntimeSpend shares the Taskflow SQLite connection, including after reopening it.
Global/project ceilings and committed costs survive between chains. Unknown cost
stays null; unknown operations stop the harness and retain financial reservations.

Required options: --allow-inference, --workspace (new absolute directory), and
--spend-policy (current verified owner policy). Credentials/config arrive through
stdin JSON, never argv. No working .env is loaded. Fixtures cannot establish live
pricing. Paid routes additionally require an explicitly authorized total
--approved-micro-usd ceiling, default zero; existing scope approval APIs are used.
Before the first dispatch, the CLI checks capacity for all eight reservations at
the verified per-call cost and token caps. Insufficient money, request quota, or
token quota produces a corresponding `acceptance_*` code with zero bridge calls.
Each step rechecks the policy and permission immediately before dispatch.

### Stop conditions

- A paid route with a zero budget returns `paid_approval_required`. An approval
  above any global, project or task ceiling returns `server_ceiling_exceeded`.
- Both `period_seconds` and the remaining policy lifetime must cover eight route
  timeouts. A 60-second timeout requires at least 480 seconds. The respective
  failures are `acceptance_time_limit` and `pricing_evidence_expiring`. Allow
  extra time for process startup and database replay.
- Replacing a valid policy between roles blocks the next dispatch with
  `server_policy_changed`. Revoking an attestation may produce a more specific
  code such as `provider_caps_unknown`.
- After each response, including the eighth, the harness checks the global ledger.
  Reported cost or tokens above the reservation cause `usage_overrun` and exit 1.
  The evidence persists. This check cannot reverse a charge. If cost is absent,
  the reservation remains committed and the actual cost remains unknown.

Before a live run, use `--check-only --spend-policy /absolute/path.json` with the
same stdin JSON and no `--workspace`. It checks local configuration and verified
policy for the planned calls without SDK execution, network requests or persistent
database writes. `live_verified: false` means provider availability, actual
account quota and installed SDK compatibility still need live verification.

Private workspace/DB permissions are 0700/0600. Evidence survives success/failure.
Do not create another DB to bypass unresolved unknown operations. The harness never
resumes or retries them. Temporary bridge profiles are still removed. The operator
must supply/revoke a separate restricted key; this CLI does not manage keys.

Read-only inventory on 4 November 2026: SSH works; Linux 7.0.0-42-generic,
system Python 3.12.3, no reboot-required marker. Clean Hermes checkout
bf0203a794a07aac3ff764972ab9087baa4e4f4e, selected PM Python 3.14.9.
OmniRoute package 3.8.51; user service loaded/active/running/enabled.
Codex absent from SSH PATH and ~/.local/bin, /usr/local/bin, /usr/bin checks;
other installations or subscription status are not established. No updates performed.

The owner has no additional spending budget. No inference was run. A current verified
free-route policy is unavailable, so #14 remains blocked and #15–#17/pilot were not
started. Offline synthetic tests do not prove current SDK/provider live acceptance.

Local validation: 569 backend passed (2 Windows-only skips), separately 37 Chromium passed; compileall, pip check and diff check exit 0. Initial run lacked Playwright and skipped 37 UI tests; the subsequent dedicated run executed all of them.

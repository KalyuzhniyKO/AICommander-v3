# ADR-002: Dot coordinates AICommander development

[Русский](ADR-002-DOT-WORKFLOW.md) · [ADR-001: runtime composition](ADR-001-ORCHESTRATION.en.md)

**Decision, 12 December 2026:** for tasks given to Dot, the owner uses one chat.
Dot owns follow-through and verifies the result. This is an operating workflow,
not a new Dot service or API.

| Role | Responsibility |
| --- | --- |
| Dot | Records acceptance criteria, selects the executor, prevents duplicate runs, checks the diff and QA evidence, and reports to the owner. |
| Codex | Makes the scoped code change in a separate checkout. Returns the diff and tests; does not approve its own change. |
| AICommander on Fedora | Enforces configured limits and permissions, runs approved checks with appropriate isolation, and records evidence tied to the revision and diff. Started local checks do not need an open chat. |
| Owner | Approves scope changes, spending, publication, merges and deployments. |

Hermes and OmniRoute keep their existing roles under [ADR-001](ADR-001-ORCHESTRATION.en.md).
Do not assign Hermes as a second coordinator for a task already managed by Dot.
A separate ChatGPT review is optional. No new provider or paid API is required.

## Operating procedure

1. Dot records the goal, acceptance criteria, allowed repository and files,
   and exact base commit. Check for ongoing work before starting a run.
2. Codex proposes a scoped edit in a separate worktree or with `codex-propose`.
   Dot inspects the diff. A proposal does not apply or execute the change.
3. Verify the base and diff on Fedora. Run approved checks only in validated
   isolation with no production data, secrets or unnecessary network access.
   Do not execute arbitrary proposals on the host before isolation is proven.
   The trusted synthetic example has its own separate `codex-pilot` command.
4. Dot checks commands, exit codes and skips. Return failures to Codex with
   concrete feedback and rerun affected checks. When Fedora is unreachable,
   save the resume point rather than treating a Mac run as Fedora evidence.
5. Report the diff, exact baseline, checks, host, and unresolved blockers in the
   original chat. No automatic PR publication, merge, or deployment.

The local pilot has verified the existing ChatGPT sign-in for Codex, a
single-file proposal and checks on Mac. See the
[pilot instructions](OFFLINE_PILOT_INTEGRATION.md). The new Fedora end-to-end
run and proof of isolation for arbitrary proposals remain acceptance gates.

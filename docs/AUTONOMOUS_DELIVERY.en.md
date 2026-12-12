# AICommander 3.0: from one request to a verified delivery

[Русский](AUTONOMOUS_DELIVERY.md)

**Status:** proposed contract, not a shipped feature. The current main branch has
a web panel, Hermes planning, spending controls, and separate worktree/QA
components. It does not yet join them into one automatic repair and review flow.

## Owner experience

Choose an allowed project, describe the outcome once, and start a bounded run.
The project profile supplies allowed commands, default checks, test configuration,
time, iteration and spending limits. The panel shows the active step, evidence,
and any reason for stopping. Ask the owner only when a missing decision
materially changes the result, risk or authorized scope.

Return a tested commit and evidence in a separate branch. For a new project,
also return startup instructions and the build or archive, if applicable. Publish
a draft PR only when authorized for the repository. Merge and deploy remain
separate owner decisions.

## Tools and provider choices

- **OmniRoute Dashboard:** configure model providers and quotas on a private,
  authenticated connection through SSH or VPN. Do not expose the admin port to
  the public internet. [OmniRoute documentation](https://github.com/cheaper-inference/OmniRoute/blob/main/docs/reference/ENVIRONMENT.md).
- **Open WebUI:** use the existing installation for an ordinary browser chat.
  Configure a separate OpenAI-compatible key and the address reachable from
  the container. Loopback inside Docker is the container, not the host.
  [Open WebUI connection guide](https://docs.openwebui.com/getting-started/quick-start/connect-a-provider/starting-with-openai-compatible/).
- **ChatGPT and Codex:** do not use browser cookies or a scraping bridge.
  OmniRoute documents a distinct Sign in with ChatGPT route for the public
  Responses API starting in v3.8.54. The last checked Zorin install had v3.8.51
  and AICommander uses Chat Completions. Verify authentication and protocol
  compatibility on a test install before considering an upgrade.
  For code execution, prefer [native Codex sign-in with ChatGPT](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan).
  This uses the plan's allowance rather than providing free OpenAI API billing.

Use the existing Hermes director and OmniRoute routing layer. Start acceptance
with one exact, verified model route. Three candidates had zero input/output
rates in OpenRouter's public catalog on 2 December 2026. This does not verify
account quota, upstream billing categories or live compatibility.

| Candidate | Proposed role | Gate before activation |
|---|---|---|
| [ERNIE 5.5 Flash Preview free](https://openrouter.ai/baidu/ernie-5.5-flash-preview%3Afree) | Analyst, architect and planning review | Verify strict JSON schema for every role on the exact OmniRoute route, with no paid substitution. |
| [Nemotron 3.5 Lightning free](https://openrouter.ai/nvidia/nemotron-3.5-lightning%3Afree) | Test log summary or a second text opinion | Strict structured outputs were not advertised. Do not enable on the current bridge until compatibility is established. |
| [Gemma 4 31B free](https://openrouter.ai/google/gemma-4-31b-it%3Afree) | UX review on sanitized screenshots | Verify image input on a separate visual path; current Hermes bridge is text only. |

After acceptance, automatic selection can choose among explicit verified routes,
not an arbitrary `auto` fallback. Never infer zero cost from a model name.
Do not pass proprietary code or production data to a new provider without
approval and a data-handling review.

## Roles and independent gates

| Role | Deliverable |
|---|---|
| Hermes director | Versioned plan, role assignments, current state and remaining budget. |
| Analyst | Expected behavior, assumptions and acceptance cases before implementation. |
| Architect (optional for simple fixes) | Interfaces, migration and rollback risks, plus the check plan. |
| Developer / Codex | A commit and diff in an isolated worktree, including regression tests where appropriate. |
| QA | Actual commands, exit codes, sanitized logs and checks not performed, tied to the candidate SHA. Does not edit implementation. |
| Independent reviewer | Diff verdict on the same SHA and any blocking findings. Does not fix its own findings. |
| Owner | Scope, budget, approval for publication and decisions on merge and deploy. |

Take a baseline before edits. Run focused checks and all required build,
unit, integration and UI checks after each candidate change. Route a confirmed
failure to the developer with evidence, then rerun QA on the new candidate.
When QA passes, independently review the same candidate; blocking comments
restart the QA loop after a fix. For the pilot, cap repairs at three cycles,
with time and spending limits. Stop on repeated failure without progress,
a required check that cannot run, or an unknown external outcome. A restart
must reuse durable state rather than replay an uncertain operation.

Ready for acceptance means required checks and a representative startup
scenario passed on the same SHA, no review blockers remain, and the handoff
is runnable. Skipped required checks never count as success. Report actual
coverage and residual uncertainty; do not promise the absence of all bugs.
If a draft exists, show GitHub CI for its exact head SHA separately.

## Pilot

1. [#14](https://github.com/KalyuzhniyKO/AICommander-v3/issues/14): verify dashboard,
   API and a verified zero-cost route on Zorin, then run bounded synthetic Hermes
   acceptance. Do not alter the live profile or run paid inference without approval.
2. [#15](https://github.com/KalyuzhniyKO/AICommander-v3/issues/15) and
   [#16](https://github.com/KalyuzhniyKO/AICommander-v3/issues/16): connect the
   isolated executor and real QA; prove a repair from red to green with independent
   review. Test limit and recovery behavior separately.
3. [#17](https://github.com/KalyuzhniyKO/AICommander-v3/issues/17): only when
   authorized, create a draft and verify CI on the same commit.

Two separate local synthetic demos returned `qa_failed` (exit 1) and
`awaiting_review` (exit 0). That verifies real command execution and distinct
verdicts, not automatic repair or live Hermes/OmniRoute.

Compare the team and Jarvis read-only on the same test Warehouse commit and
synthetic data: review goods receipt and the log screen, without editing code.
Compare reproducible findings, false positives, evidence, time, cost and owner
interventions. Pick one approved, safe fix for a second run rather than
changing production or sending private Warehouse data to free providers.

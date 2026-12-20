# AICommander 3.0 — dependency-aware roadmap

## December 2026 update

- #76–#79 brought Linux preflight, Hermes transport safeguards and free Nemotron policy renewal. #59 (37a46d2) adds Python 3.15 core and backend CI on Windows and Ubuntu. macOS ARM64 + Chromium remains on 3.14.
- [Inventory pilot](INVENTORY_PILOT.en.md) covers persistent QA, zero-cost receipt recovery, Codex proposals, independent signature checks and draft/CI controls for one synthetic fixture. Planning approval alone does not prove QA.
- Pending on Fedora for #14 and #18 are installed revision, startup, route and ledger checks, UTC renewal and live acceptance. #15–#17, #19 and #28 still need independent operator and repository acceptance. #20–#22 require isolation, recovery, warehouse pilot and installation evidence. Track dependencies in #24.

## Historical snapshots


## Verified update — 4 November 2026

PR #62 connects [runtime spending controls](RUNTIME_SPENDING.en.md) to current inference paths (default deny, scoped reservations and owner approvals). PR #63 provides a manual ChatGPT handoff. Merged PR #64 enables [Hermes owner planning controls](HERMES_OWNER_CONTROLS.en.md), gated by capabilities and budget configuration. Saved-plan approval keeps `code_executed=false` and `qa_verified=false`. These changes were verified by 11 successful CI jobs at PR #64 head `0d36b3359488d901c22d5377222a620cb041cbba`; they do not establish live Zorin/provider acceptance. Next: final Hermes live acceptance, Codex/executor → QA → independent code Reviewer → draft PR, then an isolated warehouse pilot.

[Русская версия](ROADMAP.md) · [Current implementation](IMPLEMENTATION.en.md) · [Historical audit](AUDIT_2026-10-15.md)

## Archived `main` status — 4 November 2026

- **#10–#13 closed:** authorized OmniRoute/Hermes live transport/inventory checks were completed after [PR #41](https://github.com/KalyuzhniyKO/AICommander-v3/pull/41).
- **#14 open:** Hermes taskflow v2 provides real planning and role handoffs. Final complete live acceptance still blocked by provider quota.
- **#15/#16 open:** [PR #52](https://github.com/KalyuzhniyKO/AICommander-v3/pull/52) merged a *standalone offline* trusted worktree → real pytest/Django checks → review-bundle path. No Codex CLI/taskflow wiring or independent Reviewer.
- **#17 open:** read-only GitHub exact-head CI status; no draft PR publication.
- **#18 open:** PR #62 connects default-deny runtime budgets and scoped reservations to current inference paths; live tariff/usage/cap acceptance remains pending.
- **#19 open:** [PR #54](https://github.com/KalyuzhniyKO/AICommander-v3/pull/54) merged aligned controls, saved-state traffic lights and diagnostics plus RU/EN fix; [PR #56](https://github.com/KalyuzhniyKO/AICommander-v3/pull/56) merged an optional read-only saved QA/Git diff viewer, separate from taskflow. No end-to-end command from the panel.
- **#20 open:** app-layer security work complete in part; OS/network sandbox pending.
- **#21/#22 open:** isolated warehouse pilot, Zorin deployment and restore acceptance pending; a standalone SQLite backup module exists.
- [PR #55](https://github.com/KalyuzhniyKO/AICommander-v3/pull/55) extended CI to Python 3.14, including macOS ARM64 + Chromium. Default branch is `main`; v2 is preserved in `v2-legacy`.

**Next integration path:** Hermes → safe executor/Codex → QA → independent Reviewer → GitHub draft PR/CI → explicit owner decision. Do not claim production changes or automatic merge.

The stage table below preserves the **historical** task/model recommendations; specific old model names and access are not guaranteed. Independent offline work can be parallelized; real integration must honor dependencies.

## Historical parent-task plan

| Stage | GitHub issue | Scope | Suggested Codex model | Reasoning effort |
|---|---|---|---|---|
| 00 | [#10](https://github.com/KalyuzhniyKO/AICommander-v3/issues/10) | Проверка основы и CI | GPT-6.1 Sol | Medium |
| 01 | [#11](https://github.com/KalyuzhniyKO/AICommander-v3/issues/11) | Проверка Hermes и OmniRouter (read-only) | GPT-6.1 Sol | Medium |
| 02 | [#12](https://github.com/KalyuzhniyKO/AICommander-v3/issues/12) | Анализ OSS и лицензий | GPT-6.1 Sol | High |
| 03 | [#13](https://github.com/KalyuzhniyKO/AICommander-v3/issues/13) | Адаптер OmniRouter | GPT-6.1 Sol | High |
| 04 | [#14](https://github.com/KalyuzhniyKO/AICommander-v3/issues/14) | Директор и межролевой workflow | GPT-6 Astra | High |
| 05 | [#15](https://github.com/KalyuzhniyKO/AICommander-v3/issues/15) | Изолированный Codex executor | GPT-6 Astra | High |
| 06 | [#16](https://github.com/KalyuzhniyKO/AICommander-v3/issues/16) | QA и независимый Reviewer | GPT-6.1 Sol | High |
| 07 | [#17](https://github.com/KalyuzhniyKO/AICommander-v3/issues/17) | GitHub PR и CI | GPT-6.1 Sol | Medium |
| 08 | [#18](https://github.com/KalyuzhniyKO/AICommander-v3/issues/18) | Free-first, лимиты и эскалация | GPT-6.1 Sol | Medium |
| 09 | [#19](https://github.com/KalyuzhniyKO/AICommander-v3/issues/19) | Панель для MacBook | GPT-6.1 Sol | Medium |
| 10 | [#20](https://github.com/KalyuzhniyKO/AICommander-v3/issues/20) | Безопасность и восстановление | GPT-6 Astra | High |
| 11 | [#21](https://github.com/KalyuzhniyKO/AICommander-v3/issues/21) | Сквозной пилот warehouse_config | GPT-6 Astra | High |
| 12 | [#22](https://github.com/KalyuzhniyKO/AICommander-v3/issues/22) | Документация, развёртывание, бэкапы | GPT-6.1 Sol | Medium |
| MIG | [#23](https://github.com/KalyuzhniyKO/AICommander-v3/issues/23) | Repository rename — completed | — | — |

Independent tasks may run in parallel, but real integration stages must respect dependency checks and human merge/deploy approval. The repository rename (#23) is complete; there is no remaining standalone-repo migration.

## Authorized live follow-up (#13)

[PR #41](https://github.com/KalyuzhniyKO/AICommander-v3/pull/41) supersedes earlier
inventory deferral: bounded authorized inventory/text inference, Hermes streaming
and one delegated child route are verified. The app's manual legacy round used
OmniRoute with temporary SQLite. [Evidence](qa-issue-13-live.json). The conservative
no-new-framework ADR is accepted. PR #41 has merged and #11–#13 are closed; #14 still owns real Director/external effects in taskflow. Reboot
recovery, arbitrary tools and all provider/fallback routes are not claimed.


Offline preparation for #16 (2026-10-17): [QA runner](QA_RUNNER.en.md) executes
real pytest/Django checks against trusted disposable fixtures and binds reports
to code/diff evidence. Independent Reviewer, OS sandbox and runtime integration
remain pending; full #16 stays open.

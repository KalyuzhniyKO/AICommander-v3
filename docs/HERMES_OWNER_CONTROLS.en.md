# Hermes owner controls — #19

[Русский](HERMES_OWNER_CONTROLS.md)

## Returning a plan for changes

In Hermes mode open the latest run for the task. In **Owner decision**, describe what must change and how to verify it. Select **Reject and revise**. For an older refusal saved without an explanation, add the missing reason first. Include only information authorized for the planning model.

The service saves the rejection before checking the route. With verified free pricing, usage and quota the panel starts a new run. The analyst and developer receive the previous plan, findings and rejection reason. The reviewer checks the revised plan against the feedback. Later reviewer revisions carry the latest owner feedback. A pause preserves this feedback alongside the current status. If the model is unavailable, reopen the saved refusal and request revision once the free route recovers.

**After a connection loss**, retry an uncertain owner request with the existing retry button. After a confirmed decision, **Retry sync** only rereads state. The panel can then start a revision if the exact rejected snapshot is still current. Reloading alone never triggers inference. After a conflict between tabs, check the selected plan number and content before deciding.

SQLite serializes new plan creation and owner decisions. If a child commits first, a new decision on the parent returns HTTP 409 with `superseded_plan`. If the decision commits first, the changed parent version blocks creation from its old snapshot. Replaying the exact saved decision returns the stored response. Earlier plans remain readable. Reviewer approval leaves the owner decision pending.

A manual Hermes model step now waits up to 120 seconds, matching auto-plan. Other manual commands keep the 15-second timeout. If a response is lost, check saved operations and reuse the same command key.

The panel now manages existing Hermes v2 **planning** after runtime spending gates:
new run, optional Architect/step limit, start/resume, an explicit model step,
pause/cancel and saved-plan approval/rejection. No second Director or code executor.

Capabilities must declare `owner_controls_version=1` and
`runtime_budget_guarded=true`; history/operation reads must succeed. Older or
unavailable metadata never enables new actions. New model steps require configured
Hermes, not an assumed live quota. Offline saved-plan decisions and cancellation
remain available without SDK execution. Unknown capabilities preserve cancellation
of a known run. Pending/unknown operations or failed operation reads block dispatch.

Creation/start/resume/pause are lifecycle changes, not model calls. Next step is
explicit and passes the backend global/project/task budget gate before transport.
Default settings deny dispatch with a visible reason. Architect is explicitly
selected for a new plan and adds a step. Approving a plan establishes planning
acceptance only, not code/QA/independent review, spending authority or merge/deploy.
New owner decisions apply only to the latest Hermes plan for a task; older versions remain in history. A replay of a recorded decision with the same key remains valid and does not change a newer run.
Cancellation is final and does not refund unknown or spent costs.

Existing Basic/CSRF/version/idempotency controls remain. A lost model-step response
replays the exact request/key and cannot cause another inference or reservation.
Conflicts/unknown outcomes refresh metadata and stop further model actions. Mock v1
is preserved.

Five new Chromium tests exercise actual local HTTP/SQLite/budget code with synthetic
SDK RPC and a verified-zero fixture policy: planning/Architect/pause/resume, offline
saved-plan approval, default deny/no RPC, lost response/one inference, missing
capabilities/cancel and unknown-operation barriers. Code/QA flags stay false.
This is not live Zorin, device or code-review acceptance. A public documentation
check does not establish gateway pricing/caps. No working spending policy or live
models were enabled. Full code/QA/reviewer/PR integration remains dependent work.

## Auto-plan and revisions

Select Hermes, create a run and choose **Auto-plan (free only)**. Keep the tab open. The initial plan uses an analyst, a plan author and a reviewer. Selecting an architect adds one call. By default the panel stops after the review.

1. Select **Revise after review** before starting to opt in. For a saved `revise` verdict, select the latest run and choose **Revise and review**.
2. Each revision is a separate run. The analyst and author receive the prior document and findings as data. The reviewer receives the new requirements and plan without the previous verdict. Each pass uses three calls and omits the optional architect.
3. One panel invocation allows up to three revisions, at most nine additional calls. The panel stops on `approve`, the third `revise`, an error or insufficient quota. Stop prevents the next step. An in-flight request can still finish. Closing the tab ends browser orchestration. After stopping, use **Next step** to continue a saved revision. The server restores the parent review binding and keeps free-only checks active.
4. Inspect the latest document and review. The reviewer leaves `owner_decision=pending`. Only the owner accepts or rejects the plan. This loop does not run code, QA, publication or deployment.

Revisions require the [dedicated Nemotron Free profile](NEMOTRON_FREE.en.md). Each pass checks capacity for three requests, token budgets in all three scopes, outstanding holds, gateway history, policy validity and provider metadata. Capacity can change between steps. Normal spend controls still run before each dispatch. Uncertain delivery, nonzero charges or missing USD evidence stop the loop. Inspect the ledger before starting again and preserve its history.

### Contract and offline verification

The panel requires `free_auto_planning_version=1` and existing owner protections. `POST /taskflow/v2/runs/{id}/revise` accepts only `expected_version` for the latest run with a revision request. It creates a child without invoking a model. `POST /taskflow/v2/runs/{id}/auto-command` accepts `start` and `step` with a version and idempotency key. The revision count is per panel invocation. The server independently checks each step, parent review binding and spending.

Run `python -m pytest -q tests/test_revision.py tests/test_nemotron_free.py` offline. On POSIX with Chromium installed, run `RUN_UI_TESTS=1 python -m pytest -q tests/ui/test_hermes_owner_controls.py`. Tests use temporary databases and synthetic transport.

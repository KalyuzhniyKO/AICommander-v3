"""Local bridge evidence only. No operator, HTTP or model-text receipt input."""

import json

from ..nemotron.profile import BASE, PUBLIC
from .ledger import _dump
from .models import Outcome, Usage
from .runtime_policy import RuntimePolicy


def settlement(runtime, row, evidence):
    try:
        policy = RuntimePolicy.model_validate_json(row["policy_json"])
        (route,) = policy.routes
        oid = row["id"]
        expected = [
            [scope, f"{oid}.{n}"]
            for n, scope in enumerate(runtime.scopes(row["task_id"], row["project_id"]))
        ]
        if (
            len(expected) != 3
            or json.loads(row["reservations_json"]) != expected
            or row["origin"] != "hermes"
            or row["provider"] != route.provider
            or route.provider != "omniroute"
            or row["model_id"] != PUBLIC
            or route.model_id != PUBLIC
            or route.base_url != BASE
            or not (
                route.fixed_route_verified
                and route.billing_categories_verified
                and route.provider_caps_verified
                and route.tariff
            )
            or any(policy.ceiling(s) for s in ("global", "task", "project"))
            or route.tariff.quote(route.max_input_tokens, route.max_output_tokens)
            or route.reported_cost_unit != "usd"
            or policy.fingerprint != row["policy_hash"]
            or evidence["bridge_v1"] != [oid, row["context_sha256"], policy.fingerprint]
        ):
            return None
        usage = evidence["usage"]
        i, o = usage["prompt_tokens"], usage["completion_tokens"]
        if (
            type(usage["cost"]) is not int
            or usage["cost"] != 0
            or type(i) is not int
            or type(o) is not int
            or not 0 < i <= route.max_input_tokens
            or not 0 <= o <= route.max_output_tokens
        ):
            return None
        return Outcome(
            kind="completed",
            http_status=200,
            usage=Usage(input_tokens=i, output_tokens=o, cost_micro_usd=0),
        )
    except (TypeError, ValueError, KeyError):
        return None


def remember(runtime, oid, binding, usage):
    with runtime.ledger._transaction():
        row = runtime.permission(oid)
        evidence = dict(
            bridge_v1=[oid, binding, row["policy_hash"]],
            usage=usage,
            reported_cost_unit="usd",
            credit_micro_usd=None,
        )
        if row["state"] == "dispatched" and settlement(runtime, row, evidence):
            runtime.conn.execute(
                "UPDATE spend_permissions SET usage_evidence_json=? "
                "WHERE id=? AND usage_evidence_json IS NULL",
                (json.dumps(evidence), oid),
            )


def reconcile(runtime, row):
    if not row["usage_evidence_json"]:
        return
    try:
        evidence = json.loads(row["usage_evidence_json"])
    except ValueError:
        return
    outcome = settlement(runtime, row, evidence)
    if not outcome:
        return
    reservations = json.loads(row["reservations_json"])
    for scope, rid in reservations:
        child = runtime.conn.execute(
            "SELECT * FROM budget_requests WHERE operation_id=?", (rid,)
        ).fetchone()
        if (
            not child
            or child["account_id"] != scope
            or child["state"] != "unknown"
            or child["estimated_micro_usd"] != 0
            or json.loads(child["outcome_json"]) != Outcome(kind="unknown").model_dump()
        ):
            return
    # Preserve quota day, counters and cooldown. Only change the outcome.
    for _, rid in reservations:
        runtime.conn.execute(
            "UPDATE budget_requests SET state='completed',outcome_json=? WHERE operation_id=?",
            (_dump(outcome), rid),
        )
    runtime.conn.execute(
        "UPDATE spend_permissions SET state='completed' WHERE id=?", (row["id"],)
    )
    runtime.event(
        row["task_id"],
        row["provider"],
        row["model_id"],
        "verified_zero_receipt",
        row["id"],
    )

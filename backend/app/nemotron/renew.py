"""Linux user timer. Metadata by default, explicit opt-in for free evidence checks."""

import contextlib
import json
import os
import sqlite3
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from ..budgets.runtime import RuntimeSpend
from ..config import Settings
from ..providers.omniroute import OmniRouteConfig
from ..taskflow.hermes import HermesDirector
from ..taskflow.hermes_config import HermesConfig
from ..taskflow.live_acceptance import check_configuration
from . import guard
from .profile import (
    BASE,
    DAY,
    HOME,
    POL,
    PUBLIC,
    REFERENCE,
    C,
    D,
    check,
    pinned_template,
    private,
    provider,
)

DB = HOME / ".local/state/aicommander/app.db"


def settings(path):
    # Only the dedicated zero-cost installation may opt in.
    check(os.getenv("AICOMMANDER_NEMOTRON_DAILY") == "1")
    check((D / "enabled").is_file())
    provider()
    for unit in ("omniroute-nemotron", "hermes-nemotron-guard"):
        subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit], check=True, timeout=5)
    env = dict(
        x.split("=", 1)
        for x in private(C / "panel.env").splitlines()
        if "=" in x and not x.startswith("#")
    )
    key = private(D / "hermes.key")
    required = dict(
        HERMES_ENABLED="true",
        OMNIROUTE_ENABLED="true",
        HERMES_MODEL=PUBLIC,
        OMNIROUTE_BASE_URL=BASE,
        OPENROUTER_API_KEY="",
        SPEND_POLICY_FILE=str(POL),
        MAX_MODEL_RETRIES="1",
        OMNIROUTE_MAX_GET_ATTEMPTS="1",
        OMNIROUTE_API_KEY=key,
        HERMES_MAX_OUTPUT_TOKENS="2048",
        HERMES_TIMEOUT_SECONDS="90",
    )
    check(all(env.get(k) == v for k, v in required.items()))
    src = Path(env["HERMES_SOURCE"])
    check(
        src.is_absolute()
        and json.loads((src / "install-stamp.json").read_text())["commit"]
        == env["HERMES_EXPECTED_COMMIT"]
    )
    profile = HOME / ".hermes/profiles/nemotron"
    cfg = json.loads(private(profile / "config.yaml"))
    check(
        cfg["model"]["default"] == PUBLIC
        and cfg["model"]["base_url"] == BASE + "/v1"
        and cfg["model"]["provider"] == "custom"
        and cfg["fallback_providers"] == []
        and cfg["delegation"]["fallback_providers"] == []
    )
    check(
        dict(l.split("=", 1) for l in private(profile / ".env").splitlines() if "=" in l)[
            "HERMES_NEMOTRON_KEY"
        ]
        == key
    )
    return Settings(
        spend_policy_file=str(path),
        hermes=HermesConfig(
            enabled=True,
            python=env["HERMES_PYTHON"],
            source=str(src),
            expected_commit=env["HERMES_EXPECTED_COMMIT"],
            model=PUBLIC,
            max_output_tokens=2048,
        ),
        omniroute=OmniRouteConfig(enabled=True, base_url=BASE, api_key=key, max_get_attempts=1),
    )


def renew_accounts(db, policy, clock=None, *, validate_only=False):
    db.row_factory = sqlite3.Row
    runtime = RuntimeSpend(db, Settings(spend_policy_file=str(policy)), clock_ms=clock)
    with runtime.ledger._transaction():
        p = runtime.policy()
        check(len(p.routes) == 1 and all(p.ceiling(x) == 0 for x in ("global", "project", "task")))
        r = p.routes[0]
        check(
            r.reference == REFERENCE
            and r.base_url == BASE
            and r.tariff
            and r.tariff.quote(r.max_input_tokens, r.max_output_tokens) == 0
        )
        check(r.fixed_route_verified and r.provider_caps_verified and r.billing_categories_verified)
        check(
            not db.execute(
                "select 1 from spend_permissions where state in ('unknown','reserved','dispatched')"
            ).fetchone()
        )
        check(not db.execute("select 1 from budget_accounts where overrun!=0").fetchone())
        changed = 0
        for a in db.execute("select id,revision from spend_scopes").fetchall():
            name = a["id"]
            old = runtime.ledger.report(name)
            _, prior = runtime.ledger._account(db, name)
            check(
                all(
                    rt.model_id == REFERENCE and rt.tariff and rt.tariff.quote(1, 1) == 0
                    for rt in prior.routes
                )
            )
            check(
                not old["limits"]["allow_paid"]
                and old["limits"]["max_micro_usd"] == 0
                and old["budget_committed_micro_usd"] == 0
            )
            check(not any(old["states"].get(s) for s in ("unknown", "reserved", "dispatched")))
            if validate_only or old["deadline_ms"] > runtime.clock():
                continue
            if name == "runtime.global":
                scope, tid = "global", None
            elif name.startswith("runtime.task."):
                scope, tid = "task", int(name.split(".")[-1])
            elif name.startswith("runtime.project."):
                row = db.execute(
                    "select id from tasks where project_id=? order by id limit 1",
                    (int(name.split(".")[-1]),),
                ).fetchone()
                if not row:
                    continue
                scope, tid = "project", row[0]
            else:
                raise ValueError("unexpected scope")
            result = runtime.approve(
                task_id=tid,
                scope=scope,
                amount_micro_usd=0,
                allow_paid=False,
                reference=None,
                expected_revision=a["revision"],
                approval_id=uuid.uuid4().hex,
                actor="owner-scheduled-nemotron-free",
                expected_policy_sha256=p.fingerprint,
            )
            check(result["account_id"] == name and result["deadline_ms"] > runtime.clock())
            for key in (
                "tokens_committed",
                "requests_committed",
                "dispatches_claimed",
                "budget_committed_micro_usd",
                "states",
                "cooldown_until_ms",
            ):
                check(old[key] == result[key])
            changed += 1
    return changed


def recent_operation(db):
    oldest = db.execute(
        "SELECT min(updated_ms) FROM spend_permissions WHERE state IN ('reserved','dispatched')"
    ).fetchone()[0]
    return oldest is not None and 0 <= time.time_ns() // 1_000_000 - oldest < 120_000


def update():
    check(DB.is_file() and not DB.is_symlink())
    expected = pinned_template()
    with tempfile.TemporaryDirectory(dir=C) as td:
        candidate = Path(td) / "policy.json"
        cfg = settings(candidate)
        agent = HermesDirector(cfg.hermes, cfg.omniroute)
        check(agent.available)
        auto_probe = os.environ.get("AICOMMANDER_NEMOTRON_AUTO_PROBE") == "1"
        if not auto_probe:
            guard.verify()
        now = time.time_ns() // 1000000
        fresh = dict(expected, verified_at_ms=now - 1000, valid_until_ms=now + DAY - 1000)
        candidate.touch(mode=0o600, exist_ok=False)
        candidate.write_text(json.dumps(fresh), encoding="utf-8")
        check_configuration(agent, cfg)
        prev = json.loads(private(POL)) if POL.exists() else {}
        if prev:
            check(
                {k: v for k, v in prev.items() if k not in ("verified_at_ms", "valid_until_ms")}
                == expected
            )
            check(
                prev["verified_at_ms"] <= now
                and prev["valid_until_ms"] <= prev["verified_at_ms"] + DAY
            )
        with contextlib.closing(sqlite3.connect(DB.as_uri() + "?mode=rw", uri=True)) as db:
            if auto_probe:
                def preflight():
                    # Only local DB checks under the write lock, no network.
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        renew_accounts(db,candidate,validate_only=True)
                    finally:
                        db.rollback()
                sent = guard.refresh_evidence(candidate,preflight)
                if sent:
                    print("Verified synthetic zero-cost Nemotron response")
            db.execute("BEGIN IMMEDIATE")
            try:
                # A reservation may have started while provider metadata was in flight.
                # BEGIN IMMEDIATE closes the race with a concurrent prepare/claim.
                if recent_operation(db):
                    db.rollback()
                    return
                check(not (D / "unresolved").exists() and (D / "enabled").is_file())
                count = renew_accounts(db, candidate)
                refresh = bool(count or prev.get("valid_until_ms", 0) - now < DAY // 2)
                if refresh:
                    candidate.replace(POL)
                db.commit()
            except BaseException:
                db.rollback()
                raise
    print("Free route verified. Policy refreshed:", refresh, "Windows renewed:", count)


def run():
    try:
        # Defer a short active operation without changing its pinned policy.
        if DB.is_file() and not DB.is_symlink():
            with contextlib.closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
                if recent_operation(db):
                    return
        update()
    except BaseException as e:
        if POL.exists():
            POL.replace(C / "nemotron-policy.blocked")
        print("Free route blocked:", type(e).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    import fcntl

    os.umask(0o077)
    with (C / "renew.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run()

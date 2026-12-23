"""Fixed free-only deployment. No credential reads or network I/O on import."""

import hashlib
import json
import os
import stat
import time
from pathlib import Path

MODEL = "nvidia/nemotron-3.5-super-vl:free"
PUBLIC = "openrouter/" + MODEL
REFERENCE = "omniroute/" + PUBLIC
BASE = "http://127.0.0.1:24352"
UPSTREAM = "http://127.0.0.1:24353/v1"
DAY = 86_400_000
HOME = Path.home()
C = HOME / ".config/aicommander"
D = HOME / ".config/hermes-nemotron"
POL = C / "nemotron-policy.json"


def check(condition):
    if not condition:
        raise ValueError("Free route not confirmed")


def private(path):
    info = path.lstat()
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
        and info.st_nlink == 1
        and info.st_size <= 131072
    )
    return path.read_text(encoding="utf-8").strip()


def provider():
    rows = json.loads(private(D / "providers.json"))["providers"]
    check(len(rows) == 1)
    row = rows[0]
    check(
        row["id"] == "openrouter"
        and row["kind"] == "openai"
        and row["baseUrl"] == UPSTREAM
        and row["model"] == MODEL
    )
    check(isinstance(row["apiKey"], str) and len(row["apiKey"]) >= 16)
    return row


def template(key):
    check(len(key) >= 16)
    return dict(
        schema_version=1,
        period_seconds=86400,
        max_requests=50,
        max_total_tokens=50 * (65536 + 2048),
        global_ceiling_micro_usd=0,
        project_ceiling_micro_usd=0,
        task_ceiling_micro_usd=0,
        routes=[
            dict(
                provider="omniroute",
                model_id=PUBLIC,
                base_url=BASE,
                account_sha256=hashlib.sha256(key.encode()).hexdigest(),
                roles=["analyst", "architect", "developer", "reviewer"],
                fixed_route_verified=True,
                billing_categories_verified=True,
                provider_caps_verified=True,
                max_input_tokens=65536,
                max_output_tokens=2048,
                max_payload_bytes=49152,
                timeout_seconds=90,
                reported_cost_unit="usd",
                tariff=dict(
                    request_micro_usd=0,
                    input_micro_usd_per_million=0,
                    output_micro_usd_per_million=0,
                ),
            )
        ],
    )


def pinned_template():
    # Operator-supplied local pin. Never derive a new trusted account at renewal.
    key = private(D / "hermes.key")
    expected = template(key)
    check(json.loads(private(C / "nemotron-free-template.json")) == expected)
    return expected


def policy_gate(path=None):
    policy = json.loads(private(POL if path is None else path))
    start, end = policy.pop("verified_at_ms"), policy.pop("valid_until_ms")
    now = time.time_ns() // 1_000_000
    check(
        type(start) is int
        and type(end) is int
        and start <= now
        and now + 90000 <= end <= start + DAY
    )
    check(policy == pinned_template())

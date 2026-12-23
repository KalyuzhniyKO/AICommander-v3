# Nemotron Free on Fedora

[Русский](NEMOTRON_FREE.md) · [Runtime spending](RUNTIME_SPENDING.en.md)

This optional text planning profile assumes a dedicated installation. Other
installations retain cumulative quotas. Merging the code does not install units.

## Accounting and refusal

At 00:00 UTC, settled free requests from earlier UTC days stop consuming the
request and token allowance. Settlement time determines the day. Outstanding
reservations still count across midnight. Lifetime usage, money, evidence,
cooldowns, unknown outcomes and overruns remain in SQLite. Clock rollback
blocks admission.

The panel shows local capacity. The guard also counts CLI requests, and other
clients may share the OpenRouter account. The strictest limit wins. The guard
checks 50 requests per UTC day, 20 per rolling minute and a positive
`free_model_daily_requests` balance. Unexpected tiers and prices block the
route. A 429 records a cooldown of at least 60 seconds respecting Retry-After.
There is no automatic retry. See [OpenRouter limits](https://openrouter.ai/docs/api/reference/limits).

By default the five-minute timer checks metadata without inference. Evidence lasts up to
24 hours. It is atomically replaced below 12 hours remaining or on renewal of
an expired scope. Global, project and task windows renew only after expiry via
audited zero-dollar approvals with allow_paid=false. Expect a short gap until
the next check. Active operations under 120 seconds defer renewal. A failed
check moves the active policy to `nemotron-policy.blocked`. The timer cannot
extend provider key expiry.

The timer checks for in-flight operations again inside the write transaction. The guard shares a 60-second deadline across queueing, metadata checks and inference. A timeout after dispatch retains the hold.

## Prerequisites

1. Follow the [Linux guide](LINUX_INSTALL.md) for a dedicated checkout in
   `~/.local/share/aicommander`, its own .venv and a synthetic database at
   `~/.local/state/aicommander/app.db`. Back up the database and units.
   Do not use production data or run duplicate timers or guards.
2. Use a separate expiring OpenRouter key with a zero credit limit including
   BYOK. Restrict it to NVIDIA and `nvidia/nemotron-3.5-super-vl:free`.
   Each POST rechecks price, availability, capabilities, quota and expiry.
   The request pins NVIDIA, disables fallback and sets all price caps to zero.
   Output is capped at 768 tokens by default and 2048 for recognized strict Hermes role schemas. For these schemas the guard disables additional reasoning.
3. In the dedicated `omniroute-nemotron.service` on 127.0.0.1:24352 disable
   auto routing, fallbacks and retries. Restrict the local panel key to
   `openrouter/nvidia/nemotron-3.5-super-vl:free`. Keep one self-hosted providers
   entry with id openrouter, kind openai, baseUrl `http://127.0.0.1:24353/v1`,
   the NVIDIA ID without the openrouter/ prefix and a separate local apiKey
   for the guard. Independently verify the actual service and key binding.
   A health check cannot establish that binding.
4. Use private directories (0700) and files (0600) outside Git.
   `~/.config/hermes-nemotron/` holds openrouter.key, hermes.key (local panel
   credential), providers.json, events.jsonl and the enabled marker. Only
   initialize an empty log on first installation. In `~/.hermes/profiles/nemotron/`
   use JSON-formatted config.yaml with custom provider, gateway URL ending in
   /v1, empty top-level and delegation fallback_providers, and .env with
   HERMES_NEMOTRON_KEY. Set `~/.config/aicommander/panel.env` according to
   [settings](../backend/app/nemotron/renew.py), including SDK location,
   pinned commit and interpreter. Set SPEND_POLICY_FILE to the absolute path
   of `~/.config/aicommander/nemotron-policy.json`.
5. Pin the local template once after independent route validation. Never
   overwrite a pin automatically. Revalidate before rotating credentials.

```bash
cd ~/.local/share/aicommander
umask 077
.venv/bin/python -B - <<'PY'
import json
from backend.app.nemotron.profile import C, D, template, private
with (C/'nemotron-free-template.json').open('x') as f:
    json.dump(template(private(D/'hermes.key')), f)
PY
```

## Installation and rollback

Compare the [unit templates](systemd-user/nemotron) with your installation.
These commands are for first use. On upgrade, inspect existing files and
verify the selected services actually run the new release.

```bash
u="$HOME/.config/systemd/user"
mkdir -p "$u/aicommander.service.d"
cp -n docs/systemd-user/nemotron/*.service docs/systemd-user/nemotron/*.timer "$u/"
cp -n docs/systemd-user/nemotron/nemotron.conf "$u/aicommander.service.d/"
systemctl --user daemon-reload
systemctl --user enable --now hermes-nemotron-guard.service
systemctl --user start aicommander-free-renew.service
systemctl --user enable --now aicommander-free-renew.timer
systemctl --user restart aicommander.service
systemctl --user list-timers aicommander-free-renew.timer
journalctl --user -u aicommander-free-renew.service -n 10
```

To disable, remove the enabled marker first, stop the timer and guard, restore
the former settings and restart the panel. Preserve events.jsonl, unresolved
and SQLite. Reconcile uncertain attempts before resuming. Midnight does not
clear an unknown outcome or an overrun.

Run `python -m pytest -q tests/test_nemotron_free.py` with synthetic metadata
and temporary SQLite. The tests do not prove live account access.

## Endpoint status and the local log

Status `0` follows normal checks. For `-2` the guard additionally requires positive 5- and 30-minute uptime of at most 100%, no unresolved dispatch and a final adjacent dispatch/response pair in the dedicated local log. The response must be less than 12 hours old, within 60 seconds of dispatch, HTTP 200, verified for NVIDIA and the model, with zero cost and bounded token counts. A later refusal invalidates the pair. All other status codes block dispatch.

This local availability rule does not classify the provider's status code or prove today's price. The guard repeats model, tariff, account, quota and fallback checks on every request. If the evidence expires and the status stays `-2`, the route closes. Automatic evidence refresh is optional. Never fabricate history or reset a hold.

See [Hermes review controls](HERMES_OWNER_CONTROLS.en.md) for the three-call preflight.

## Optional automatic confirmation on Fedora

Use only on a dedicated zero-cost installation. Update guard and renewal code together, keeping the local profile and ledger. Install the drop-in only for the renewal service. The first check may consume a free request.

```bash
unit="$HOME/.config/systemd/user/aicommander-free-renew.service.d"
mkdir -p "$unit"
install -m 600 docs/systemd-user/nemotron/auto-probe.conf "$unit/auto-probe.conf"
systemctl --user daemon-reload
systemctl --user restart hermes-nemotron-guard.service
systemctl --user enable --now aicommander-free-renew.timer
systemctl --user start aicommander-free-renew.service
```

At status `0` there is no inference. At `-2`, with both uptime indicators positive, the timer checks whether the last verified response is at least 11 hours old or missing, including after downtime. Any fresh verified normal response postpones the check. The 12-hour gate still applies to regular traffic.

The timer checks the pinned policy, account, model, endpoint, prices, quota, unresolved operations and local budgets. Only a fixed synthetic message requesting OK uses the unpublished candidate. The guard pins NVIDIA, disables fallback and reasoning, caps all prices at zero and output at 128 tokens. No task data or attachments are sent. The timer and HTTP service share a file lock. Confirmation requires a completed nonempty response, positive bounded token counts and explicit zero cost. The timer rechecks the ledger before publishing policy.

Probes count in the guard log (`probe: true`) and provider quota, outside task totals. At most three attempts per UTC day, at least one hour apart. A probe requires two free daily requests remaining locally and upstream. Minute limits and Retry-After apply. Without capacity the guard cannot extend stale evidence. Ambiguous delivery retains a hold for reconciliation without automatic replay.

Inspect `journalctl --user -u aicommander-free-renew.service`. A metadata-only check is normal while evidence is fresh. To disable probes remove only the installed auto-probe.conf and run `systemctl --user daemon-reload`. The regular timer stays enabled.

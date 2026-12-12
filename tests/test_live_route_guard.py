"""Offline evidence for exact live-acceptance route admission; never send traffic."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import time

import pytest

from backend.app.budgets.runtime import SpendDenied
from backend.app.config import Settings
from backend.app.providers.omniroute import OmniRouteConfig
from backend.app.storage.db import connect
from backend.app.taskflow.live_acceptance import check_configuration, run_acceptance
from backend.app.taskflow.ports import UncertainOperation
from backend.app.taskflow.service import FlowError

from test_hermes_taskflow import FixtureRPC, fixture_director


@pytest.fixture
def route_policy(tmp_path):
    path = tmp_path / 'route-policy.json'
    now = time.time_ns() // 1_000_000
    gateway = OmniRouteConfig(enabled=True, base_url='https://gateway.invalid',
                              api_key='fixture-private-key')
    primary = {
        'provider': 'omniroute', 'base_url': gateway.base_url,
        'model_id': 'synthetic/model',
        'roles': ['analyst', 'architect', 'developer', 'reviewer'],
        'account_sha256': sha256(gateway.api_key.encode()).hexdigest(),
        'tariff': {'input_micro_usd_per_million': 0, 'output_micro_usd_per_million': 0},
        'fixed_route_verified': True, 'billing_categories_verified': True,
        'provider_caps_verified': True,
    }
    alternate = {
        **primary, 'model_id': 'synthetic/paid-alternate',
        'tariff': {**primary['tariff'], 'request_micro_usd': 10},
    }
    policy = {
        'schema_version': 1, 'verified_at_ms': now - 1_000,
        'valid_until_ms': now + 600_000,
        'routes': [primary, alternate],
    }
    path.write_text(json.dumps(policy), encoding='utf-8')
    return Settings(omniroute=gateway, spend_policy_file=str(path)), policy


@pytest.mark.parametrize(('field', 'value', 'code'), [
    ('model_id', 'synthetic/alias', 'route_not_allowed'),
    ('base_url', 'https://other-gateway.invalid', 'route_not_allowed'),
    # Omitting Architect matters even if the first acceptance chain does not use it.
    ('roles', ['analyst', 'developer', 'reviewer'], 'route_not_allowed'),
    ('account_sha256', '0' * 64, 'account_policy_mismatch'),
    ('fixed_route_verified', False, 'provider_caps_unknown'),
    ('billing_categories_verified', False, 'provider_caps_unknown'),
    ('provider_caps_verified', False, 'provider_caps_unknown'),
])
def test_preflight_refuses_route_identity_or_attestation_mismatch(
        tmp_path, route_policy, field, value, code):
    settings, policy = route_policy
    policy['routes'][0][field] = value
    Path(settings.spend_policy_file).write_text(json.dumps(policy), encoding='utf-8')
    rpc = FixtureRPC()

    with pytest.raises(SpendDenied) as error:
        check_configuration(fixture_director(rpc), settings)
    assert error.value.code == code
    assert rpc.calls == []
    assert list(tmp_path.iterdir()) == [Path(settings.spend_policy_file)]


def test_preflight_accepts_only_the_selected_fixed_route_even_with_paid_policy_entry(
        tmp_path, route_policy):
    settings, policy = route_policy
    rpc = FixtureRPC()

    result = check_configuration(fixture_director(rpc), settings)
    assert result.routes[0].model_id == policy['routes'][0]['model_id']
    assert result.routes[1].tariff.request_micro_usd == 10
    assert rpc.calls == []
    assert list(tmp_path.iterdir()) == [Path(settings.spend_policy_file)]


def test_unreachable_selected_route_stops_without_retry_or_paid_alternate(
        tmp_path, route_policy):
    settings, _ = route_policy

    class UnreachableRPC(FixtureRPC):
        def __call__(self, config, payload, cancelled):
            self.calls.append(payload)
            raise UncertainOperation('synthetic connection dropped after claim')

    rpc = UnreachableRPC()
    with pytest.raises(FlowError) as error:
        run_acceptance(fixture_director(rpc), tmp_path, settings)
    assert error.value.code == 'operation_unknown'
    assert [(call['model'], call['role']) for call in rpc.calls] == [('synthetic/model', 'analyst')]
    with closing(connect(tmp_path / 'acceptance.sqlite3')) as conn:
        assert [r[0] for r in conn.execute('SELECT state FROM spend_permissions')] == ['unknown']
        assert conn.execute('SELECT COUNT(*) FROM spend_approvals').fetchone()[0] == 0


def test_invalidated_fixed_route_stops_next_role_even_after_successful_preflight(
        tmp_path, route_policy):
    settings, policy = route_policy

    class DriftRPC(FixtureRPC):
        def __call__(self, config, payload, cancelled):
            result = super().__call__(config, payload, cancelled)
            policy['routes'][0]['fixed_route_verified'] = False
            Path(settings.spend_policy_file).write_text(json.dumps(policy), encoding='utf-8')
            return result

    rpc = DriftRPC()
    with pytest.raises(FlowError) as error:
        run_acceptance(fixture_director(rpc), tmp_path, settings)
    assert error.value.code == 'provider_caps_unknown'
    assert [(call['model'], call['role']) for call in rpc.calls] == [('synthetic/model', 'analyst')]
    with closing(connect(tmp_path / 'acceptance.sqlite3')) as conn:
        assert conn.execute('SELECT COUNT(*) FROM spend_permissions').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM spend_approvals').fetchone()[0] == 0


def test_attestation_withdrawn_after_reservation_blocks_claim(tmp_path, route_policy, monkeypatch):
    """Revoke the route after prepare and payload validation, just before transport."""
    from backend.app.budgets.runtime import RuntimeSpend

    settings, policy = route_policy
    rpc = FixtureRPC()
    original_claim = RuntimeSpend.claim
    observed = []

    def revoke_then_claim(runtime, operation_id, **kwargs):
        observed.append(runtime.permission(operation_id)['state'])
        policy['routes'][0]['fixed_route_verified'] = False
        Path(settings.spend_policy_file).write_text(json.dumps(policy), encoding='utf-8')
        return original_claim(runtime, operation_id, **kwargs)

    monkeypatch.setattr(RuntimeSpend, 'claim', revoke_then_claim)
    with pytest.raises(AssertionError, match='Role did not complete'):
        run_acceptance(fixture_director(rpc), tmp_path, settings)
    assert observed == ['reserved']
    assert rpc.calls == []
    with closing(connect(tmp_path / 'acceptance.sqlite3')) as conn:
        assert [r[0] for r in conn.execute('SELECT state FROM spend_permissions')] == ['released']
        assert [r[0] for r in conn.execute('SELECT state FROM budget_requests')] == ['released'] * 3
        assert conn.execute("SELECT COUNT(*) FROM spend_events WHERE code='provider_caps_unknown'").fetchone()[0] == 1

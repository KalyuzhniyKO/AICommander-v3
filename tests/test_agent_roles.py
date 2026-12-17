import pytest

from backend.app.agents.base import AGENTS, get_agent


@pytest.mark.parametrize("role", sorted(AGENTS))
def test_get_agent_returns_registered_role(role):
    assert get_agent(role) is AGENTS[role]


def test_get_agent_unknown_role_error_lists_known_roles_without_input():
    unknown_role = "unknown-role-marker"

    with pytest.raises(KeyError) as error:
        get_agent(unknown_role)

    displayed_error = str(error.value)
    assert unknown_role not in displayed_error
    assert displayed_error == (
        "'Unknown agent role; known roles: architect, coder, designer, manager, reviewer'"
    )
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True

"""Seam 2: each agent names its owner to the AI gateway.

The operator runs inside the test process against kind. The agent template sends
the model calls to a fake AI gateway and asks for the owner's address in the
header that names the user, as a deployment's template does. Tests read the
objects the operator created, as the pod would find them, make the call its agent
would make, and check what the gateway received.
"""

from __future__ import annotations

import base64
from typing import Any

import pytest
import yaml
from tests.fakes import hermes_wire
from tests.fakes.ai_gateway import USER_HEADER, FakeAiGateway
from tests.seam2.fake_homeserver import FakeHomeserver
from tests.seam2.harness import OperatorHarness

pytestmark = pytest.mark.seam2

NAME = "jean-dupont"
USERNAME = "jean.dupont"
STATEFULSET = "hermes-user-jean-dupont"
CONFIGMAP = "hermes-user-jean-dupont-managed"
SECRET = "hermes-user-jean-dupont-managed-env"
#: The Secret `operator_with_ai_key` creates, and the key it holds.
SHARED_SECRET = "provisioner-shared"
SHARED_KEY = "shared-ai-key-value"
ADDRESS = "jean.dupont@example.org"


@pytest.fixture
def template_file(template_file, ai_gateway: FakeAiGateway):
    """The bench's template, with the model at the fake gateway, naming the owner."""
    template = yaml.safe_load(template_file.read_text())
    model = template["managedConfig"]["model"]
    model["base_url"] = f"{ai_gateway.url}/v1"
    model["default_headers"] = {USER_HEADER: "email:{email}"}
    template_file.write_text(yaml.safe_dump(template))
    return template_file


def agent_manifest(namespace: str, *, email: str) -> dict[str, Any]:
    profile = {"firstName": "Jean", "language": "fr", "timezone": "Europe/Paris", "email": email}
    return {
        "apiVersion": "twake-space.linagora.com/v1alpha1",
        "kind": "PersonalAgent",
        "metadata": {"name": NAME, "namespace": namespace},
        "spec": {"username": USERNAME, "profile": profile},
    }


def decoded(secret: dict[str, Any]) -> dict[str, str]:
    return {key: base64.b64decode(value).decode() for key, value in secret["data"].items()}


def test_the_agents_calls_reach_the_gateway_with_its_owner(
    operator_with_ai_key: OperatorHarness, homeserver: FakeHomeserver, ai_gateway: FakeAiGateway
) -> None:
    operator = operator_with_ai_key
    operator.kubectl.create(agent_manifest(operator.namespace, email=ADDRESS))

    statefulset = operator.wait_for(
        lambda: operator.kubectl.get("statefulset", STATEFULSET),
        message="the agent's workload was not created",
    )
    configmap = operator.kubectl.get("configmap", CONFIGMAP)
    secrets = {
        name: decoded(operator.kubectl.get("secret", name)) for name in (SHARED_SECRET, SECRET)
    }

    hermes_wire.call_model(statefulset, configmap, secrets)

    [request] = ai_gateway.requests
    assert request.key == SHARED_KEY
    assert request.user == f"email:{ADDRESS}"

"""Seam 2: each agent names its owner to the AI gateway.

The operator runs inside the test process against kind. The agent template sends
the model calls to a fake AI gateway and asks for the owner's address in the
header that names the user, as a deployment's template does. Tests read the
objects the operator created, as the pod would find them, make the call its agent
would make, and check what the gateway received.
"""

from __future__ import annotations

import base64
import time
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


def agent_manifest(namespace: str, *, email: str | None = None) -> dict[str, Any]:
    profile = {"firstName": "Jean", "language": "fr", "timezone": "Europe/Paris"}
    if email is not None:
        profile["email"] = email
    return {
        "apiVersion": "twake-space.linagora.com/v1alpha1",
        "kind": "PersonalAgent",
        "metadata": {"name": NAME, "namespace": namespace},
        "spec": {"username": USERNAME, "profile": profile},
    }


def decoded(secret: dict[str, Any]) -> dict[str, str]:
    return {key: base64.b64decode(value).decode() for key, value in secret["data"].items()}


def status_of(operator: OperatorHarness) -> dict[str, Any]:
    agent = operator.kubectl.get("personalagent", NAME) or {}
    return agent.get("status") or {}


def refused_with(operator: OperatorHarness, reason: str) -> dict[str, Any] | None:
    status = status_of(operator)
    return status if status.get("phase") == "Failed" and status.get("reason") == reason else None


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


def test_an_agent_without_an_address_is_refused_before_it_has_a_bot(
    operator: OperatorHarness, homeserver: FakeHomeserver
) -> None:
    operator.kubectl.create(agent_manifest(operator.namespace))

    operator.wait_for(
        lambda: refused_with(operator, "MissingEmail"),
        message="the agent was not refused for want of an address",
    )

    # Several reconcile intervals pass: nothing was asked of the homeserver and
    # nothing was created, so no bot exists whose calls would count for nobody.
    time.sleep(3)
    assert homeserver.calls == []
    assert operator.kubectl.get("secret", SECRET) is None
    assert operator.kubectl.get("statefulset", STATEFULSET) is None


def test_an_agent_whose_address_cannot_be_sent_is_refused_without_naming_it(
    operator: OperatorHarness, homeserver: FakeHomeserver
) -> None:
    address = "${LINAGORA_API_KEY}@example.org"
    operator.kubectl.create(agent_manifest(operator.namespace, email=address))

    status = operator.wait_for(
        lambda: refused_with(operator, "InvalidEmail"),
        message="the agent was not refused for its address",
    )

    time.sleep(3)
    assert homeserver.calls == []
    assert operator.kubectl.get("statefulset", STATEFULSET) is None
    # The address is personal data: neither the status nor the events carry it.
    messages = [event.get("message", "") for event in operator.kubectl.events(NAME)]
    assert messages, "the refusal was not posted as an event"
    assert address not in str(status) + " ".join(messages)


def test_an_agent_is_provisioned_once_its_address_is_known(
    operator: OperatorHarness, homeserver: FakeHomeserver
) -> None:
    operator.kubectl.create(agent_manifest(operator.namespace))
    operator.wait_for(
        lambda: refused_with(operator, "MissingEmail"), message="the agent was not refused"
    )

    operator.kubectl.patch("personalagent", NAME, {"spec": {"profile": {"email": ADDRESS}}})

    configmap = operator.wait_for(
        lambda: operator.kubectl.get("configmap", CONFIGMAP),
        message="the agent was not provisioned once its address was set",
    )
    config = yaml.safe_load(configmap["data"]["config.yaml"])
    assert config["model"]["default_headers"][USER_HEADER] == f"email:{ADDRESS}"

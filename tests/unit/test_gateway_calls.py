"""A pod's model calls, as the AI gateway receives them.

The seam is the pod's objects: a PersonalAgent's profile and the agent template
go in, a ConfigMap and a StatefulSet come out, and the agent running in that pod
calls its model. The fake gateway stands for the system boundary the call
crosses. Hermes' side of the call is a stated model of its behaviour, in
``tests/fakes/hermes_wire.py``, not Hermes itself.

The gateway counts a call for the user it names in ``x-litellm-customer-id``, as
a typed identifier (``email:`` and the user's address), and for the service its
key belongs to. So what matters is what reaches it: the key and the user.
"""

from __future__ import annotations

from pathlib import Path

from tests.fakes import hermes_wire
from tests.fakes.ai_gateway import FakeAiGateway
from tests.unit.builders import KEY_ENV, agent_objects, gateway_template

from twake_space_agent_provisioner.objects import AI_GATEWAY_KEY_ENV, AgentObjects
from twake_space_agent_provisioner.template import Template

SERVICE_KEY_SECRET = "service-key"
SHIPPED_TEMPLATE = Path(__file__).parents[2] / "deploy" / "template.yaml"


def call_model(objects: AgentObjects, *, secrets: dict[str, dict[str, str]]) -> None:
    """The agent in this pod calls its model. ``secrets`` are the cluster's others."""
    own = {objects.secret["metadata"]["name"]: objects.secret["stringData"]}
    hermes_wire.call_model(objects.statefulset, objects.configmap, {**secrets, **own})


def test_a_pods_call_reaches_the_gateway_with_its_owner(ai_gateway: FakeAiGateway) -> None:
    """The call carries the key and the user that configuration gives the pod.

    The gateway's address comes from the template, the key from the Secret the
    provisioner is told to use, and the user from the PersonalAgent: none of the
    three is fixed by the provisioner.
    """
    template = gateway_template(base_url=f"{ai_gateway.url}/v1")
    objects = agent_objects(
        {"email": "jean.dupont@example.org"},
        template,
        ai_gateway_secret_name=SERVICE_KEY_SECRET,
    )

    call_model(objects, secrets={SERVICE_KEY_SECRET: {KEY_ENV: "hermes-service-key"}})

    [request] = ai_gateway.requests
    assert request.key == "hermes-service-key"
    assert request.user == "email:jean.dupont@example.org"


def test_each_pod_names_its_own_owner(ai_gateway: FakeAiGateway) -> None:
    template = gateway_template(base_url=f"{ai_gateway.url}/v1")
    secrets = {SERVICE_KEY_SECRET: {KEY_ENV: "hermes-service-key"}}

    for username, email in (
        ("jean.dupont", "jean.dupont@example.org"),
        ("marie.curie", "marie.curie@example.org"),
    ):
        objects = agent_objects(
            {"email": email},
            template,
            username=username,
            ai_gateway_secret_name=SERVICE_KEY_SECRET,
        )
        call_model(objects, secrets=secrets)

    assert [request.user for request in ai_gateway.requests] == [
        "email:jean.dupont@example.org",
        "email:marie.curie@example.org",
    ]
    assert {request.key for request in ai_gateway.requests} == {"hermes-service-key"}


def test_a_template_that_does_not_ask_for_the_address_sends_none(
    ai_gateway: FakeAiGateway,
) -> None:
    template = gateway_template(base_url=f"{ai_gateway.url}/v1", names_owner=False)
    objects = agent_objects(
        {"email": "jean.dupont@example.org"},
        template,
        ai_gateway_secret_name=SERVICE_KEY_SECRET,
    )

    call_model(objects, secrets={SERVICE_KEY_SECRET: {KEY_ENV: "hermes-service-key"}})

    [request] = ai_gateway.requests
    assert request.user is None
    assert "jean.dupont@example.org" not in str(request)


def test_the_shipped_template_reads_the_key_the_pod_is_given() -> None:
    """The template names the variable the provisioner puts the gateway's key in."""
    model = Template.load(SHIPPED_TEMPLATE).managed_config["model"]

    assert model["key_env"] == AI_GATEWAY_KEY_ENV

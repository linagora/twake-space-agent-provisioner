"""The owner's address in a pod's configuration.

A template that names the owner to the AI gateway writes `{email}` in its
managed configuration, and the provisioner fills it with the address held on
the PersonalAgent. The address is personal data that leaves the cluster in a
request header, and Hermes expands `${...}` in what it reads, so what goes in
is checked before it goes anywhere.
"""

from __future__ import annotations

import pytest
import yaml
from tests.fakes.ai_gateway import USER_HEADER
from tests.unit.builders import agent_objects, gateway_template

from twake_space_agent_provisioner.objects import AgentObjects, InvalidEmail, MissingEmail


def config_of(objects: AgentObjects) -> dict:
    return yaml.safe_load(objects.configmap["data"]["config.yaml"])


def header_of(objects: AgentObjects) -> str:
    return config_of(objects)["model"]["default_headers"][USER_HEADER]


def checksum_of(objects: AgentObjects) -> str:
    annotations = objects.statefulset["spec"]["template"]["metadata"]["annotations"]
    return annotations["checksum/managed-config"]


class TestTheAddressInTheHeader:
    @pytest.mark.parametrize(
        "address",
        [
            "jean.dupont@example.org",
            "Jean.Dupont@Example.ORG",
            "jean+twake@example.org",
            "o'brien@example.org",
            "a@" + "b" * 252,  # 254 characters, the longest address mail carries
        ],
    )
    def test_is_the_one_the_owner_has(self, address: str) -> None:
        """The provisioner sends what the PersonalAgent holds, case included.

        Resolving an address to a person is up to whatever counts the usage.
        """
        objects = agent_objects({"email": address}, gateway_template())

        assert header_of(objects) == f"email:{address}"

    def test_goes_wherever_the_template_writes_it(self) -> None:
        template = gateway_template(
            more_config={"fallbacks": [{"default_headers": {USER_HEADER: "email:{email}"}}]}
        )

        objects = agent_objects({"email": "jean.dupont@example.org"}, template)

        assert config_of(objects)["fallbacks"] == [
            {"default_headers": {USER_HEADER: "email:jean.dupont@example.org"}}
        ]

    def test_rolls_the_pod_when_it_changes(self) -> None:
        before = agent_objects({"email": "jean.dupont@example.org"}, gateway_template())
        after = agent_objects({"email": "jean.dupont@example.com"}, gateway_template())

        assert checksum_of(before) != checksum_of(after)


class TestATemplateThatAsksForTheAddress:
    @pytest.mark.parametrize("profile", [{}, {"email": ""}, {"firstName": "Jean"}])
    def test_refuses_an_owner_without_one(self, profile: dict[str, str]) -> None:
        with pytest.raises(MissingEmail):
            agent_objects(profile, gateway_template())

    @pytest.mark.parametrize(
        "address",
        [
            "jean.dupont",  # no domain
            "@example.org",  # no local part
            "jean.dupont@",  # no domain part
            "jean@dupont@example.org",  # two at signs
            "jean dupont@example.org",  # a space
            " jean.dupont@example.org",  # a stray space
            "jean.dupont@example.org\r\nx-other: 1",  # a second header
            "jean.dupont@example.org\x00",  # a control character
            "${LINAGORA_API_KEY}@example.org",  # Hermes expands it from the pod's environment
            "jean@${HOME}.example.org",
            "jean$x@example.org",  # none of the characters of a reference is let through
            "jean{x@example.org",
            "jean}x@example.org",
            "jérôme@example.org",  # httpx cannot send a non-ASCII header value
            "a@" + "b" * 253,  # 255 characters, one more than mail carries
        ],
    )
    def test_refuses_an_address_that_cannot_be_sent(self, address: str) -> None:
        with pytest.raises(InvalidEmail) as refused:
            agent_objects({"email": address}, gateway_template())

        assert address not in str(refused.value)


class TestATemplateThatDoesNotAskForTheAddress:
    def test_needs_none(self) -> None:
        objects = agent_objects({}, gateway_template(names_owner=False))

        model = config_of(objects)["model"]
        assert model["base_url"] == "https://gateway.example.org/v1"
        assert "default_headers" not in model

    @pytest.mark.parametrize("address", ["jean.dupont@example.org", "not an address"])
    def test_leaves_the_one_it_is_given_out_of_every_object(self, address: str) -> None:
        objects = agent_objects({"email": address}, gateway_template(names_owner=False))

        assert address not in str(objects.all())

"""Templates and objects for the tests that follow an owner's address."""

from __future__ import annotations

from typing import Any

from tests.fakes.ai_gateway import USER_HEADER

from twake_space_agent_provisioner import naming
from twake_space_agent_provisioner.objects import AgentObjects, build_objects
from twake_space_agent_provisioner.template import Template

#: The variable that holds the gateway's key in the pod.
KEY_ENV = "LINAGORA_API_KEY"


def gateway_template(
    *,
    base_url: str = "https://gateway.example.org/v1",
    names_owner: bool = True,
    more_config: dict[str, Any] | None = None,
) -> Template:
    """An agent template whose model is the AI gateway at ``base_url``.

    With ``names_owner``, it asks for the owner's address in the header that
    names the end user to the gateway. ``more_config`` is added to its managed
    configuration.
    """
    model: dict[str, Any] = {
        "provider": "custom",
        "default": "qwen3.8",
        "base_url": base_url,
        "key_env": KEY_ENV,
    }
    if names_owner:
        model["default_headers"] = {USER_HEADER: "email:{email}"}
    return Template.from_mapping(
        {
            "image": {"repository": "docker.io/nousresearch/hermes-agent", "tag": "v2026.9.24"},
            "persistence": {"size": "5Gi"},
            "homeserver": {"url": "https://matrix.example.org", "serverName": "example.org"},
            "ceiling": 50,
            "defaultLanguage": "fr",
            "managedConfig": {"model": model, **(more_config or {})},
        }
    )


def agent_objects(
    profile: dict[str, Any],
    template: Template,
    *,
    username: str = "jean.dupont",
    ai_gateway_secret_name: str | None = None,
) -> AgentObjects:
    """The objects of the agent that ``username``'s PersonalAgent asks for."""
    return build_objects(
        name=naming.derived_name(username),
        username=username,
        profile=profile,
        template=template,
        api_server_key="api-server-key",
        matrix_access_token="matrix-token",
        ai_gateway_secret_name=ai_gateway_secret_name,
    )

"""What a pod's model calls look like on the wire, read from the pod's objects.

The bench does not run Hermes. It states, here and once, the part of Hermes'
behaviour that the provisioner's objects depend on, so a test can follow a
model call from the objects to the gateway that receives it. The rules are those
of the Hermes release the template pins (v2026.9.24, upstream tag; release
0.21.5), read in its source:

1. Hermes reads its managed configuration from ``$HERMES_MANAGED_DIR/config.yaml``
   and overlays it on its own (``hermes_cli/managed_scope.py``: ``get_managed_dir``,
   ``load_managed_config``; ``hermes_cli/config.py``: ``_merge_managed_overlay``).
2. A ``provider: custom`` model calls ``model.base_url``, asks for ``model.default``,
   and takes its key from the environment variable ``model.key_env`` names
   (``hermes_cli/runtime_provider_backends.py``: ``_resolve_openrouter_runtime``;
   ``hermes_cli/runtime_provider_custom.py``: ``_key_env_secret``).
3. On the OpenAI-compatible wire, every request of the client, the agent's own
   and the auxiliary tasks' alike, carries ``model.default_headers``
   (``agent/agent_init.py``: ``_apply_openai_header_policy``;
   ``agent/auxiliary_client.py``: ``_apply_user_default_headers``). Hermes
   documents that it does so on that wire only, not on the native Anthropic or
   Bedrock ones (``cli-config.yaml.example``, "Custom request headers"), and
   reads a base URL ending in ``/anthropic`` as the former
   (``hermes_cli/runtime_provider.py``: ``_detect_api_mode_for_url``). The bench
   takes the OpenAI wire and does not model that choice.
4. The OpenAI client posts to ``<base_url>/chat/completions`` with the key as a
   bearer token.

When the template's Hermes image moves to another release, these four rules are
what to read again. They were read in that release's source; this bench does not
check them against a running Hermes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
import yaml

#: The pod's one container, the one that runs Hermes.
CONTAINER = "hermes"


def _container(statefulset: Mapping[str, Any]) -> Mapping[str, Any]:
    containers = statefulset["spec"]["template"]["spec"]["containers"]
    return next(container for container in containers if container["name"] == CONTAINER)


def _sources(volume: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """What a volume is made of: a projected volume's sources, or the one it is."""
    if "projected" in volume:
        return volume["projected"]["sources"]
    return [{key: value for key, value in volume.items() if key != "name"}]


def managed_config(statefulset: Mapping[str, Any], configmap: Mapping[str, Any]) -> dict[str, Any]:
    """The ``config.yaml`` Hermes reads in this pod, as the pod mounts it.

    Follows the mount the way the kubelet does: the container's
    ``HERMES_MANAGED_DIR`` names a directory, a volume is mounted there, and the
    volume shows the ConfigMap's ``config.yaml``.
    """
    container = _container(statefulset)
    managed_dir = next(
        entry["value"] for entry in container["env"] if entry["name"] == "HERMES_MANAGED_DIR"
    )
    mount = next(m for m in container["volumeMounts"] if m["mountPath"] == managed_dir)
    volumes = statefulset["spec"]["template"]["spec"]["volumes"]
    volume = next(v for v in volumes if v["name"] == mount["name"])
    for source in _sources(volume):
        shown = source.get("configMap")
        if shown is None or shown["name"] != configmap["metadata"]["name"]:
            continue
        for item in shown["items"]:
            if item["path"] == "config.yaml":
                return yaml.safe_load(configmap["data"][item["key"]])
    raise AssertionError(f"the pod does not mount a config.yaml at {managed_dir}")


def environment(
    statefulset: Mapping[str, Any], secrets: Mapping[str, Mapping[str, str]]
) -> dict[str, str]:
    """The container's environment, with Secret references resolved.

    ``secrets`` maps a Secret's name to its keys. A reference to a Secret that
    is not there fails the test, as the kubelet would fail to start the pod.
    """
    resolved: dict[str, str] = {}
    for entry in _container(statefulset)["env"]:
        if "value" in entry:
            resolved[entry["name"]] = entry["value"]
            continue
        reference = entry["valueFrom"]["secretKeyRef"]
        resolved[entry["name"]] = secrets[reference["name"]][reference["key"]]
    return resolved


def call_model(
    statefulset: Mapping[str, Any],
    configmap: Mapping[str, Any],
    secrets: Mapping[str, Mapping[str, str]],
) -> httpx.Response:
    """Make the model call this pod's agent would make, and return the answer."""
    model = managed_config(statefulset, configmap)["model"]
    key = environment(statefulset, secrets)[model["key_env"]]
    response = httpx.post(
        f"{model['base_url'].rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {key}", **(model.get("default_headers") or {})},
        json={"model": model["default"], "messages": [{"role": "user", "content": "hello"}]},
        timeout=10,
    )
    response.raise_for_status()
    return response

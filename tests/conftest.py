"""Fixtures shared by the unit tests and the seam 2 bench."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from tests.fakes.ai_gateway import FakeAiGateway


@pytest.fixture
def ai_gateway() -> Iterator[FakeAiGateway]:
    """A running fake AI gateway, empty, stopped when the test ends."""
    with FakeAiGateway() as gateway:
        yield gateway

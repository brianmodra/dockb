"""Fixtures shared by the service tests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage
from dockb.services.openai_usage import set_usage_store


class _RecordedUsage(list[ModelUsage]):
    def add_model_usage(self, usage: ModelUsage) -> None:
        self.append(usage)


@pytest.fixture(name="recorded_usage", autouse=True)
def _recorded_usage() -> Iterator[list[ModelUsage]]:
    """The usage rows a test's OpenAI calls record, in order."""
    recorded = _RecordedUsage()
    set_usage_store(recorded)
    yield recorded
    set_usage_store(None)

"""Fixtures for aioipp tests."""

# Postponed annotations keep AsyncIterator a string: pytest-asyncio 0.24-1.0
# evaluates fixture annotations, which fails on a TYPE_CHECKING-only import.
from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from aiointercept import aiointercept

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


@pytest.fixture(name="mock_aiointercept")
async def fixture_mock_aiointercept() -> AsyncIterator[aiointercept]:
    """Route aiohttp requests for registered hosts to a local test server."""
    async with aiointercept(mock_external_urls=True) as mock:
        yield mock

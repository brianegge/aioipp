"""Fixtures for aioipp tests."""

# Imported at runtime: pytest-asyncio 0.26 resolves fixture annotations.
from collections.abc import AsyncIterator  # noqa: TC003

import pytest
from aiointercept import aiointercept


@pytest.fixture(name="mock_aiointercept")
async def fixture_mock_aiointercept() -> AsyncIterator[aiointercept]:
    """Route aiohttp requests for registered hosts to a local test server."""
    async with aiointercept(mock_external_urls=True) as mock:
        yield mock

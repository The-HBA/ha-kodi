"""Fixtures for the Home Assistant level tests."""

from __future__ import annotations

import pytest

from tools.kodi_sim.pytest_plugin import kodi_sim  # noqa: F401


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load custom_components/kodi_remote in every test."""

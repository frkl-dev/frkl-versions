"""Pytest configuration and shared fixtures for frkl-versions tests."""

import pytest

# Installs the dbg/DBG/ic/insp/wat builtins (and activates snoop) for all tests.
import frkl_versions._debug  # noqa: F401


@pytest.fixture
def sample_fixture():
    """Example fixture that can be used across test modules."""
    return {"key": "value", "project": "frkl-versions"}

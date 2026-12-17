"""Pytest configuration and shared fixtures for frkl-versions tests."""

import json

import pytest
from click.testing import CliRunner

# Installs the dbg/DBG/ic/insp/wat builtins (and activates snoop) for all tests.
import frkl_versions._debug  # noqa: F401
from frkl_versions.cli import main


@pytest.fixture
def sample_fixture():
    """Example fixture that can be used across test modules."""
    return {"key": "value", "project": "frkl-versions"}


@pytest.fixture
def call():
    """Run the CLI with --json and return the parsed result, checking the exit code."""

    def call(*args, code=0):
        result = CliRunner().invoke(main, [*args, "--json"], catch_exceptions=False)
        assert result.exit_code == code, result.output
        return json.loads(result.output)

    return call

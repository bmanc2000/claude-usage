"""Tests for claude_usage."""

import claude_usage


def test_version():
    """Test that the package has a version."""
    assert hasattr(claude_usage, "__version__")
    assert isinstance(claude_usage.__version__, str)

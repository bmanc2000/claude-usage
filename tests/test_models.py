from datetime import UTC, datetime

import pytest

from claude_usage.models import FAMILIES, MessageUsage, model_family


@pytest.mark.parametrize(
    "model,fam",
    [
        ("claude-opus-5-5", "Opus"),
        ("claude-sonnet-5-6", "Sonnet"),
        ("claude-haiku-5-5", "Haiku"),
        ("claude-fable-5-2", "Fable"),
        ("gpt-x", "Other"),
    ],
)
def test_model_family(model, fam):
    assert model_family(model) == fam
    assert fam in FAMILIES


def test_message_total():
    m = MessageUsage("m", "r", datetime(2026, 1, 1, tzinfo=UTC), "claude-opus-5-5", "p", 1, 2, 3, 4)
    assert m.total == 10

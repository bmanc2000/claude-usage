import logging
from logging.handlers import RotatingFileHandler

import pytest

from claude_usage import paths
from claude_usage.log import configure_logging


@pytest.fixture
def clean_root():
    root = logging.getLogger()
    before = list(root.handlers)
    yield root
    for h in root.handlers:
        if h not in before:
            root.removeHandler(h)
            h.close()


def test_configure_logging_idempotent(tmp_home, clean_root):
    configure_logging()
    configure_logging()
    ours = [h for h in clean_root.handlers if isinstance(h, RotatingFileHandler)]
    assert len(ours) == 1
    assert ours[0].maxBytes == 1_000_000 and ours[0].backupCount == 3
    logging.getLogger("x").warning("hello")
    ours[0].flush()
    assert paths.log_path().exists()

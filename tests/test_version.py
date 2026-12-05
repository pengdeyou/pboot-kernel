import importlib.metadata

import pboot.kernel


def test_version_matches_distribution() -> None:
    assert pboot.kernel.__version__ == importlib.metadata.version("pboot-kernel")

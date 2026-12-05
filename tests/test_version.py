import importlib.metadata

import pboot_web.kernel


def test_version_matches_distribution() -> None:
    assert pboot_web.kernel.__version__ == importlib.metadata.version("pboot-kernel")

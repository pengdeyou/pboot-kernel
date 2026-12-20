from __future__ import annotations

"""Web 层行为规范（W01~W24）· Python 侧自查。

规范原文见 gboot 仓库的 docs/WEB-BEHAVIOR.md（家族共用同一份）。
"""

from pboot.kernel.applications import PbootApp
from tests.types import TestClientFactory


def test_ready_is_200_before_drain(test_client_factory: TestClientFactory) -> None:
    app = PbootApp()
    client = test_client_factory(app)

    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_drain_makes_ready_return_503(test_client_factory: TestClientFactory) -> None:
    app = PbootApp()
    client = test_client_factory(app)

    app.drain(3.0)
    assert app.is_draining

    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "draining"

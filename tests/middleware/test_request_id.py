from __future__ import annotations

from pboot.kernel.applications import PbootApp
from pboot.kernel.middleware.request_id import HEADER, RequestIdMiddleware
from pboot.kernel.requests import Request
from pboot.kernel.responses import Response
from pboot.kernel.routing import Route
from tests.types import TestClientFactory


async def echo(request: Request) -> Response:
    return Response(b"ok")


def test_request_id_is_generated_and_written_back(
    test_client_factory: TestClientFactory,
) -> None:
    app = RequestIdMiddleware(PbootApp(routes=[Route("/", echo, methods=["GET"])]))
    client = test_client_factory(app)

    response = client.get("/")
    assert response.status_code == 200
    assert response.headers[HEADER]


def test_request_id_is_reused_from_inbound(
    test_client_factory: TestClientFactory,
) -> None:
    app = RequestIdMiddleware(PbootApp(routes=[Route("/", echo, methods=["GET"])]))
    client = test_client_factory(app)

    response = client.get("/", headers={HEADER: "from-upstream"})
    assert response.headers[HEADER] == "from-upstream"


def test_request_ids_are_unique(test_client_factory: TestClientFactory) -> None:
    app = RequestIdMiddleware(PbootApp(routes=[Route("/", echo, methods=["GET"])]))
    client = test_client_factory(app)

    first = client.get("/").headers[HEADER]
    second = client.get("/").headers[HEADER]
    assert first != second


def test_passthrough_does_not_generate(test_client_factory: TestClientFactory) -> None:
    app = RequestIdMiddleware(
        PbootApp(routes=[Route("/", echo, methods=["GET"])]), generate=False
    )
    client = test_client_factory(app)

    response = client.get("/")
    assert HEADER not in response.headers

from __future__ import annotations

import functools
import sys
from collections.abc import Iterator
from typing import Any, Literal

import pytest

try:
    from blockbuster import BlockBuster, BlockBusterFunction
except ImportError:  # pragma: no cover - Requires the `dev` dependency group.
    HAS_BLOCKBUSTER = False  # pragma: no cover
else:
    HAS_BLOCKBUSTER = True

from pboot.kernel.testclient import TestClient
from tests.types import TestClientFactory


@pytest.fixture(autouse=HAS_BLOCKBUSTER)
def blockbuster() -> Iterator[None]:
    bb = BlockBuster("pboot.kernel")
    if sys.version_info >= (3, 15):  # pragma: no cover - Requires Python 3.15 or newer.
        # Python 3.15 makes ScandirIterator immutable.
        bb.functions["os.scandir"] = BlockBusterFunction(None, "os.scandir", scanned_modules="pboot.kernel")
    bb.functions["os.stat"].can_block_in("/mimetypes.py", "init")
    # mimetypes 的懒初始化会经 isfile/isdir 摸文件系统 ✓（帧在 frozen genericpath ✓）→ 放行 ✓
    bb.functions["os.stat"].can_block_in("<frozen genericpath>", {"isfile", "isdir"})
    bb.functions["os.stat"].can_block_in("<frozen linecache>", {"checkcache", "updatecache"})
    bb.functions["io.BufferedReader.read"].can_block_in("/pboot/kernel/testclient.py", "receive")
    # 静态文件查找本来就是**在线程池里跑的** ✓（to_thread.run_sync ✓）→
    # 这里的路径归一化（realpath 内部会调 abspath ✓）不算阻塞事件循环 ✓ → 放行 ✓
    bb.functions["os.path.abspath"].can_block_in("/pboot/kernel/staticfiles.py", "lookup_path")
    bb.activate()
    try:
        yield
    finally:
        bb.deactivate()


@pytest.fixture
def test_client_factory(
    anyio_backend_name: Literal["asyncio", "trio"],
    anyio_backend_options: dict[str, Any],
) -> TestClientFactory:
    # anyio_backend_name defined by:
    # https://pboot.aio.readthedocs.io/en/stable/testing.html#specifying-the-backends-to-run-on
    return functools.partial(
        TestClient,
        backend=anyio_backend_name,
        backend_options=anyio_backend_options,
    )

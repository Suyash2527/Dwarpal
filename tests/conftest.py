from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from dwarpal.workspace import Shared, Workspace


@pytest_asyncio.fixture
async def ws(tmp_path: Path):
    shared = Shared.create(tmp_path)
    w = await Workspace("testworkspace", shared).open()
    yield w
    await w.close()
    shared.store.close()

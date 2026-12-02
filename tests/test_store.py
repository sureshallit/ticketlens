import asyncio

import pytest

from app.store import init_with_retry


class FlakyStore:
    """Fails init() a set number of times, like MySQL that is still starting."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    async def init(self) -> None:
        self.calls += 1
        if self.calls <= self.failures:
            raise ConnectionRefusedError("mysql not up yet")


async def no_sleep(_: float) -> None:
    pass


def test_init_retries_until_the_database_answers():
    store = FlakyStore(failures=3)
    attempts = asyncio.run(init_with_retry(store, timeout_seconds=60, sleep=no_sleep))
    assert attempts == 4
    assert store.calls == 4


def test_init_gives_up_after_the_timeout():
    store = FlakyStore(failures=1_000)
    with pytest.raises(ConnectionRefusedError):
        asyncio.run(init_with_retry(store, timeout_seconds=0, sleep=no_sleep))
    assert store.calls == 1

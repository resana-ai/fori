"""One writer per key, independent outcomes and no artificial batching delay."""

import asyncio

import pytest

from fori_api.batch import KeyedBatch

pytestmark = pytest.mark.anyio


async def test_same_slot_waits_without_blocking_an_unrelated_slot() -> None:
    first_started = asyncio.Event()
    release = asyncio.Event()
    seen = []

    async def work(key: str, items: list[int]) -> list[int]:
        seen.append((key, items))
        if items == [1]:
            first_started.set()
            await release.wait()
        return items

    queue = KeyedBatch(work, width=2)
    async with asyncio.timeout(5):
        first = queue.add("busy", 1)
        await first_started.wait()
        next_one = queue.add("busy", 2)
        assert await queue.add("other", 3) == 3
        last_one = queue.add("busy", 4)
        assert not next_one.done()
        release.set()
        assert list(await asyncio.gather(first, next_one, last_one)) == [1, 2, 4]
    assert seen == [("busy", [1]), ("other", [3]), ("busy", [2, 4])]


async def test_limit_per_transaction_and_turns_for_other_slots() -> None:
    seen = []

    async def work(key: str, items: list[int]) -> list[int]:
        seen.append((key, len(items)))
        return items

    queue = KeyedBatch(work, width=1)
    futures = [queue.add("busy", n) for n in range(513)]
    futures.append(queue.add("other", 513))
    assert await asyncio.gather(*futures) == list(range(514))
    assert seen == [("busy", 512), ("other", 1), ("busy", 1)]


async def test_isolate_failure_and_cancelled_consumer_from_other_waiters() -> None:
    async def work(key: str, items: list[int]) -> list[int]:
        if items[0] == 0:
            raise LookupError(key)
        if items[0] == -1:
            return []
        if items[0] == -2:
            raise asyncio.CancelledError
        return items

    queue = KeyedBatch(work, width=1)
    failed = queue.add("lost", 0)
    cancelled = queue.add("good", 1)
    other = queue.add("good", 2)
    cancelled.cancel()
    async with asyncio.timeout(5):
        with pytest.raises(LookupError, match="lost"):
            await failed
        assert await other == 2
        with pytest.raises(RuntimeError, match="number of batch responses"):
            await queue.add("lost", -1)
        with pytest.raises(asyncio.CancelledError):
            await queue.add("lost", -2)
        assert await queue.add("lost", 9) == 9

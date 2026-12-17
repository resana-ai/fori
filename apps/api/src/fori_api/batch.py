"""Bounded, per-event-loop batches for simultaneous database operations."""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from functools import partial

_LIMIT = 512
type Entry[Item, Result] = tuple[Item, asyncio.Future[Result]]


def _check_length(actual: int, expected: int) -> None:
    if actual != expected:
        raise RuntimeError("Incorrect number of batch responses")


async def _execute[Item, Result](
    work: Callable[[list[Item]], Awaitable[list[Result]]],
    group: list[Entry[Item, Result]],
) -> None:
    try:
        results = await work([item for item, _ in group])
        _check_length(len(results), len(group))
    except asyncio.CancelledError:
        for _, future in group:
            future.cancel()
        raise
    except Exception as exc:
        for _, future in group:
            if not future.done():
                future.set_exception(exc)
        return
    for (_, future), result in zip(group, results, strict=True):
        if not future.done():
            future.set_result(result)


class Batch[Item, Result]:
    """Process requests already runnable this tick together, without a polling delay."""

    def __init__(self, work: Callable[[list[Item]], Awaitable[list[Result]]]) -> None:
        self._work = work
        self._pending: list[Entry[Item, Result]] = []
        self._running: set[asyncio.Task[None]] = set()

    def add(self, item: Item) -> asyncio.Future[Result]:
        loop = asyncio.get_running_loop()
        if not self._pending:
            loop.call_soon(self._dispatch)
        future: asyncio.Future[Result] = loop.create_future()
        self._pending.append((item, future))
        return future

    def _dispatch(self) -> None:
        group, self._pending = self._pending, []
        for start in range(0, len(group), _LIMIT):
            task = asyncio.create_task(_execute(self._work, group[start : start + _LIMIT]))
            self._running.add(task)
            task.add_done_callback(self._running.discard)


class KeyedBatch[Item, Result]:
    """One transaction per key at a time, with independent failure and bounded concurrency."""

    def __init__(
        self, work: Callable[[str, list[Item]], Awaitable[list[Result]]], width: int
    ) -> None:
        self._work = work
        self._width = max(1, width)
        self._pending: dict[str, deque[Entry[Item, Result]]] = {}
        self._ready: deque[str] = deque()
        self._running: set[asyncio.Task[None]] = set()
        self._scheduled = False

    def add(self, key: str, item: Item) -> asyncio.Future[Result]:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Result] = loop.create_future()
        if key not in self._pending:
            self._pending[key] = deque()
            self._ready.append(key)
            if not self._scheduled and len(self._running) < self._width:
                self._scheduled = True
                loop.call_soon(self._dispatch)
        self._pending[key].append((item, future))
        return future

    def _dispatch(self) -> None:
        self._scheduled = False
        while self._ready and len(self._running) < self._width:
            key = self._ready.popleft()
            task = asyncio.create_task(self._run(key))
            self._running.add(task)
            task.add_done_callback(partial(self._finish, key))

    async def _run(self, key: str) -> None:
        pending = self._pending[key]
        group = [pending.popleft() for _ in range(min(len(pending), _LIMIT))]
        await _execute(lambda items: self._work(key, items), group)

    def _finish(self, key: str, task: asyncio.Task[None]) -> None:
        self._running.discard(task)
        # Keep other keys moving even when a popular key has several batches waiting.
        if self._pending[key]:
            self._ready.append(key)
        else:
            del self._pending[key]
        self._dispatch()

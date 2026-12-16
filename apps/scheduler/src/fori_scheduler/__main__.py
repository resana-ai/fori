"""``python -m fori_scheduler``: run the loops until SIGTERM; health and metrics on :8000."""

import signal
import time

import anyio
import structlog
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from fori_api.db import create_sessionmaker
from fori_api.main import build_platform
from fori_api.settings import get_settings
from fori_common.logs import configure_logging
from fori_scheduler.loops import default_loops, tick

log = structlog.get_logger()


async def serve_health(port: int = 8000) -> None:
    """A minimal HTTP endpoint for probes and Prometheus (no web framework needed here)."""

    async def handle(stream: anyio.abc.SocketStream) -> None:
        async with stream:
            request = (await stream.receive(4096)).decode(errors="replace")
            path = request.split(" ")[1] if request.count(" ") >= 2 else "/"
            if path.startswith("/metrics"):
                body, kind = generate_latest(), CONTENT_TYPE_LATEST
            else:
                body, kind = b'{"status":"ok"}', "application/json"
            head = (
                f"HTTP/1.1 200 OK\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\n"
                "Connection: close\r\n\r\n"
            )
            await stream.send(head.encode() + body)

    listener = await anyio.create_tcp_listener(local_port=port)
    async with listener:
        await listener.serve(handle)


async def main() -> None:  # pragma: no cover - exercised in the compose e2e stack
    settings = get_settings()
    configure_logging(settings.log_level)
    engine, sessionmaker = create_sessionmaker(str(settings.database_url))
    platform = build_platform(settings)
    loops = default_loops()
    stop = anyio.Event()
    log.info("scheduler_started", loops=[loop.name for loop in loops])
    try:
        async with anyio.create_task_group() as tg:

            async def watch_signals() -> None:
                with anyio.open_signal_receiver(signal.SIGTERM, signal.SIGINT) as signals:
                    async for _ in signals:
                        stop.set()
                        return

            tg.start_soon(watch_signals)
            tg.start_soon(serve_health)
            while not stop.is_set():
                await tick(loops, sessionmaker, platform, time.monotonic())
                with anyio.move_on_after(1):
                    await stop.wait()
            tg.cancel_scope.cancel()
    finally:
        await platform.aclose()
        await engine.dispose()


def run() -> None:  # pragma: no cover
    anyio.run(main)


if __name__ == "__main__":  # pragma: no cover
    run()

"""``python -m fori_bot``: the webhook service on :8000."""

import uvicorn

from fori_bot.app import create_app
from fori_bot.settings import get_settings
from fori_common.logs import configure_logging


def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",  # noqa: S104 — container port
        port=8000,
        proxy_headers=True,
        access_log=False,
    )


if __name__ == "__main__":
    run()

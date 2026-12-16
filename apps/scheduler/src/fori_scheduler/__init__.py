"""fori-scheduler: the time-driven half of the booking engine (spec §4 ``fori-scheduler``)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("fori-scheduler")
except PackageNotFoundError:  # pragma: no cover - running from a source checkout without install
    __version__ = "0.0.0"

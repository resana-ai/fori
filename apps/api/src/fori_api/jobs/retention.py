"""Retention (04:00): anonymise people past ``not_hired_days`` (or 12 months after starting),
delete documents and voice files on schedule, expire pool consent, housekeeping."""

from fori_api.jobs import JobContext, run_job
from fori_api.services import privacy


async def job(ctx: JobContext) -> int:
    totals = await privacy.retention_sweep(ctx.sessionmaker, ctx.platform)
    return sum(totals.values())


if __name__ == "__main__":
    run_job("retention", job)

"""``python -m fori_api.jobs.schedule``: every scheduled job of this product, for a deployment
without Kubernetes. The Helm chart runs the same list as CronJobs; a test keeps the two equal."""

from fori_common.cron import Job, main

JOBS = (
    Job("deadlines", "30 0 * * *", ("fori_api.jobs.deadlines",)),
    Job("retention", "0 4 * * *", ("fori_api.jobs.retention",)),
    Job("digest", "30 7 * * *", ("fori_api.jobs.digest",)),
    Job("start-day", "0 12 * * *", ("fori_api.jobs.start_day",)),
    Job("offers", "*/5 * * * *", ("fori_api.jobs.offers",)),
    Job("transcripts", "*/10 * * * *", ("fori_api.jobs.transcripts",)),
    Job("documents", "7 * * * *", ("fori_api.jobs.documents",)),
    Job("outcomes", "17 * * * *", ("fori_api.jobs.outcomes",)),
    Job("publication-health", "27 * * * *", ("fori_api.jobs.publication_health",)),
    Job("metering", "37 * * * *", ("fori_api.jobs.metering",)),
    Job("sla", "47 8-18 * * 6,0,1,2,3", ("fori_api.jobs.sla",)),
    Job("fairness", "0 6 * * 6", ("fori_api.jobs.fairness",)),
    Job("weekly", "0 8 * * 6", ("fori_api.jobs.weekly",)),
    Job("pool", "0 10 1 * *", ("fori_api.jobs.pool",)),
)

if __name__ == "__main__":
    main(JOBS)

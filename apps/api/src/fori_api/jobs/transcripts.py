"""Voice notes waiting for Core ``ai`` (every 10 minutes): transcribe when it is back."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.decisions import Note


async def job(ctx: JobContext) -> int:
    async def work(session: AsyncSession, tenant_id: str) -> int:
        done = 0
        for note in (
            await session.scalars(
                select(Note).where(Note.transcript_status == "pending").limit(100)
            )
        ).all():
            text = await ctx.platform.transcribe_audio(file_id=note.voice_file_id or "")
            if text:
                note.body = (f"{note.body}\n" if note.body else "") + text
                note.transcript_status = "done"
                done += 1
        return done

    return await each_tenant(ctx, Note.tenant_id, work)


if __name__ == "__main__":
    run_job("transcripts", job)

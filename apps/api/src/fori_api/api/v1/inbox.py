"""Branch inbox («talk to a person» threads) and «my tasks» with due dates and snooze."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on

from fori_api import clock
from fori_api.access import Access, access
from fori_api.deps import TenantDB
from fori_api.errors import Problem
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, Slot
from fori_api.models.work import InboxMessage, InboxThread, Task
from fori_api.pagination import paginate, total_of
from fori_api.schemas.work import ReplyIn, TaskCompleteIn, TaskOut
from fori_api.services import messaging
from fori_api.services.common import get
from fori_api.services.events import audit
from fori_api.services.search import matches_key

router = APIRouter(tags=["inbox"], route_class=IdempotentRoute)

ManagerRead = Annotated[Access, Depends(access("fori.applications:read", "branch_manager"))]
Manager = Annotated[Access, Depends(access("fori.applications:write", "branch_manager"))]
Anyone = Annotated[Access, Depends(access("fori.applications:read", "shift_lead"))]

REPLY_TEMPLATES = {
    "address": "آدرس شعبه و لینک مسیر در پیام رزرو آمده است؛ اگر لازم است دوباره می‌فرستیم.",
    "documents": "مدارک را فقط از صفحه‌ی امن فوری که لینکش پیامک شده بفرستید، نه در چت.",
    "time": "زمان مصاحبه را می‌توانید از لینک پیگیری جابه‌جا کنید.",
    "thanks": "ممنون از پیامتان؛ همکاران شعبه پیگیری می‌کنند.",
}


async def _thread(session: Any, who: Access, thread_id: str, *, lock: bool = False) -> InboxThread:
    thread = await get(session, InboxThread, thread_id, lock=lock)
    if not (who.is_hq or who.can("branch_manager", thread.branch_id)):
        raise Problem(403, "branch-scope-denied", "Outside your branches")
    return thread


def _head(thread: InboxThread, applicant: str | None, branch: str | None) -> dict[str, Any]:
    return {
        "id": thread.id,
        "branch": {"id": thread.branch_id, "name": branch or ""},
        "application_id": thread.application_id,
        "first_name": applicant.split(" ")[0] if applicant else "",
        "channel": thread.channel,
        "status": thread.status,
        "assignee_id": thread.assignee_id,
        "sla_due_at": thread.sla_due_at,
        "overdue": thread.status == "open" and thread.sla_due_at < clock.now(),
        "last_message_at": thread.last_message_at,
        "escalated_at": thread.escalated_at,
    }


async def _names(session: Any, threads: Sequence[InboxThread]) -> dict[str, Any]:
    """thread id → (applicant's name, branch's name), with one query for all of them."""
    rows = await session.execute(
        select(InboxThread.id, Applicant.name, Branch.name)
        .outerjoin(Application, Application.id == InboxThread.application_id)
        .outerjoin(Applicant, Applicant.id == Application.applicant_id)
        .outerjoin(Branch, Branch.id == InboxThread.branch_id)
        .where(InboxThread.id.in_([t.id for t in threads]))
    )
    return {thread_id: (applicant, branch) for thread_id, applicant, branch in rows}


async def _full(session: Any, thread: InboxThread) -> dict[str, Any]:
    names = await _names(session, [thread])
    rows = await session.scalars(
        select(InboxMessage)
        .where(InboxMessage.thread_id == thread.id)
        .order_by(InboxMessage.created_at, InboxMessage.id)
    )
    return {
        **_head(thread, *names.get(thread.id, (None, None))),
        "messages": [
            {
                "id": m.id,
                "direction": m.direction,
                "body": m.body,
                "from_voice": m.from_voice,
                "author_id": m.author_id,
                "at": m.created_at,
            }
            for m in rows
        ],
    }


async def _rows(session: Any, rows: Sequence[InboxThread]) -> list[dict[str, Any]]:
    """Threads as the list shows them: two queries, however many there are."""
    if not rows:
        return []
    names = await _names(session, rows)
    last = await session.execute(
        select(InboxMessage.thread_id, func.left(InboxMessage.body, 80))
        .ext(distinct_on(InboxMessage.thread_id))
        .where(InboxMessage.thread_id.in_([t.id for t in rows]))
        .order_by(InboxMessage.thread_id, InboxMessage.created_at.desc(), InboxMessage.id.desc())
    )
    previews = {thread_id: body for thread_id, body in last}
    return [
        {
            **_head(t, *names.get(t.id, (None, None))),
            "preview": previews.get(t.id, ""),
        }
        for t in rows
    ]


@router.get(
    "/inbox",
    summary="Threads of your branches, newest activity first",
    description="The list keeps its array shape. Search branch names, codes and locations. "
    "Use X-Next-Cursor with the same filters for the next page. X-Total-Count covers only "
    "the caller's matching branches.",
    responses={
        200: {
            "headers": {
                "X-Next-Cursor": {"schema": {"type": "string"}},
                "X-Total-Count": {"schema": {"type": "integer"}},
            }
        }
    },
)
async def list_threads(
    session: TenantDB,
    who: ManagerRead,
    response: Response,
    status: Annotated[
        str, Query(pattern="^(open|answered|escalated|closed|overdue|all)$")
    ] = "open",
    branch_id: str | None = None,
    q: Annotated[
        str | None, Query(max_length=80, description="Branch name, code or location")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    rows_from: Annotated[int | None, Query(ge=1, le=1_000_000)] = None,
) -> list[dict[str, Any]]:
    if cursor and rows_from is not None:
        raise Problem(422, "validation-error", "Choose cursor or rows_from")
    stmt = select(InboxThread).where(InboxThread.tenant_id == who.tenant_id)
    scope = who.branches("branch_manager")
    if scope is not None:
        stmt = stmt.where(InboxThread.branch_id.in_(scope))
    if branch_id:
        stmt = stmt.where(InboxThread.branch_id == branch_id)
    if q and q.strip():
        branches = select(Branch.id).where(
            Branch.tenant_id == who.tenant_id, matches_key(q, Branch.search_text.expression)
        )
        stmt = stmt.where(InboxThread.branch_id.in_(branches))
    if status == "overdue":
        stmt = stmt.where(InboxThread.status == "open", InboxThread.sla_due_at < clock.now())
    elif status != "all":
        stmt = stmt.where(InboxThread.status == status)
    total = await total_of(session, stmt.with_only_columns(InboxThread.id))
    if rows_from:
        stmt = stmt.offset(rows_from - 1)
    rows, continuation = await paginate(
        session,
        stmt,
        created_at=InboxThread.last_message_at,
        id_=InboxThread.id,
        limit=limit,
        cursor=cursor,
    )
    response.headers["X-Total-Count"] = str(total)
    if continuation:
        response.headers["X-Next-Cursor"] = continuation
    return await _rows(session, rows)


@router.get("/inbox/{thread_id}", summary="One thread with its messages")
async def get_thread(thread_id: str, session: TenantDB, who: ManagerRead) -> dict[str, Any]:
    return await _full(session, await _thread(session, who, thread_id))


@router.post(
    "/inbox/{thread_id}/replies", status_code=201, summary="Reply (short template or text)"
)
async def reply(thread_id: str, body: ReplyIn, session: TenantDB, who: Manager) -> dict[str, Any]:
    thread = await _thread(session, who, thread_id, lock=True)
    if thread.status == "closed":
        raise Problem(409, "invalid-transition", "The thread is closed")
    text = body.text or REPLY_TEMPLATES[body.template or "thanks"]
    message = InboxMessage(
        id=new_id("imsg"),
        tenant_id=thread.tenant_id,
        thread_id=thread.id,
        direction="out",
        author_id=who.user_id,
        body=text,
    )
    session.add(message)
    thread.status = "answered"
    thread.assignee_id = thread.assignee_id or who.user_id
    thread.last_message_at = clock.now()
    application = await get(session, Application, thread.application_id)
    await messaging.queue(
        session,
        application=application,
        kind="inbox_reply",
        variables={"body": text},
        key=f"{message.id}:reply",
        ref_id=thread.id,
        channel=thread.channel,
    )
    return await _full(session, thread)


@router.post("/inbox/{thread_id}/close", summary="Close the thread")
async def close_thread(thread_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    thread = await _thread(session, who, thread_id, lock=True)
    thread.status = "closed"
    return (await _rows(session, [thread]))[0]


# --- tasks --------------------------------------------------------------------------------------


def _task_out(task: Task) -> TaskOut:
    now = clock.now()
    return TaskOut(
        id=task.id,
        kind=task.kind,
        ref=task.ref,
        title=task.title,
        branch_id=task.branch_id,
        assignee_id=task.assignee_id,
        due_at=task.due_at,
        status=task.status,
        overdue=task.status in ("open", "snoozed") and task.due_at < now,
        snoozed_until=task.snoozed_until,
        data=task.data,
    )


@router.get("/tasks", tags=["tasks"], summary="My tasks: assigned to me, or open in my branches")
async def list_tasks(
    session: TenantDB,
    who: Anyone,
    status: Annotated[str, Query(pattern="^(open|done|all)$")] = "open",
) -> list[TaskOut]:
    stmt = select(Task)
    if status == "open":
        stmt = stmt.where(Task.status.in_(("open", "snoozed")))
    elif status == "done":
        stmt = stmt.where(Task.status == "done")
    scope = who.branches("branch_manager")
    mine = Task.assignee_id == who.user_id
    if who.is_hq:
        stmt = stmt.where(or_(mine, Task.assignee_id.is_(None)))
    elif scope is not None:
        stmt = stmt.where(
            or_(mine, (Task.assignee_id.is_(None) & Task.branch_id.in_(scope or {""})))
        )
    rows = (await session.scalars(stmt.order_by(Task.due_at).limit(300))).all()
    now = clock.now()
    return [
        _task_out(t)
        for t in rows
        if not (t.status == "snoozed" and t.snoozed_until and t.snoozed_until > now)
    ]


async def _task(session: Any, who: Access, task_id: str) -> Task:
    task = await get(session, Task, task_id, lock=True)
    allowed = (
        task.assignee_id == who.user_id
        or (task.assignee_id is None and who.is_hq)
        or (task.branch_id is not None and who.can("branch_manager", task.branch_id))
    )
    if not allowed:
        raise Problem(403, "forbidden", "Not your task")
    return task


@router.post("/tasks/{task_id}/complete", tags=["tasks"], summary="Done")
async def complete_task(
    task_id: str, body: TaskCompleteIn, session: TenantDB, who: Anyone
) -> TaskOut:
    task = await _task(session, who, task_id)
    if task.status == "done":
        return _task_out(task)
    if task.kind == "call_applicant" and task.data.get("booking_id"):
        await session.execute(
            update(Booking)
            .where(
                Booking.id == task.data["booking_id"],
                Booking.application_id == task.ref,
                Booking.slot_id.in_(select(Slot.id).where(Slot.branch_id == task.branch_id)),
            )
            .values(call_flag=False)
        )
        audit(
            session,
            who.principal,
            tenant_id=who.tenant_id,
            action="applicant.follow_up_completed",
            target=task.id,
        )
    task.status = "done"
    task.completed_by = who.user_id
    task.completed_at = clock.now()
    task.snoozed_until = None
    if body.note:
        task.data = {**task.data, "note": body.note}
    return _task_out(task)


@router.post("/tasks/{task_id}/snooze", tags=["tasks"], summary="Snooze for one day")
async def snooze_task(task_id: str, session: TenantDB, who: Anyone) -> TaskOut:
    task = await _task(session, who, task_id)
    task.status = "snoozed"
    task.snoozed_until = clock.now() + timedelta(days=1)
    task.due_at = max(task.due_at, task.snoozed_until)
    return _task_out(task)

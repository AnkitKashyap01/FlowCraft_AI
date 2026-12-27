import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from flowcraft.core.config import Settings
from flowcraft.db.models import new_id
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.models import OutboxEvent, Run, utcnow
from flowcraft.orchestration.store import TERMINAL, dispatch_due_schedules

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Delivery:
    id: str
    kind: str
    run_id: str
    lease: str
    attempts: int
    event_key: str


def claim(sessions: sessionmaker) -> list[Delivery]:
    now = utcnow()
    with sessions.begin() as db:
        rows = db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.delivered_at.is_(None), OutboxEvent.available_at <= now)
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(16)
            .with_for_update(skip_locked=True)
        ).all()
        claimed = []
        for row in rows:
            row.attempts += 1
            row.lease = new_id()
            row.available_at = now + timedelta(seconds=60)
            claimed.append(
                Delivery(row.id, row.kind, row.run_id, row.lease, row.attempts, row.event_key)
            )
        return claimed


def acknowledge(sessions: sessionmaker, delivery: Delivery, *, delivered: bool) -> None:
    with sessions.begin() as db:
        event = db.scalar(
            select(OutboxEvent).where(OutboxEvent.id == delivery.id).with_for_update()
        )
        if event is None or event.lease != delivery.lease:
            return
        event.lease = None
        if delivered:
            event.delivered_at = utcnow()
        else:
            event.available_at = utcnow() + timedelta(
                seconds=min(60, 2 ** min(delivery.attempts, 6))
            )


def is_terminal(sessions: sessionmaker, run_id: str) -> bool:
    with sessions() as db:
        run = db.get(Run, run_id)
        return run is None or run.status in TERMINAL


async def deliver(
    client: Client, sessions: sessionmaker, settings: Settings, event: Delivery
) -> None:
    workflow_id = "flowcraft:" + event.run_id
    success = False
    try:
        async with asyncio.timeout(15):
            if event.kind == "run_start":
                if not await asyncio.to_thread(is_terminal, sessions, event.run_id):
                    await client.start_workflow(
                        Interpreter.run,
                        event.run_id,
                        id=workflow_id,
                        task_queue=settings.temporal_workflow_queue,
                        id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                    )
            elif event.kind == "run_cancel":
                await client.get_workflow_handle(workflow_id).cancel()
            elif event.kind == "approval_decision":
                if not await asyncio.to_thread(is_terminal, sessions, event.run_id):
                    await client.get_workflow_handle(workflow_id).signal(
                        Interpreter.approval_decision, event.event_key
                    )
            else:
                raise RuntimeError("Unknown outbox event type")
        success = True
    except WorkflowAlreadyStartedError:
        success = True
    except RPCError as error:
        if event.kind == "run_cancel" and error.status == RPCStatusCode.NOT_FOUND:
            success = await asyncio.to_thread(is_terminal, sessions, event.run_id)
        if not success:
            log.warning(
                "Temporal dispatch will retry", extra={"run_id": event.run_id, "kind": event.kind}
            )
    except TimeoutError:
        log.warning(
            "Temporal dispatch timed out", extra={"run_id": event.run_id, "kind": event.kind}
        )
    await asyncio.to_thread(acknowledge, sessions, event, delivered=success)


def schedule_tick(sessions: sessionmaker) -> None:
    with sessions() as db:
        dispatch_due_schedules(db)


async def relay(client: Client, sessions: sessionmaker, settings: Settings) -> None:
    while True:
        try:
            await asyncio.to_thread(schedule_tick, sessions)
            batch = await asyncio.to_thread(claim, sessions)
            if batch:
                await asyncio.gather(
                    *(deliver(client, sessions, settings, event) for event in batch)
                )
        except Exception as error:
            log.error("Outbox iteration failed", extra={"error_type": type(error).__name__})
        await asyncio.sleep(0.5)

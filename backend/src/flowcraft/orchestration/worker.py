import asyncio
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from flowcraft.core.config import Settings
from flowcraft.db.session import database_sessions
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.relay import relay
from flowcraft.orchestration.startup import wait_for_work


async def run_worker(settings: Settings, pool: str) -> None:
    if pool != "workflow":
        await wait_for_work(settings, pool)
        return

    client = await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
    sessions = database_sessions(settings)
    handlers = RunActivities(sessions)
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            worker = Worker(
                client,
                task_queue=settings.temporal_workflow_queue,
                workflows=[Interpreter],
                activities=[handlers.plan, handlers.step, handlers.skip, handlers.finish],
                activity_executor=executor,
                max_concurrent_activities=8,
            )
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(worker.run())
                tasks.create_task(relay(client, sessions, settings))
    finally:
        sessions.kw["bind"].dispose()

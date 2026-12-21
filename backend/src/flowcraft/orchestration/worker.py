import asyncio
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from flowcraft.ai.activities import AgentActivities
from flowcraft.connectors.activities import ConnectorActivities
from flowcraft.core.config import Settings
from flowcraft.db.session import database_sessions
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.controls import ControlActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.relay import relay


async def run_worker(settings: Settings, pool: str) -> None:
    client = await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
    sessions = database_sessions(settings)
    handlers = RunActivities(sessions, settings)
    controls = ControlActivities(sessions, settings)
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            if pool == "ai":
                agents = AgentActivities(sessions, settings)
                await Worker(
                    client,
                    task_queue=settings.temporal_ai_queue,
                    activities=[agents.step],
                    activity_executor=executor,
                    max_concurrent_activities=8,
                ).run()
                return
            if pool == "connectors":
                connectors = ConnectorActivities(sessions, settings)
                await Worker(
                    client,
                    task_queue=settings.temporal_connector_queue,
                    activities=[connectors.execute],
                    activity_executor=executor,
                    max_concurrent_activities=8,
                ).run()
                return
            worker = Worker(
                client,
                task_queue=settings.temporal_workflow_queue,
                workflows=[Interpreter],
                activities=[
                    handlers.plan,
                    handlers.step,
                    handlers.skip,
                    handlers.finish,
                    controls.execute,
                    controls.resume,
                ],
                activity_executor=executor,
                max_concurrent_activities=8,
            )
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(worker.run())
                tasks.create_task(relay(client, sessions, settings))
    finally:
        sessions.kw["bind"].dispose()

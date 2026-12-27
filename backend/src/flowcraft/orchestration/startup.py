import asyncio
from datetime import timedelta

from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

from flowcraft.core.config import Settings


async def initialize_namespace(settings: Settings) -> None:
    deadline = asyncio.get_running_loop().time() + 120
    while True:
        try:
            async with asyncio.timeout(5):
                client = await Client.connect(settings.temporal_address)
            break
        except (RuntimeError, TimeoutError):
            if asyncio.get_running_loop().time() >= deadline:
                raise
            await asyncio.sleep(2)

    try:
        await client.workflow_service.register_namespace(
            RegisterNamespaceRequest(
                namespace=settings.temporal_namespace,
                workflow_execution_retention_period=timedelta(days=7),
            )
        )
    except RPCError as error:
        if error.status != RPCStatusCode.ALREADY_EXISTS:
            raise


async def wait_for_work(settings: Settings, pool: str) -> None:
    client = await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
    await client.workflow_service.describe_namespace(
        DescribeNamespaceRequest(namespace=settings.temporal_namespace)
    )
    print(f"Temporal namespace ready for the {pool} worker pool.", flush=True)
    # Execution handlers are registered with their respective pools as the runtime lands.
    await asyncio.Event().wait()

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

from flowcraft.orchestration.wire import FinishRequest, Plan, PlannedStep, StepOutcome, StepRequest

DB_TIMEOUT = timedelta(seconds=20)
DB_RETRIES = RetryPolicy(maximum_attempts=5)


@workflow.defn(name="flowcraft.graph.v1")
class Interpreter:
    @workflow.run
    async def run(self, run_id: str) -> None:
        try:
            plan = await workflow.execute_activity(
                "flowcraft.plan",
                run_id,
                result_type=Plan,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRIES,
            )
            if not plan.steps:
                return
            finish = await self.traverse(run_id, plan)
        except asyncio.CancelledError:
            await self.finish(FinishRequest(run_id, "canceled"))
            raise
        except ActivityError:
            finish = FinishRequest(run_id, "failed", "execution_unavailable")
        await self.finish(finish)

    async def traverse(self, run_id: str, plan: Plan) -> FinishRequest:
        pending = {step.node_id: step for step in plan.steps}
        outgoing = {(source, port) for step in plan.steps for source, port in step.incoming}
        outcomes: dict[str, StepOutcome] = {}
        unhandled = False
        while pending:
            ready = [
                step
                for step in pending.values()
                if all(source in outcomes for source, _ in step.incoming)
            ][:8]
            if not ready:
                return FinishRequest(run_id, "failed", "invalid_execution_plan")
            results = await asyncio.gather(
                *[self.run_step(run_id, step, outcomes, unhandled) for step in ready]
            )
            for step, outcome in zip(ready, results, strict=True):
                if outcome.review_required:
                    return FinishRequest(run_id, "needs_review")
                if outcome.aborted:
                    return FinishRequest(run_id, "canceled")
                outcomes[step.node_id] = outcome
                pending.pop(step.node_id)
                if outcome.port == "error" and (step.node_id, "error") not in outgoing:
                    unhandled = True
        return (
            FinishRequest(run_id, "failed", "node_failed")
            if unhandled
            else FinishRequest(run_id, "succeeded")
        )

    async def run_step(
        self,
        run_id: str,
        step: PlannedStep,
        outcomes: dict[str, StepOutcome],
        force_skip: bool,
    ) -> StepOutcome:
        parents = [source for source, port in step.incoming if outcomes[source].port == port]
        request = StepRequest(run_id, step.node_id, list(dict.fromkeys(parents)))
        if force_skip or (step.incoming and not parents):
            await workflow.execute_activity(
                "flowcraft.skip",
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRIES,
            )
            return StepOutcome(None)
        return await workflow.execute_activity(
            step.handler,
            request,
            task_queue=step.queue,
            activity_id="node:" + step.node_id,
            result_type=StepOutcome,
            start_to_close_timeout=timedelta(seconds=step.timeout_seconds),
            retry_policy=RetryPolicy(maximum_attempts=step.attempts),
        )

    @staticmethod
    async def finish(finish: FinishRequest) -> None:
        await workflow.execute_activity(
            "flowcraft.finish",
            finish,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRIES,
        )

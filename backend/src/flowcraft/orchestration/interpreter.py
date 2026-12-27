import asyncio
from datetime import datetime, timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

from flowcraft.orchestration.wire import FinishRequest, Plan, PlannedStep, StepOutcome, StepRequest

DB_TIMEOUT = timedelta(seconds=20)
DB_RETRIES = RetryPolicy(maximum_attempts=5)


@workflow.defn(name="flowcraft.graph.v1")
class Interpreter:
    def __init__(self):
        self.approvals: set[str] = set()

    @workflow.signal
    def approval_decision(self, approval_id: str) -> None:
        self.approvals.add(approval_id)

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
            if plan.timeout_seconds is None:
                finish = await self.traverse(run_id, plan)
            else:
                async with asyncio.timeout(plan.timeout_seconds):
                    finish = await self.traverse(run_id, plan)
        except TimeoutError:
            finish = FinishRequest(run_id, "failed", "workflow_timed_out")
        except asyncio.CancelledError:
            await self.finish(FinishRequest(run_id, "canceled"))
            raise
        except ActivityError:
            finish = FinishRequest(run_id, "failed", "execution_unavailable")
        await self.finish(finish)

    async def traverse(self, run_id: str, plan: Plan) -> FinishRequest:
        pending = {step.node_id: step for step in plan.steps if step.node_id not in plan.reused}
        outgoing = {(source, port) for step in plan.steps for source, port in step.incoming}
        outcomes = {
            node_id: StepOutcome(port, routes=routes)
            for node_id, (port, routes) in plan.reused.items()
        }
        unhandled = False
        while pending:
            ready = [
                step
                for step in pending.values()
                if all(source in outcomes for source, _ in step.incoming)
                and (not step.join_split or step.join_split in outcomes)
            ][: plan.max_concurrency]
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
                if (
                    outcome.port == "error"
                    and (step.node_id, "error") not in outgoing
                    and not step.branch_member
                ):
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
        parents = [
            source
            for source, port in step.incoming
            if outcomes[source].port == port or port in outcomes[source].routes
        ]
        join_activated = step.join_split and bool(outcomes[step.join_split].routes)
        request = StepRequest(run_id, step.node_id, list(dict.fromkeys(parents)))
        if force_skip or (step.incoming and not parents and not join_activated):
            await workflow.execute_activity(
                "flowcraft.skip",
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRIES,
            )
            return StepOutcome(None)
        outcome = await workflow.execute_activity(
            step.handler,
            request,
            task_queue=step.queue,
            activity_id="node:" + step.node_id,
            result_type=StepOutcome,
            start_to_close_timeout=timedelta(seconds=step.timeout_seconds),
            retry_policy=RetryPolicy(maximum_attempts=step.attempts),
        )

        while outcome.resume_at or outcome.child_ids or outcome.tool_node_id:
            if outcome.tool_node_id:
                await workflow.execute_activity(
                    "flowcraft.connector",
                    StepRequest(run_id, outcome.tool_node_id, []),
                    task_queue=outcome.tool_queue,
                    result_type=StepOutcome,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=3),
                )
            elif outcome.child_ids:
                for index in range(0, len(outcome.child_ids), outcome.concurrency):
                    await asyncio.gather(
                        *(
                            workflow.execute_child_workflow(
                                Interpreter.run,
                                child_id,
                                id="flowcraft:" + child_id,
                                parent_close_policy=workflow.ParentClosePolicy.REQUEST_CANCEL,
                            )
                            for child_id in outcome.child_ids[index : index + outcome.concurrency]
                        ),
                        return_exceptions=True,
                    )
            else:
                until = datetime.fromisoformat(outcome.resume_at)
                duration = max(timedelta(milliseconds=250), until - workflow.now())
                if outcome.approval_id:
                    approval_id = outcome.approval_id
                    try:
                        await workflow.wait_condition(
                            lambda required=approval_id: required in self.approvals,
                            timeout=duration,
                        )
                    except TimeoutError:
                        pass
                    self.approvals.discard(approval_id)
                else:
                    await workflow.sleep(duration)
            outcome = await workflow.execute_activity(
                "flowcraft.agent" if step.handler == "flowcraft.agent" else "flowcraft.resume",
                request,
                task_queue=step.queue,
                result_type=StepOutcome,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRIES,
            )
        return outcome

    @staticmethod
    async def finish(finish: FinishRequest) -> None:
        await workflow.execute_activity(
            "flowcraft.finish",
            finish,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRIES,
        )

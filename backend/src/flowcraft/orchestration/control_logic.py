from collections import defaultdict
from operator import eq, ge, gt, le, lt, ne

import httpx

from flowcraft.api.errors import ApiError
from flowcraft.core.config import Settings
from flowcraft.workflows.mapping import MappingError, resolve_inputs

CONTROL_TYPES = frozenset(
    {
        "if",
        "filter",
        "set_fields",
        "for_each",
        "parallel_split",
        "join",
        "wait",
        "approval",
        "subworkflow",
        "code",
    }
)
RELATIONS = {"eq": eq, "ne": ne, "gt": gt, "gte": ge, "lt": lt, "le": le}


def current_input(parents: list[str], outputs: dict):
    chosen = {key: outputs[key] for key in parents}
    if len(chosen) != 1:
        return chosen
    output = next(iter(chosen.values()))
    if isinstance(output, dict):
        item = output.get("record", output.get("payload"))
        if isinstance(item, dict):
            return {**item, **output}
    return output


def evaluate_condition(condition: dict, incoming, outputs) -> bool:
    operator = condition["op"]
    try:
        left = resolve_inputs(condition["left"], incoming, outputs)
    except MappingError:
        if operator == "exists":
            return False
        raise
    if operator == "exists":
        return left is not None
    right = resolve_inputs(condition.get("right"), incoming, outputs)
    if operator == "contains":
        if isinstance(left, (list, dict, str)):
            try:
                return right in left
            except TypeError as error:
                raise MappingError("The condition received incompatible types.") from error
        raise MappingError("Contains needs a string, object, or list.")
    if operator in {"eq", "ne"} and isinstance(left, bool) != isinstance(right, bool):
        return operator == "ne"
    try:
        return RELATIONS[operator](left, right)
    except TypeError as error:
        raise MappingError("The condition received incompatible types.") from error


def reachable(start: str, successors: dict, *, stop: str | None = None) -> set[str]:
    seen = set()
    pending = [start]
    while pending:
        current = pending.pop()
        if current != stop and current not in seen:
            seen.add(current)
            pending.extend(successors.get(current, ()))
    return seen


def graph_paths(graph) -> tuple[dict, dict]:
    successors = defaultdict(list)
    predecessors = defaultdict(list)
    for edge in graph.edges:
        successors[edge.source].append(edge.target)
        predecessors[edge.target].append(edge.source)
    return successors, predecessors


def test_pins(graph, mode: str) -> dict:
    from flowcraft.workflows.catalog import OPERATIONS

    if mode not in {"draft", "retry"}:
        return {}
    return {
        node.id: graph.pinned_data[node.id]
        for node in graph.nodes
        if node.id in graph.pinned_data
        and not node.disabled
        and (operation := OPERATIONS.get((node.type, node.version, node.operation)))
        and "main" in operation.output_ports(node)
    }


def code_transform(settings: Settings, config: dict):
    if not settings.code_runner_token:
        raise ApiError(503, "code_runner_needs_setup", "Configure the Code runner token.")
    token = settings.code_runner_token.get_secret_value()
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            response = client.post(
                settings.code_runner_url.rstrip("/") + "/evaluate",
                headers={"X-Runner-Token": token},
                json=config,
            )
        payload = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise ApiError(502, "code_runner_unavailable", "The Code runner is unavailable.") from error
    if response.is_success and isinstance(payload, dict) and "result" in payload:
        return payload["result"]
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict) and isinstance(error.get("code"), str):
        raise ApiError(422, error["code"], str(error.get("message", "The transformation failed.")))
    raise ApiError(422, "code_execution_failed", "The transformation could not be completed.")

from collections import defaultdict, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from croniter import croniter
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import ValidationError

from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.operation import Operation
from flowcraft.workflows.schemas import Graph, Node, Reference, Requirement, ValidationReport

BindingCheck = Callable[[Node, Operation], list[Requirement]]
ERROR_SCHEMA = {
    "properties": {
        "code": {"type": "string"},
        "message": {"type": "string"},
        "retryable": {"type": "boolean"},
    }
}


OutgoingEdges = dict[str, list[tuple[str, str]]]
NodeSets = dict[str, set[str]]


@dataclass
class _ValidatedConnections:
    predecessors: NodeSets
    outgoing: OutgoingEdges
    requirements: list[Requirement]


@dataclass
class _IncomingPaths:
    ancestors: NodeSets
    available: NodeSets
    outgoing: OutgoingEdges


def references(value, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], dict]]:
    if isinstance(value, dict):
        if "$ref" in value:
            yield path, value
        else:
            for key, item in value.items():
                yield from references(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from references(item, (*path, str(index)))


def schema_references(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"$ref", "$dynamicRef", "$recursiveRef"}:
                yield item
            else:
                yield from schema_references(item)
    elif isinstance(value, list):
        for item in value:
            yield from schema_references(item)


def config_issues(node: Node, operation: Operation) -> Iterator[Requirement]:
    try:
        operation.mapped_config.model_validate(node.config)
    except ValidationError as error:
        grouped = defaultdict(list)
        for issue in error.errors(include_input=False, include_context=False, include_url=False):
            grouped[issue["loc"][0]].append(issue)
        for field, issues in grouped.items():
            issue = issues[0]
            code = "missing_input" if issue["type"] == "missing" else "invalid_input"
            yield Requirement(code=code, node_id=node.id, field=str(field), message=issue["msg"])

    config = node.config
    if operation.category == "trigger":
        for path, _ in references(config):
            yield Requirement(
                code="trigger_requires_literal",
                node_id=node.id,
                field=".".join(path),
                message="Trigger settings must be configured before the workflow starts.",
            )
    if node.type == "schedule_trigger":
        cron = config.get("cron")
        if isinstance(cron, str) and (len(cron.split()) != 5 or not croniter.is_valid(cron)):
            yield Requirement(
                code="invalid_cron",
                node_id=node.id,
                field="cron",
                message="Enter a valid five-field cron schedule.",
            )
    if node.type == "wait":
        time_field = {"duration": "seconds", "until": "resume_at"}.get(str(config.get("mode")))
        if time_field and config.get(time_field) is None:
            yield Requirement(
                code="missing_input",
                node_id=node.id,
                field=time_field,
                message=f"Set {time_field} for this wait mode.",
            )
    if node.type == "parallel_split":
        branches = operation.output_ports(node)
        if len(branches) != len(set(branches)) or "error" in branches:
            yield Requirement(
                code="invalid_branches",
                node_id=node.id,
                field="branches",
                message="Branch names must be unique and cannot use the reserved error port.",
            )
    if node.type == "ai_agent" and isinstance(schema := config.get("output_schema"), dict):
        try:
            if any(
                not isinstance(item, str) or not item.startswith("#/")
                for item in schema_references(schema)
            ):
                raise SchemaError("Only local schema references are supported.")
            Draft202012Validator.check_schema(schema)
            if schema.get("type") != "object":
                raise SchemaError("The output must be an object.")
        except SchemaError:
            yield Requirement(
                code="invalid_output_schema",
                node_id=node.id,
                field="output_schema",
                message="Provide a valid JSON Schema for an object output.",
            )


def binding_issues(node: Node, operation: Operation) -> list[Requirement]:
    if operation.credential and not (
        node.type == "http_request" and node.config.get("auth") == "none"
    ):
        return [
            Requirement(
                code="connection_required" if not node.connection_id else "connection_unavailable",
                node_id=node.id,
                field="connection_id",
                message=f"Select a usable {operation.credential} connection for this operation.",
            )
        ]
    if node.type == "webhook_trigger":
        return [
            Requirement(
                code="signing_connection_unavailable",
                node_id=node.id,
                field="signing_connection_id",
                message="Select an available webhook signing credential.",
            )
        ]
    if node.type in {"subworkflow", "for_each"}:
        field = "body_workflow_version_id" if node.type == "for_each" else "workflow_version_id"
        return [
            Requirement(
                code="version_unavailable",
                node_id=node.id,
                field=field,
                message="Select a published workflow version in this workspace.",
            )
        ]
    if node.type == "approval":
        return [
            Requirement(
                code="reviewers_unavailable",
                node_id=node.id,
                field="reviewer_user_ids",
                message="Select reviewers with access to this workspace.",
            )
        ]
    return []


def schema_at(schema: dict, path: tuple[str, ...], definitions: dict) -> list[dict]:
    if not isinstance(schema, dict):
        return [{}] if schema is not False else []
    if ref := schema.get("$ref"):
        return schema_at(definitions.get(ref.rsplit("/", 1)[-1], {}), path, definitions)
    if options := schema.get("anyOf") or schema.get("oneOf"):
        return [result for option in options for result in schema_at(option, path, definitions)]
    if not path:
        return [schema]
    part, *remaining = path
    if schema.get("type") == "array":
        return (
            schema_at(schema.get("items", {}), tuple(remaining), definitions)
            if part.isdigit()
            else []
        )
    if schema.get("type") not in {None, "object"}:
        return []
    properties = schema.get("properties", {})
    if part in properties:
        return schema_at(properties[part], tuple(remaining), definitions)
    if schema.get("additionalProperties", True) is False:
        return []
    return schema_at(schema.get("additionalProperties", {}), tuple(remaining), definitions)


def compatible(actual: list[dict], expected: list[dict]) -> bool:
    source = {schema.get("type") for schema in actual}
    # Reference objects are transport syntax. Only the literal type is a target.
    target = {
        schema.get("type") for schema in expected if "$ref" not in schema.get("properties", {})
    }
    if not target or None in source or None in target:
        return True
    if "integer" in source:
        source.add("number")
    return bool(source & target)


def validate_graph(graph: Graph, check_binding: BindingCheck = binding_issues) -> ValidationReport:
    issues: list[Requirement] = []

    def issue(code: str, message: str, node_id: str | None = None, field: str | None = None):
        issues.append(Requirement(code=code, message=message, node_id=node_id, field=field))

    nodes: dict[str, Node] = {}
    operations: dict[str, Operation] = {}
    for node in graph.nodes:
        if node.id == "input":
            issue(
                "reserved_node_id",
                "The name input is reserved for the current node input.",
                node.id,
            )
        if node.id in nodes:
            issue("duplicate_node", "Each node needs a unique ID.", node.id)
            continue
        nodes[node.id] = node
        operation = OPERATIONS.get((node.type, node.version, node.operation))
        if operation is None:
            issue(
                "unknown_operation",
                "Choose a supported node type, version, and operation.",
                node.id,
            )
            continue
        operations[node.id] = operation
        if node.disabled:
            if operation.category != "connector" and node.type not in {"code", "set_fields"}:
                issue("disable_unsupported", "Only ordinary actions can be disabled.", node.id)
        else:
            if node.type == "schedule_trigger" and graph.settings.timezone:
                node = node.model_copy(
                    update={"config": {**node.config, "timezone": graph.settings.timezone}}
                )
            issues.extend(config_issues(node, operation))
            issues.extend(check_binding(node, operation))

    for node_id in graph.layout.keys() - nodes.keys():
        issue("unknown_layout_node", "Remove the position for the missing node.", node_id)

    triggers = {
        node_id for node_id, operation in operations.items() if operation.category == "trigger"
    }
    if len(triggers) != 1:
        issue("trigger_count", "A workflow must have exactly one trigger.")

    connections = _validate_connections(graph, nodes, operations, triggers)
    issues.extend(connections.requirements)
    try:
        order = list(TopologicalSorter(connections.predecessors).static_order())
    except CycleError:
        issue("cycle", "Remove the connections forming a cycle.")
        return ValidationReport(ready=False, requirements=issues)

    reachable = _reachable_nodes(triggers, connections.outgoing)
    for node_id in nodes.keys() - reachable:
        issue("unreachable_node", "Connect this node to the trigger.", node_id)

    paths = _find_incoming_paths(order, connections.predecessors, connections.outgoing)
    for node_id, node in nodes.items():
        if node.disabled:
            if sum(edge.target == node_id for edge in graph.edges) != 1:
                issue(
                    "disabled_step_input",
                    "A disabled step needs exactly one incoming connection.",
                    node_id,
                )
            continue
        issues.extend(_parallel_requirements(node, nodes, operations.get(node_id), paths))
        if node_id in operations:
            issues.extend(_mapping_requirements(node, nodes, operations, paths))

    return ValidationReport(ready=not issues, requirements=issues)


def _validate_connections(
    graph: Graph, nodes: dict[str, Node], operations: dict[str, Operation], triggers: set[str]
) -> _ValidatedConnections:
    predecessors: dict[str, set[str]] = {node_id: set() for node_id in nodes}
    outgoing: dict[str, list[tuple[str, str]]] = defaultdict(list)
    requirements: list[Requirement] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for edge in graph.edges:
        key = (edge.source, edge.port, edge.target)
        if key in seen_edges:
            requirements.append(
                Requirement(
                    code="duplicate_edge",
                    message="Remove the duplicate connection.",
                    node_id=edge.source,
                )
            )
            continue
        seen_edges.add(key)
        if edge.source not in nodes or edge.target not in nodes:
            requirements.append(
                Requirement(
                    code="missing_edge_node",
                    message="Both ends of a connection must reference existing nodes.",
                    node_id=edge.source,
                )
            )
            continue
        operation = operations.get(edge.source)
        if operation is None or edge.port not in operation.output_ports(nodes[edge.source]):
            requirements.append(
                Requirement(
                    code="invalid_port",
                    message=f"Output port {edge.port} is unavailable.",
                    node_id=edge.source,
                    field="port",
                )
            )
            continue
        if edge.target in triggers:
            requirements.append(
                Requirement(
                    code="trigger_has_input",
                    message="A trigger cannot receive a connection.",
                    node_id=edge.target,
                )
            )
            continue
        predecessors[edge.target].add(edge.source)
        outgoing[edge.source].append((edge.port, edge.target))

    return _ValidatedConnections(predecessors, outgoing, requirements)


def _reachable_nodes(triggers: set[str], outgoing: OutgoingEdges) -> set[str]:
    reachable = set()
    pending = deque(triggers)
    while pending:
        node_id = pending.popleft()
        if node_id not in reachable:
            reachable.add(node_id)
            pending.extend(target for _, target in outgoing[node_id])
    return reachable


def _find_incoming_paths(
    order: list[str], predecessors: NodeSets, outgoing: OutgoingEdges
) -> _IncomingPaths:
    ancestors: dict[str, set[str]] = {}
    available: dict[str, set[str]] = {}
    for node_id in order:
        parents = predecessors[node_id]
        ancestors[node_id] = set().union(*(ancestors[parent] | {parent} for parent in parents))
        parent_paths = [available[parent] | {parent} for parent in parents]
        available[node_id] = set.intersection(*parent_paths) if parent_paths else set()
    return _IncomingPaths(ancestors, available, outgoing)


def _parallel_requirements(
    node: Node, nodes: dict[str, Node], operation: Operation | None, paths: _IncomingPaths
) -> Iterator[Requirement]:
    node_id = node.id
    if node.type == "parallel_split":
        join_id = node.config.get("join_node_id")
        join = nodes.get(join_id) if isinstance(join_id, str) else None
        if not join or join.type != "join" or join.config.get("split_node_id") != node_id:
            yield Requirement(
                code="split_join_pair",
                message="Select a Join node paired with this split.",
                node_id=node_id,
                field="join_node_id",
            )
        else:
            for port in operation.output_ports(node) if operation else ():
                targets = [
                    target for output_port, target in paths.outgoing[node_id] if output_port == port
                ]
                if not targets or any(
                    target != join.id and target not in paths.ancestors[join.id]
                    for target in targets
                ):
                    yield Requirement(
                        code="branch_missing_join",
                        message=f"Connect the {port} branch to the paired Join.",
                        node_id=node_id,
                        field="branches",
                    )
    if node.type == "join":
        split_id = node.config.get("split_node_id")
        if (
            not isinstance(split_id, str)
            or split_id not in paths.ancestors[node_id]
            or (
                nodes[split_id].type != "parallel_split"
                or nodes[split_id].config.get("join_node_id") != node_id
            )
        ):
            yield Requirement(
                code="split_join_pair",
                message="Select the upstream Parallel Split paired with this join.",
                node_id=node_id,
                field="split_node_id",
            )


def _mapping_requirements(
    node: Node, nodes: dict[str, Node], operations: dict[str, Operation], paths: _IncomingPaths
) -> Iterator[Requirement]:
    node_id = node.id
    target_schema = operations[node_id].mapped_config.model_json_schema()
    for path, reference in references(node.config):
        if node.type == "ai_agent" and path[:1] == ("output_schema",):
            continue
        field = ".".join(path)
        try:
            source_id, *parts = Reference.model_validate(reference).path.split(".")
        except ValidationError:
            yield Requirement(
                code="invalid_reference",
                message="Use a reference like input.field or node_id.field.",
                node_id=node_id,
                field=field,
            )
            continue
        if source_id == "input":
            continue
        source_operation = operations.get(source_id)
        if source_operation is None or source_id not in paths.available[node_id]:
            yield Requirement(
                code="unavailable_reference",
                message=f"{source_id} is unavailable on this node's incoming paths.",
                node_id=node_id,
                field=field,
            )
            continue
        route_ports = {
            port
            for port, target in paths.outgoing[source_id]
            if target == node_id or target in paths.ancestors[node_id]
        }
        source_node = nodes[source_id]
        if source_node.disabled:
            yield Requirement(
                code="disabled_step_reference",
                message=f"{source_id} is disabled. Map from an enabled step instead.",
                node_id=node_id,
                field=field,
            )
            continue
        source_schema = _output_schema(source_node, source_operation, route_ports)
        actual = schema_at(source_schema, tuple(parts), source_schema.get("$defs", {}))
        expected = schema_at(target_schema, path, target_schema.get("$defs", {}))
        if not actual:
            yield Requirement(
                code="unknown_output",
                message=f"{source_id} has no output called {'.'.join(parts)}.",
                node_id=node_id,
                field=field,
            )
        elif not compatible(actual, expected):
            yield Requirement(
                code="incompatible_mapping",
                message="The mapped output type does not match this field.",
                node_id=node_id,
                field=field,
            )


def _output_schema(source_node: Node, source_operation: Operation, route_ports: set[str]) -> dict:
    if route_ports == {"error"}:
        return ERROR_SCHEMA | {"additionalProperties": False}
    if source_node.type == "ai_agent" and isinstance(source_node.config.get("output_schema"), dict):
        return source_node.config["output_schema"]
    return source_operation.output.model_json_schema()

import json
from pathlib import Path

import pytest

from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.operation import OperationView
from flowcraft.workflows.schemas import Graph, Node
from flowcraft.workflows.validation import config_issues, validate_graph

EXAMPLES = json.loads(
    (Path(__file__).resolve().parents[3] / "docs/examples/nodes.json").read_text("utf-8")
)


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda node: node["type"])
def test_catalog_example(example):
    node = Node.model_validate(example)
    operation = OPERATIONS[(node.type, node.version, node.operation)]
    assert not list(config_issues(node, operation))


def test_catalog_manifests_cover_the_entire_registry():
    assert len({operation.node_type for operation in OPERATIONS.values()}) == 32
    assert {node["type"] for node in EXAMPLES} == {key[0] for key in OPERATIONS}
    assert len([item for item in OPERATIONS.values() if item.category == "connector"]) == 51
    for operation in OPERATIONS.values():
        view = OperationView.from_operation(operation)
        assert view.input_schema["type"] == view.output_schema["type"] == "object"
        assert set(operation.input_fields) == set(view.input_schema.get("properties", {}))
        assert view.timeout_seconds > 0 and view.retry_attempts > 0


def node(node_id, kind, **config):
    return {"id": node_id, "type": kind, "version": 1, "config": config}


def edge(source, target, port="main"):
    return {"from": source, "to": target, "port": port}


def graph(nodes, edges):
    return Graph.model_validate({"nodes": nodes, "edges": edges})


def test_parallel_workflow_and_branch_mapping():
    draft = graph(
        [
            node("start", "manual_trigger"),
            node("route", "parallel_split", branches=["east", "west"], join_node_id="joined"),
            node("e", "set_fields", fields={"region": "east"}),
            node(
                "w", "set_fields", fields={"region": "west", "payload": {"$ref": "start.payload"}}
            ),
            node("joined", "join", split_node_id="route"),
            node("result", "set_fields", fields={"branches": {"$ref": "joined.branches"}}),
        ],
        [
            edge("start", "route"),
            edge("route", "e", "east"),
            edge("route", "w", "west"),
            edge("e", "joined"),
            edge("w", "joined"),
            edge("joined", "result"),
        ],
    )
    assert validate_graph(draft).ready
    draft.nodes[-1].config["fields"]["branches"] = {"$ref": "w.record"}
    assert "unavailable_reference" in {item.code for item in validate_graph(draft).requirements}


def test_invalid_wiring_and_incompatible_output():
    draft = graph(
        [
            node("schedule", "schedule_trigger", cron="0 9 * * 1-5", timezone="Asia/Kolkata"),
            node(
                "filter",
                "filter",
                items={"$ref": "schedule.timezone"},
                condition={"op": "exists", "left": {"$ref": "input.field"}},
            ),
            node("output", "set_fields", fields={"count": {"$ref": "filter.invalid_field"}}),
        ],
        [
            edge("schedule", "filter"),
            edge("filter", "output"),
            edge("schedule", "output", "made_up"),
        ],
    )
    assert {"incompatible_mapping", "unknown_output", "invalid_port"} <= {
        item.code for item in validate_graph(draft).requirements
    }
    draft.edges.append(graph([], [edge("output", "filter")]).edges[0])
    assert "cycle" in {item.code for item in validate_graph(draft).requirements}

# Node catalog

The API returns canonical operation manifests from `GET /api/v1/catalog/operations` for signed-in users. Each manifest identifies the node, version, operation, credentials, resource picker kinds, ports, input and output JSON Schemas, access classification, timeout and retry policy. Connector types can expose more than one operation.

The [saved-node examples](examples/nodes.json) cover all 32 node types. Example credential and resource IDs represent values that a workspace owner supplies through Connections. Example nodes can be combined into a graph by creating unique IDs, connecting a trigger to the desired inputs and choosing resources for the workspace.

## Drafts and versions

Create workflows under `/api/v1/workspaces/{workspace_id}/workflows`. The canvas saves node settings and layout together with `expected_revision`. Reload a draft when a save returns `stale_revision`. The server reports the node and field for missing configuration, references that fail to resolve, and invalid edges. A node can stay in a draft while the user resolves a requirement.

A workspace owner can publish a validated draft. The published version has its own ID and retains the graph and name from that revision. Saving a newer draft does not update the published record.

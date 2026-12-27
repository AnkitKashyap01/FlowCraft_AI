# Control nodes and approvals

Use If for conditional routes, Filter to select collection items, and Set Fields to merge or replace a record. Parallel Split and Join are paired by node ID. Join can fail on an unhandled branch error or collect the branch outcomes. For Each uses a published child version and returns results in input order. Subworkflow runs one published child version with mapped input.

Wait uses a Temporal timer. Reviewers can open **Approvals** in the workspace to see the proposal for their assigned run. Approving or rejecting stores the decision and sends a durable notification to the waiting workflow. When the deadline elapses, the node follows the **expired** route. Only a workspace member assigned to the proposal can make the decision.

Map the first downstream write to the reviewed values. For an approval node called `review`, a connector can use references such as `review.review.to` and `review.review.body`. The run keeps the original proposal and checks that the connector uses those values before attempting the write. A run that reaches the write without approval is blocked.

Code runs a JavaScript function with the node's JSON input in a separate QuickJS WebAssembly runtime. It supports plain JSON results. The Compose service provides a per-execution memory and time limit and access to the input through the function's argument. The code runner connects to the workflow worker on a private Compose network.

Local settings provide defaults of 100 nodes per graph, 1,000 loop items, eight concurrent branches, and 24 hours for approval. See the [Temporal timer and message-passing documentation](https://docs.temporal.io/develop/python/workflows/message-passing) and the [QuickJS WebAssembly runtime](https://github.com/justjake/quickjs-emscripten).

# FlowCraft AI QA report

## Round 1 · Task 0 baseline

**Status** · Existing workflow smoke tests passed. The redesign is open, and the baseline has a reproducible unsaved-edit data loss issue.

The checkout was `main` at `4a705a3` with an existing local edit in `backend/src/flowcraft/ai/provider.py`. Chrome DevTools reached the running app at `http://localhost:5173` and its API at `http://localhost:8000`. The browser showed the existing workspace page with an embedded editor. This round records the baseline against the supplied Task 0–11 brief. Application source was left as found. Chrome and Playwright created synthetic accounts, workspaces, and workflows on the local stack.

### Reproducible findings

| ID | Priority | Steps and observed result | Pass criteria for retest |
| --- | --- | --- | --- |
| QA-01 | High | Create a workflow, add a Manual Trigger, and save. Change **Draft name**. The editor shows **Unsaved changes** and disables **← Workflows**. Press Ctrl+R. Chrome reloads without a warning. Open the workflow again. The saved name and trigger return, and the edit is lost. | Refresh, close, and in-app navigation protect dirty drafts. Verify cancel, discard, and save flows, and verify a clean draft can leave without a prompt. |
| QA-02 | High | At 1024×768, create or open a workflow from the workspace page. The canvas starts 1,098 CSS px down the document. After opening the editor, there is no automatic focus move to its heading. A Tab focuses **← Workflows** with a visible outline. The screenshot showed workspace administration above the editor and only the top of the canvas in the viewport after tabbing. | At 1024×768, opening a workflow moves focus to the editor and makes the canvas and primary editing controls visible without scrolling through workspace administration. Verify keyboard access and no page-level horizontal overflow. |
| QA-03 | Medium | On the workspace page, emulate dark mode in Chrome DevTools. Media preference reports dark, but the document background stays `rgb(244, 246, 250)` and the UI stays light. The workspace has no theme switch. | Light, Dark, and System settings select the intended palette and persist across reloads. Verify text, controls, canvas, statuses, and focus contrast in both themes. |
| QA-04 | Low | Open the app in a fresh browser context. Sign-in renders correctly, and `GET /api/v1/auth/session` returns the expected anonymous 401. Chrome logs that response as an error. This was the only warning or error in the captured smoke session. | The anonymous flow continues to show sign-in. Agree how the expected 401 is represented or eliminated when enforcing the brief’s clean-console requirement. Authenticated editing and execution produce no unexpected console errors. |
| QA-05 | Medium | Run the backend pytest suite with the local AI configuration loaded. The AI missing-provider integration test expects 503 and gets 502. The case and the full suite pass when provider configuration and dotenv loading are isolated from the test process. | The ordinary backend test command gives the same missing-provider result regardless of the developer’s local AI settings, without invoking their configured provider. |

### Verified behavior

| Method | Coverage | Result |
| --- | --- | --- |
| Chrome DevTools | Fresh sign-in form, test workspace registration, workspace and owner display, empty workflow list, and authenticated session after reload | Passed. The anonymous 401 is tracked in QA-04. |
| Chrome DevTools | Create a workflow, add a Manual Trigger, save and validate the draft, run the saved draft, inspect the successful node and run events, then reopen the saved workflow after a browser reload | Passed. The saved name and trigger persisted. |
| Chrome DevTools | 1024×768 workspace and editor width, keyboard focus outline, dark-mode preference, and editor visibility | Page content fit horizontally and the back control showed a focus outline. Editor placement and dark mode are tracked in QA-02 and QA-03. |
| Playwright in installed Chrome, running local stack | Workspace session persistence, graph wiring via the connection form, node configuration, draft reload and publishing, execution history and redacted output, JavaScript and approval resume, connection setup, and static credentials and HTTP destination approval | 6 passed. The AI fixture scenario was skipped in this run. |
| Playwright in installed Chrome, isolated AI fixture stack | Generate a draft from a prompt, show its clarification, preview a schedule change, and apply it | 1 passed. A Windows file lock delayed teardown of the temporary SQLite file. The fixture listeners stopped and the database file was removed after the test. |
| Frontend TypeScript check | `npm.cmd test` from `apps/web` | Passed. No standalone frontend lint script is configured. |
| Frontend production build | `npm.cmd run build` and `npm.cmd run build -- --configLoader runner` from `apps/web` | The default esbuild config loader hit a Windows workspace access error. The runner loader built successfully from the same source. |
| Backend Ruff | `ruff check .` and `ruff format --check .` from `backend` | Both passed. |
| Backend pytest | Default local configuration and a second run with app dotenv and `LLM_*` process variables excluded | Default 115 passed, 1 failed, 7 skipped. Isolated 116 passed, 7 skipped. The skips require a dedicated Temporal test server. |
| Code runner | `node --test execute.test.js` from `services/code-runner` | 3 passed. |

## Redesign coverage

The frontend uses React 19, TypeScript, Vite, and React Flow. Workspace and editor state live in React component state. The main app uses workspace selection and conditional rendering, and the typed API client calls the FastAPI endpoints using generated OpenAPI types. Build on the current canvas, graph model, node catalog, workflow validation, saved revisions, and run inspector so existing saved graphs retain their load and run behavior.

| Brief | Baseline and acceptance coverage still needed |
| --- | --- |
| Tasks 1–2 · Design system and shell | The existing light styles and stacked workspace page are present. Verify themed component states, a persistent collapsible sidebar, global feedback, loading, and 404 behavior when implemented. |
| Task 3 · List pages | The workspace has a workflow list and disclosures for connections and approvals. Validate dedicated overview, workflow, credential, execution, template, variable, and settings views, including filtering, pagination, and required row actions as they land. |
| Tasks 4–5 · Editor and canvas | Draft controls and a React Flow canvas exist. Verify the redesigned editor bar, canvas controls and empty state, grouped editing, context menus, sticky notes, and canvas layout at 1024 px. |
| Tasks 6–8 · Nodes, connections, picker | Node selection and form-based wiring passed. The baseline picker is a select. Exercise handle dragging, valid and invalid links, the specified node variants and edge actions, and the keyboard-searchable picker drawer on the redesigned editor. |
| Tasks 9–10 · Node details and runs | Baseline sidebar configuration and run results work. Verify the three-pane inspector, expression interactions, test data, live node and edge states, and the redesigned logs panel. Live connector and model-provider calls were outside this round. |
| Task 11 · Interaction and quality | The baseline has a visible focus outline on the tested control. Verify undo/redo, shortcuts, dirty-draft protection, a full keyboard journey, and performance at the requested graph size. The editor and backend currently cap graphs at 100 nodes, so the 200-node target requires an explicit compatibility decision before it can pass. |

The current workflow routes cover create, read, update, duplicate, validate, publish, and version history. They expose no dedicated delete action or workflow settings route. The run routes expose list, detail, events, and cancel. Retry and delete actions have no dedicated route. The API has no templates or variables router. Review these gaps before implementing the relevant controls and document any typed mocks in `BACKEND_GAPS.md` as specified in the brief.

## Retest loop

1. Triage QA-01 first because it loses user work. Track QA-02 through QA-04 with their redesign tasks and use QA-05 to make the backend suite reproducible.
2. After each task, add a round with the commit or branch, task number, device dimensions and theme, fix IDs, and outcomes. Repeat each affected reproduction in Chrome DevTools and record the actual result.
3. Run build, available lint checks, TypeScript, and the affected tests. From `apps/web`, run the local browser regression suite with `$env:PLAYWRIGHT_CHANNEL='chrome'` and `npm.cmd run test:e2e -- --workers=1`. Exercise the AI builder against its deterministic fixture.
4. Advance after task approval as specified in the brief. Sign off the redesign when the open findings are resolved and the required UI/UX and functionality checks pass in both themes, including a saved-workflow load and execution round trip.

| Round | Scope | Outcome |
| --- | --- | --- |
| 1 | Task 0 baseline, Chrome DevTools and automated regression | Five open findings. Saved workflow smoke passed. Tasks 1–11 await implementation or verification against the brief. |
| 2 | Canvas interactions and editor validation on the same baseline | Connected graph passed end to end. QA-01 reproduced through another entry point. Two canvas requirements remain open. |
| 3 | Redesigned workspace, canvas, and supporting views | Tested the new frontend against the running API. See the retest results below. |
| 4 | Live AI agent and HTML email draft | Fixed two model-response compatibility bugs. The same saved workflow completed successfully after the API and AI worker were rebuilt. |

## Round 2 · Canvas and editor interactions

The local stack and frontend checkout were unchanged. Tests used Chrome DevTools at 1280×900 with the light preference and Playwright with real pointer and keyboard input in installed Chrome at 1440×1000. Playwright created a synthetic workspace and workflow on the local stack.

### New findings

| ID | Priority | Steps and observed result | Pass criteria for retest |
| --- | --- | --- | --- |
| QA-06 | Medium | Add **Manual Trigger** and **Set Fields**. Click the trigger, then Shift-click Set Fields. The selected CSS state and settings panel switch to Set Fields. The trigger is no longer selected. | Shift-click adds and removes individual nodes from the selection. Verify a separate box selection, then move or delete the selected group while preserving unselected nodes. |
| QA-07 | Medium | Drag the Manual Trigger output to a visibly blank part of the canvas. No picker opens and the edge count stays the same. | Dropping an output on blank canvas opens the picker. Choosing an eligible node adds it and connects the source port. Cancelling leaves the graph unchanged. |

### Retest and regression results

| Check | Outcome |
| --- | --- |
| QA-01 · **Reload saved draft** | Reproduced in Chrome DevTools. With a draft name change and a new unsaved node, the button silently restores the previous name and removes the unsaved node. No browser confirmation or app dialog appears. Add this button to the QA-01 pass criteria. |
| Pointer wiring and guardrails | Dragging Manual Trigger → Set Fields creates an edge. Repeating the drag produces no duplicate. A Set Fields self-link is rejected and the trigger exposes no input handle. Canvas handles had no accessible label or tab stop. The separate **Connections between nodes** form remains available. |
| Node position and workflow execution | Dragging Set Fields changes its position. The exact position and edge persist after saving and reloading. The connected workflow succeeds and Set Fields output contains the supplied example value. |
| Keyboard deletion | Delete removes the selected node and its connected edge from the draft. The browser recorded no uncaught JavaScript errors on this path. |
| Invalid JSON recovery | The **Fields** editor shows **Enter valid JSON** and sets `aria-invalid="true"` for malformed JSON. Correcting the input clears the message and resets the attribute. |
| Concurrent draft saves | With the same draft open in two tabs, the first save wins. The stale tab receives HTTP 409 and shows **This draft changed. Reload before saving again.** Its local edit stays visible until **Reload saved draft** loads the winning revision and discards the stale edit, as tracked in QA-01. |

## Round 3 · Redesigned frontend

Preview at `http://localhost:5180`. The preview runs the changed frontend against the existing local API and workers. The original stack still serves its previous frontend at port 5173. Testing used synthetic accounts, workspace data, and workflows.

Design references covered canvas-first workflow creation, a dedicated executions view, and nearby configuration and debugging panels. FlowCraft uses its own green and charcoal palette, typography, icons, and component styling. [n8n workflow creation](https://docs.n8n.io/build/understand-workflows/create-and-run-workflows.md), [n8n execution views](https://docs.n8n.io/build/understand-workflows/understand-executions/view-executions-for-a-single-workflow.md), [Node-RED editor guide](https://nodered.org/docs/user-guide/editor/).

### Fix verification

| ID | Result |
| --- | --- |
| QA-01 | Dirty drafts now warn before browser unload, in-app navigation, and **Reload saved draft**. The browser regression checks both cancel and discard on reload. Undo preserves the preceding graph when reverting a canvas edit or import. |
| QA-02 | Passed in Chrome DevTools at 1024×768. An existing saved graph opened with its heading focused and its canvas at 223 CSS px from the viewport top. The canvas was 532 CSS px tall and the page had no horizontal overflow. |
| QA-03 | Passed. Chrome DevTools emulated dark and verified the applied dark theme. Playwright verifies that choosing dark and collapsing the sidebar persists across reload. |
| QA-04 | Authenticated Chrome DevTools workflow execution and step inspection logged no warnings or errors. Fresh anonymous sessions still produce the expected 401 from the existing session endpoint. |
| QA-05 | The backend test environment issue remains open. The redesign did not change backend AI configuration. |
| QA-06 | Shift-click selects two nodes in the canvas regression. Wider group movement and box-selection coverage still need a dedicated scenario. |
| QA-07 | Dragging a valid output to blank canvas opens **Connect a step**. Selecting Set Fields creates a second edge. Undo removes the new edge and redo restores it. |

Chrome DevTools also ran a previously saved Manual Trigger workflow from **Execute workflow**. It reported **Succeeded** in the execution view and on the canvas node. The step dialog showed Input, Parameters, and Output panels with execution data.

Workspace checks loaded all four recent-run metrics and the workspace executions table. Using the Daily schedule template created a real workflow containing a Schedule Trigger. These checks ran in dark mode at 1024×768 with no page-level horizontal overflow.

### Automated results

| Check | Result |
| --- | --- |
| Browser regression against the redesigned frontend and running API | Six Playwright scenarios passed in Chrome. They cover saved graph editing, publish and reload, connection setup, credential creation, run results, approvals, and workspace session and theme persistence. |
| AI builder with the deterministic local provider | One Playwright scenario passed in Chrome. Draft generation, clarification, revision preview, and revision apply worked on the redesigned editor. |
| TypeScript and production build | Passed with Vite’s runner config loader. |
| Backend lint and code runner | Ruff passed and all three code-runner tests passed. |

### Remaining acceptance coverage

- The brief still requires advanced node and edge actions, shared sticky notes, expanded per-step execution controls and data editing, and the full execution-log layout.
- Full keyboard-only editing, comprehensive WCAG AA checks, real provider connectivity, and the 200-node performance target still require verification. The current 100-node cap applies in the editor and the API.
- API-backed features and browser-only equivalents are tracked in [Backend gaps](../BACKEND_GAPS.md).

## Round 4 · Cricket tournament email draft

Created **New Year Cricket Cup 2027 — Email Draft** using the live AI builder. The saved revision runs Manual Trigger → AI Agent → Set Fields. The agent writes the subject and plain-text invitation. Set Fields assembles the draft with the fixed recipient and attaches the [HTML poster](examples/new-year-cricket-cup-2027.html) as the email body. The graph has no sending operation and the agent has no tools.

| Finding | Fix and retest |
| --- | --- |
| The builder generated an output field list in place of an object JSON Schema. | AI proposals now normalize unambiguous name/type field lists for AI Agent output. A regression test reproduces the shape through the generation endpoint. The existing draft was repaired and validated in place. |
| The configured worker model returned a valid bare subject/text object without the required final envelope. | Draft-only agents with no tools now accept bare structured output under the existing schema validation. A runtime regression test exercises the agent response and email assembly. The ungranted-tool regression still passes. |
| Asking the model to echo the full HTML led to a structured-response error. | The model now produces the short text only. The final node copies the HTML template verbatim. |

After the local API and AI worker were rebuilt, Chrome DevTools ran revision 3 successfully. All three nodes succeeded. A check of the stored run confirmed the 3,218-character HTML output exactly matched the saved template. Execution previews intentionally show only the first 1,000 characters of long strings. Chrome rendered the full poster at widths of 320, 600, and 1,024 pixels without horizontal overflow. The poster leaves the date, time, and venue open.

Backend verification completed with 118 passing tests and 7 skips that require a dedicated Temporal test server. Ruff lint and format checks passed.

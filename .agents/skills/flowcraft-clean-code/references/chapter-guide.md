# Clean Code chapter guide for FlowCraft

Source: Robert C. Martin, *Clean Code: A Handbook of Agile Software Craftsmanship* (2008), supplied 462-page PDF. The entries apply the chapters to this repository.

| Chapter | What to look for in FlowCraft |
| --- | --- |
| 1. Clean Code | Make the next change easier to read and verify. Use small, behavior-preserving improvements backed by the existing checks. |
| 2. Meaningful Names | Use stable workflow terms such as node, edge, port, run, revision, and attempt. Give long-lived or widely scoped values searchable names. Keep local shorthand only where its role is obvious. |
| 3. Functions | Keep the main path readable from top to bottom. Replace selector flags or output parameters when separate actions or explicit returns clarify callers. Keep effects visible. Use a dispatch table or polymorphism when variants really share an interface. |
| 4. Comments | Keep rationale, compatibility notes, warnings, and public contract documentation. Rewrite unclear code before adding an explanation of its mechanics. Remove stale and commented-out code after checking history or intent. |
| 5. Formatting | Let Ruff govern Python. Follow the surrounding TypeScript, React, CSS, and JS conventions. Keep related code together and wrap dense expressions by responsibility. |
| 6. Objects and Data Structures | Use Pydantic schemas and generated TS types for transfer data. Put behavior with the layer that owns it. Avoid reaching through nested implementation objects across boundaries. |
| 7. Error Handling | Catch expected exceptions tightly and translate them where the caller can act. Preserve error codes, status, and useful context. Treat validation requirements, explicit optional data, and discriminated results as valid contracts. |
| 8. Boundaries | Keep FastAPI, SQLAlchemy, Temporal, React Flow, and provider-specific shapes at the edges of their consumers. Use existing connector contract tests or focused characterization tests for ambiguous third-party behavior. |
| 9. Unit Tests | Give each test a clear scenario and outcome. Use descriptive fixtures, deterministic inputs, and isolated setup. Cover empty inputs, invalid edges, boundary values, and gaps adjacent to fixes. A single behavior can require several related assertions. |
| 10. Classes | Organize by reasons for change and cohesion. Apply the same test to modules, hooks, and components. Split large components when a real state or rendering boundary exists. |
| 11. Systems | Compose resources at startup and use existing dependency injection. Keep workflow policies independent of framework setup. Centralize cross-cutting concerns where the framework already provides a suitable place. |
| 12. Emergence | Keep tests passing, remove duplication of the same rule, express intent, and minimize unnecessary functions and types. Evaluate abstractions against actual callers. |
| 13. Concurrency | Give shared state an owner. Keep task and transaction lifetimes visible, preserve lock ordering, and test interleavings, retries, duplicates, cancellation, and shutdown when relevant. Prefer controlled scheduling or fixtures over sleeps. |
| 14. Successive Refinement | Characterize behavior and tighten both code and names in testable steps. Reassess helpers after each extraction. |
| 15. JUnit Internals | Look for hidden call ordering, temporary shared state, confusing conditions, and inconsistent abstraction levels. Keep computed values local and organize analysis before formatting or effects. |
| 16. Refactoring SerialDate | Establish behavior with tests before structural change. Check boundary cases, existing stored data, and public contracts. Keep a bug fix distinguishable from a mechanical refactor. |
| 17. Smells and Heuristics | Use the categories as review prompts: comments, build and test entry points, functions, design, language conventions, naming, and tests. Look for dead code, temporal coupling, misplaced responsibility, duplicated rules, ambiguous names, and missing boundary coverage. Use explicit imports and language-native types. |
| Appendix A. Concurrency II | Review resource ownership, cancellation, pool saturation, and circular waits. Separate worker execution from policy. Test the race or handoff under conditions that can expose it. |
| Appendix B. SerialDate listings | Compare successive implementations for observable behavior and edge cases. The Java listing serves as a case study for simplifying mature logic under tests. |
| Appendix C. Heuristic cross-references | Use it to trace a proposed refactoring to the book's worked examples. Evaluate the change against FlowCraft's tests and contracts. |

Treat Java-specific recommendations about wildcard imports, checked exceptions, accessors, JavaDoc, and thread primitives in the context of the repository's languages and tools. Use explicit imports where Ruff and the local modules use them. Prefer framework-appropriate injection and concurrency primitives. Use function length and argument counts as prompts to inspect cohesion.

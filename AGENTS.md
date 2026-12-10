# Repository guidance

Follow [docs/DESIGN_GUIDELINES.md](docs/DESIGN_GUIDELINES.md) when designing or changing the application interface. Preserve existing functionality and user data, and verify rendered behavior as described there.

Use the codebase-memory-mcp graph for code discovery where available; prefer graph search, call tracing, and code snippets before falling back to text search when results are insufficient. Follow any higher-priority or user-supplied instructions as well.

Read [docs/ENGINEERING_AUDIT.md](docs/ENGINEERING_AUDIT.md) before changing persistence, runners, process management, deletion, or imports. Its open findings remain unresolved until individually verified. Use disposable data and runners for tests; run GUI tests on an isolated headless display.

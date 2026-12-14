# Documentation

What is published for this version. Working notes and the engineering log live
in the private, gitignored `journal/` folder, not here.

Organised by [Diátaxis](https://diataxis.fr/): pick the folder by what the
reader is doing. Only the quadrants that have content exist; add
`tutorials/` when the first guided lesson is written.

| Folder                         | Reader is…              | Write it as                      |
|--------------------------------|-------------------------|----------------------------------|
| [how-to/](how-to/)             | doing a specific task   | steps to a goal, no teaching     |
| [reference/](reference/)       | looking something up    | dry, complete, structured facts  |
| [explanation/](explanation/)   | trying to understand    | context, reasons, trade-offs     |

Start with [reference/standards.md](reference/standards.md): the standards this
repo follows and how each is applied.

## What lives where

**How-to guides**

- [how-to/connect-an-mcp-client.md](how-to/connect-an-mcp-client.md) —
  register `blesta-mcp` with Claude Code or Claude Desktop.

**Reference**

- [reference/sdk.md](reference/sdk.md) — the Python SDK: clients, requests,
  pagination, reports, discovery, async, PHP CLI client, environment config
  (was `SDK_USAGE.md`).
- [reference/cli.md](reference/cli.md) — the `blesta` command: subcommands,
  output, environment variables (was `CLI_USAGE.md`).
- [reference/mcp.md](reference/mcp.md) — the `blesta-mcp` server: tools,
  resources, prompts, constraints (was `MCP_USAGE.md`).
- [reference/support-manager.md](reference/support-manager.md) — what the
  bundled schema covers for the Support Manager plugin.
- [reference/coerce.md](reference/coerce.md) — `blesta_sdk.coerce`: helpers
  for Blesta's loosely typed values (keyed lists, string numbers, zero dates).
- [reference/standards.md](reference/standards.md) — standards this repo
  follows.

**Explanation**

- [explanation/scope.md](explanation/scope.md) — the SDK's boundary: generic
  Blesta access, no consumer business meaning, and the audit that checks it.
- [explanation/migration-idempotency.md](explanation/migration-idempotency.md)
  — why and how migrations stay safe to restart (was `docs/migration.md`).

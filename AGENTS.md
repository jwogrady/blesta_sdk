# AGENTS.md

Read [CONVENTIONS.md](https://github.com/jwogrady/logos/blob/main/CONVENTIONS.md)
in `jwogrady/logos` first (locally `~/src/logos/CONVENTIONS.md`); it applies to
this repository in the **full** profile. It covers names, branches,
commits, issues, releases, layout, the `just` commands, environments, the
project record (`.logos/project.yml`) and credit.

Specific to blesta_sdk:

- Credit jwogrady only, the same as the rest of this repo: no
  `Co-Authored-By` lines and no AI or tool credit, in commits, pull requests
  or files.
- Agents open the pull request and stop. John merges.
- The dev shell is `nix develop` (`flake.nix`: Python 3.13 to match
  `.python-version`, uv, just, git). It pins `UV_PYTHON` to the Nix Python and
  sets `UV_PYTHON_DOWNLOADS=never`.
- [CLAUDE.md](CLAUDE.md) holds the detailed architecture, conventions, testing
  and release notes for this SDK.

## Commands

Inside `nix develop`: `just setup`, `just dev`, `just check`, `just test`,
`just build`, `just deploy <env>`. See `justfile`.

## Layout specific to this repository

| Path        | What goes there                                           | Git     |
|-------------|-----------------------------------------------------------|---------|
| `docs/`     | Published docs for this version (Diátaxis quadrants)      | tracked |
| `src/`, `tests/`, `tools/`, `benchmarks/` | The SDK, its tests, schema extractors, benchmarks | tracked |
| `schema/`   | Database table definitions, created when first needed     | tracked |
| `scripts/`  | Project scripts, created when first needed                | tracked |
| `logs/`     | Logs, created when first needed                           | ignored |
| `journal/`  | Private engineering log and notes (Logseq); never publish | ignored |
| `.tuios/`   | The tuios dev session (`.tuios/mode up`)                  | tracked |

Don't create `schema/`, `scripts/` or `logs/` empty; make them with the first
file that belongs there. New docs go in the Diátaxis quadrant that fits (see
`docs/README.md`). Working notes go in `journal/`, which stays on this machine;
move a note into `docs/` only when it is ready to publish.

## Dev session
`.tuios/mode up` starts the `blesta_sdk-dev` tuios session: Hermes orchestrates
and hands work to Claude in workspace 1; AstroNvim (`nvim`) and lazygit are in
workspace 2. Hermes's standing brief is `.tuios/orchestrator.md`.

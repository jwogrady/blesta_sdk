# Standards

The outside standards and tools this repo follows, where to read them, and how
each one is applied here. The rules themselves are in Status26's
[CONVENTIONS.md](https://github.com/jwogrady/logos/blob/main/CONVENTIONS.md)
(in `jwogrady/logos`), applied here in the full profile; this page only
summarises them. Where they differ, CONVENTIONS.md wins.

| Standard | Website | Source | Applied here |
|----------|---------|--------|--------------|
| Diátaxis | [diataxis.fr](https://diataxis.fr/) | [evildmp/diataxis-documentation-framework](https://github.com/evildmp/diataxis-documentation-framework) | [docs/](../README.md) |
| Conventional Commits 1.0.0 | [conventionalcommits.org](https://www.conventionalcommits.org/en/v1.0.0/) | [conventional-commits/conventionalcommits.org](https://github.com/conventional-commits/conventionalcommits.org) | every commit and PR title |
| Status26 conventions | — | [jwogrady/logos CONVENTIONS.md](https://github.com/jwogrady/logos/blob/main/CONVENTIONS.md) | the whole repo |
| GitHub flow | [docs.github.com](https://docs.github.com/en/get-started/using-github/github-flow) | — | branches and squash-merged PRs into `main` |
| just | [just.systems](https://just.systems) | [casey/just](https://github.com/casey/just) | [justfile](../../justfile): setup, dev, check, test, build, deploy |
| Release Please | [release-please](https://github.com/googleapis/release-please) | [googleapis/release-please-action](https://github.com/googleapis/release-please-action) | [config](../../release-please-config.json), [workflow](../../.github/workflows/release-please.yml) |
| Semantic Versioning | [semver.org](https://semver.org/) | — | version numbers Release Please derives |
| tuios | [tuios.dev](https://tuios.dev/) ([llms.txt](https://tuios.dev/llms.txt)) | [Gaurav-Gosain/tuios](https://github.com/Gaurav-Gosain/tuios) | [.tuios/](../../.tuios/), [.tuios.tape](../../.tuios.tape) |
| Hermes Agent | [hermes-agent.nousresearch.com](https://hermes-agent.nousresearch.com/) | [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) | orchestrator, [.tuios/orchestrator.md](../../.tuios/orchestrator.md) |
| AstroNvim | [astronvim.com](https://astronvim.com/) | [AstroNvim/AstroNvim](https://github.com/AstroNvim/AstroNvim) | editor, workspace 2 |
| lazygit | — | [jesseduffield/lazygit](https://github.com/jesseduffield/lazygit) | git UI, workspace 2 |
| Logseq | [logseq.com](https://logseq.com/) | [logseq/logseq](https://github.com/logseq/logseq) | notes in `journal/` (not tracked) |

## Diátaxis

Docs are split by what the reader is doing: `tutorials/` (learning; not
created until there is one), `how-to/` (doing a task), `reference/` (looking something up), `explanation/`
(understanding). A page belongs to one quadrant; if it mixes two, split it.
This page is reference.

## Conventional Commits

`type(scope)!: summary`, for example `feat: add client import` or
`fix(schema): widen phone column`. Types in use: `feat`, `fix`, `docs`,
`refactor`, `chore`, plus `test`, `ci`, `build`, `perf` as needed. A `!` or a
`BREAKING CHANGE:` footer marks a breaking change. PR titles follow the same
form; the [pr-title](../../.github/workflows/pr-title.yml) check fails any that
don't.

Commits credit only the author (jwogrady): no `Co-Authored-By`, "Generated
with" or other tool attribution.

## GitHub flow

`main` is where work happens and is always releasable. Each change gets a
branch off `main` named `<type>/<issue>-<topic>`, is pushed, and lands through a
pull request that John **squash-merges**, so the PR title is the commit on
`main`. Nobody pushes `main` directly. In the full profile, `master` holds one
snapshot commit per release, written only by the `publish-master` workflow
(CONVENTIONS.md §3 and §6).

## Release Please and SemVer

Full profile only; light-profile repositories don't release. On each push to
`main`, the Release Please workflow opens or updates a release
PR with the next version and `CHANGELOG.md`, worked out from the commits since
the last release. Merging that PR creates the tag (`vX.Y.Z`) and the GitHub
release. The version, changelog and tags are never edited by hand.

| Commit | Bump below 1.0 | Bump from 1.0 |
|--------|----------------|---------------|
| `fix:` | patch | patch |
| `feat:` | minor | minor |
| `!` / `BREAKING CHANGE:` | minor | major |

Changelog sections: Features, Bug Fixes, Refactoring, Documentation; `chore`
is left out. The first release is `0.1.0`.

## tuios dev session

`.tuios/mode up` starts the `blesta_sdk-dev` session from the tapes in
`.tuios/tapes/`:

- **Workspace 1, orchestrate** — Hermes reads `.tuios/orchestrator.md`, then
  hands work one task at a time to Claude in pane `orch-claude` with
  `tuios ask-agent`, and checks the result. A third pane shows the branch and
  recent commits.
- **Workspace 2, code** — AstroNvim (`nvim`), lazygit and a shell.

`.tuios/mode stop | attach | status` manage the session.

## Repo layout

| Path | Holds | Git |
|------|-------|-----|
| `docs/` | Diátaxis docs | tracked |
| `schema/` | database table definitions | tracked, created with its first file |
| `scripts/` | project scripts | tracked, created with its first file |
| `logs/` | logs | ignored, created when first needed |
| `journal/` | private engineering log (Logseq), never committed | ignored |
| `.logos/project.yml` | the project record (CONVENTIONS.md §13) | tracked |
| `justfile` | the standard commands (CONVENTIONS.md §9) | tracked |
| `.tuios/` | dev session | tracked |

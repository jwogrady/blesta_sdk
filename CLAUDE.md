# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

## Project Overview

Python SDK and CLI for the Blesta billing platform REST API. Wraps HTTP requests with Basic Auth or header-based authentication and provides structured response handling, automatic pagination, batch extraction, and optional async support.

## Tech Stack

- **Python** >= 3.9
- **Build**: hatchling (via `uv`)
- **Runtime deps**: `requests`
- **Optional deps**: `python-dotenv` (CLI `.env` support, `pip install blesta_sdk[cli]`), `httpx` (async client, `pip install blesta_sdk[async]`)
- **Dev tools**: pytest, pytest-cov, pytest-asyncio, pytest-benchmark, black, ruff, pyright

## Common Commands

```bash
uv sync                                                          # Install all dependencies
uv run pytest -v                                                 # Run all unit tests
uv run pytest tests/test_blesta_sdk.py::TestClassName::test_name -v  # Run a single test
uv run pytest -k "pattern" -v                                    # Run tests matching a pattern
uv run pytest -m "not integration"                               # Skip live API integration tests
uv run pytest -m integration -v                                  # Run live integration test (requires .env)
uv run pytest --cov=blesta_sdk --cov-report=term-missing --cov-fail-under=97  # Coverage check
uv run black src/ tests/ tools/                                  # Format code
uv run ruff check src/ tests/ tools/                             # Lint
uv run pyright                                                   # Type check (src/, tools/, tests/; config in pyproject.toml)
uv build                                                         # Build package
uv run pytest benchmarks/ -v --benchmark-only                   # Run benchmarks (excluded from CI)
uv run python -m tools.extract_schema --source <blesta.zip|dir|url>         # Re-extract core schemas → src/blesta_sdk/schemas/
uv run python -m tools.extract_plugin_schema --source <blesta.zip|dir|url>  # Re-extract plugin schemas → src/blesta_sdk/schemas/
```

## Project Structure

- `src/blesta_sdk/__init__.py` — public API exports (`__all__`), lazy import for `AsyncBlestaRequest`
- `src/blesta_sdk/core/client.py` — `BlestaRequest`: sync HTTP client (GET/POST/PUT/DELETE, `submit()`, `call()`, `call_all()`, `count_for()`, pagination, reports, batch extraction)
- `src/blesta_sdk/core/async_client.py` — `AsyncBlestaRequest`: async HTTP client (mirrors sync API, adds `get_all_fast()` and `get_report_series_concurrent()`)
- `src/blesta_sdk/core/cli_client.py` — `BlestaCLIRequest`: `BlestaRequest` subclass that runs Blesta's PHP CLI (`php index.php api/...json -u -k -m -p`) locally or over SSH (command on stdin to `sh -s`); infers status from the body's `message`; `encode_params()` mirrors PHP `http_build_query`
- `src/blesta_sdk/core/response.py` — `BlestaResponse`: response parsing, CSV/JSON detection, error extraction, `raise_for_status()`, DataFrame conversion
- `src/blesta_sdk/core/pagination.py` — `PaginationState`: shared pagination logic with stuck-page and alternating-loop cycle detection; used by both sync and async clients
- `src/blesta_sdk/core/redaction.py` — `redact_args()`: shared sensitive-key scrubber used by both clients for `get_last_request()` output
- `src/blesta_sdk/discovery/registry.py` — `BlestaDiscovery` and `MethodSpec`: schema-driven API introspection (lazy-loaded)
- `src/blesta_sdk/core/errors.py` — typed exception hierarchy: `BlestaError`, `BlestaConnectionError`, `BlestaAPIError`, `BlestaAuthError`, `BlestaRateLimitError` (`.retry_after`), `BlestaServerError`, `BlestaReadOnlyError`, `PaginationError`
- `src/blesta_sdk/core/config.py` — `BlestaEnvConfig`: environment-keyed credential resolution (`dev`/`stage`/`live`) with no cross-env fallback
- `src/blesta_sdk/core/read_only.py` — the `read_only=True` guard shared by all three clients: refuses POST/PUT/DELETE, and GET to a method the schema (or, unclassified, its name prefix) marks as a write, raising `BlestaReadOnlyError` before any request or process; `parse_read_only()` for `BLESTA_READ_ONLY`/`BLESTA_{ENV}_READ_ONLY` (unknown values are errors)
- `src/blesta_sdk/core/validation.py` — shared URL segment validation used by both clients
- `src/blesta_sdk/core/dateutil.py` — `_month_boundaries()` for time-series report date ranges
- `src/blesta_sdk/cli/app.py` — CLI entry point (registered as `blesta` in pyproject.toml via `blesta_sdk.cli.app:main`)
- `src/blesta_sdk/cli/commands/` — CLI subcommands: `call.py`, `extract.py`, `report.py`, `discover.py`
- `src/blesta_sdk/mcp/server.py` — MCP server entry point (registered as `blesta-mcp` via `blesta_sdk.mcp.server:main`)
- `src/blesta_sdk/mcp/tools.py`, `resources.py`, `prompts.py` — MCP tool/resource/prompt registrations
- `src/blesta_sdk/schemas/` — **canonical** bundled JSON schemas (Blesta 6.0.4 — core: 70 models, plugin: 54 models from 17 bundled plugins) used by `BlestaDiscovery`; `metadata.blesta_version` records the source release
- `tools/` — schema extraction utilities (`extract_schema.py`, `extract_plugin_schema.py`, `_classify.py`, `_release.py`); write to `src/blesta_sdk/schemas/` by default. Run as modules (`python -m tools.…`). `--source` parses PHP docblocks from a Blesta release (dir, zip, or zip URL — see https://www.blesta.com/features/developers/ for the current download); without it they fall back to source-docs.blesta.com (stops at 5.13) / GitHub `blesta/plugin-*` repos
- `tests/` — unit tests (mocked) + one live integration test (`test_credentials`)
- `benchmarks/` — performance benchmarks (pytest-benchmark, not collected in CI)

## Architecture: Cross-Cutting Patterns

**All requests return `BlestaResponse`** — never raw dicts or `False`. Network errors produce `status_code=0`. Callers check `response.data`, `response.errors()`, or call `response.raise_for_status()` to get typed exceptions.

**HTTP 200 ≠ success** — Blesta returns HTTP 200 with an `errors` key for validation failures. Always check `response.errors()` or use `raise_on_error=True`, not just the status code.

**Pagination** is handled by `PaginationState` (shared between `core/client.py` and `core/async_client.py`). It detects stuck pages (3 consecutive identical pages) and alternating loops, raising `PaginationError` rather than looping forever.

**Retry logic** in both clients respects the `Retry-After` response header on 429s. If the header is present and non-zero, the client sleeps for that many seconds instead of using exponential backoff.

**`get_last_request()`** returns a redacted copy of the last request's args (sensitive keys replaced with `"***"` by `redact_args()` in `core/redaction.py`). The actual HTTP request is never modified. In async context, this is per-asyncio-task via `ContextVar`.

**Schema-aware calls** (`call()`, `call_all()`, `count_for()`) use bundled schemas to infer the correct HTTP method from the model/method name, falling back to prefix heuristics (`get*` → GET, `add*`/`create*` → POST, etc.).

**`BlestaEnvConfig`** resolves credentials from constructor kwargs first, then `BLESTA_{ENV}_URL/USER/KEY` env vars where `{ENV}` is `DEV`, `STAGE`, or `LIVE`. No cross-environment fallback — `live` credentials are never read when `stage` is requested.

**Discovery lazy-loading** — `BlestaDiscovery` loads and parses the bundled schema JSON on first use, not at import time, to keep import cost low.

## Code Conventions

- **Formatting**: black (line length 88, target py39)
- **Linting**: ruff (rules: E, F, W, I, UP, B, SIM)
- **Logging**: `logging.getLogger(__name__)` per module; never `logging.basicConfig()` in library code; `%`-style format strings only
- **Docstrings**: Sphinx-compatible `:param:` / `:return:` format
- **Imports**: stdlib → third-party → local; one import per line for local modules
- **Type hints**: all public API methods annotated; all source modules use `from __future__ import annotations`
- **Return types**: request methods always return `BlestaResponse`. Prefer `None` over `False` for "no result". No mixed return types (e.g. `dict | False`).
- **Context managers**: both clients support `with` / `async with` for resource cleanup

## Versioning

- Semantic versioning (MAJOR.MINOR.PATCH), managed by [release-please](https://github.com/googleapis/release-please). **Don't bump versions or edit release entries in `CHANGELOG.md` by hand.**
- release-please reads conventional commits on `main`, keeps a release PR open, and on merge bumps `pyproject.toml`, `uv.lock`, and `.release-please-manifest.json`, writes the `CHANGELOG.md` entry, tags `vX.Y.Z`, creates the GitHub release, publishes to PyPI, and writes one snapshot commit on `master` (exactly `main`'s files at the tag, the changelog entry as the message; never a merge)
- Pre-1.0: `feat` → minor, `fix`/`perf` → patch, breaking (`!`) → minor
- Config: `release-please-config.json`; current version: `.release-please-manifest.json`
- `__version__` exposed at runtime via `importlib.metadata`
- Git tags: `vX.Y.Z`

## Commit Style

- [Conventional Commits](https://www.conventionalcommits.org/): `type(optional-scope): lowercase imperative summary` — e.g. `feat(discovery): add get_schema_metadata`, `fix(cli): exit 1 on non-200 responses`
- Types: `feat`, `fix`, `perf`, `revert`, `docs`, `deps` (appear in the changelog); `refactor`, `test`, `build`, `ci`, `chore`, `style` (hidden)
- Breaking changes: `feat!:` / `fix!:` or a `BREAKING CHANGE:` footer
- PRs are squash-merged, so the **PR title** is the commit release-please reads; `pr-title.yml` enforces the format
- No Co-Authored-By or attribution lines

## Testing

- Unit tests use `unittest.mock` (patch `requests.Session` / `httpx.AsyncClient`)
- Async tests use `pytest-asyncio` with `asyncio_mode = "auto"` (no `@pytest.mark.asyncio` decorator needed)
- `test_credentials` is `@pytest.mark.integration` — requires valid `.env` credentials
- CI skips integration tests (`-m "not integration"`) and enforces **97%+ coverage**
- `testpaths = ["tests"]` keeps benchmarks out of CI collection

## CLI Configuration

The `blesta` CLI reads from `.env` (requires `pip install blesta_sdk[cli]`):

```
BLESTA_API_URL=https://your-blesta-domain.com/api
BLESTA_API_USER=your_api_user
BLESTA_API_KEY=your_api_key
```

The `--last-request` flag (legacy mode only) returns a redacted args dict (sensitive values shown as `"***"`). The programmatic API takes credentials as constructor arguments directly.

## CI/CD

- `.github/workflows/ci.yml` — on push/PR to main runs `just setup`, `just check` (ruff, black) and `just test` (pytest, coverage ≥ 97%), Python 3.9–3.13 matrix; `just` is installed from PyPI (`rust-just`, pinned)
- `.github/workflows/pr-title.yml` — rejects PR titles that aren't Conventional Commits
- `.github/workflows/release-please.yml` — on push to main, maintains the release PR; when it's merged, creates the tag/release and calls `publish.yml` and `publish-master.yml`
- `.github/workflows/publish.yml` — reusable (called by release-please, or manual dispatch on a tag): test gate (`just test`), `uv build`, `uv publish` with `PYPI_TOKEN`
- `.github/workflows/publish-master.yml` — reusable (called by release-please, or manual dispatch with a tag): commits the tag's tree onto `master` with the release notes as the message, creating `master` on the first release. Nothing else writes to `master`

## Related: Blesta Extension Dev Kit

[blesta/extension-dev-kit](https://github.com/blesta/extension-dev-kit) is Blesta's reference (markdown + a Claude Code `SKILL.md`) for building or porting **PHP extensions that run inside Blesta 6**: modules, gateways, plugins, and 5.x/WHMCS conversions.

- **Use it when** a task requires Blesta-side PHP, e.g. a custom plugin endpoint (the recommended alternative to handing full API credentials to an untrusted integration), or when you need context on how a 6.x model or plugin hook behaves.
- **Don't use it as a schema source.** It's prose and only mentions a few `app/models` files. The bundled schemas come from the release PHP via `tools/` (`--source`); the kit can only be used to spot-check signatures.
- This repo's code never depends on it. It's documented for users in the README's "Building Blesta extensions" section.

## SDK Usage

See `docs/reference/sdk.md` for detailed patterns and examples (initialization, requests, pagination, reports, discovery, async client, etc.).

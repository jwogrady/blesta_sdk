# The standard commands (jwogrady/logos CONVENTIONS.md §9). Run them inside
# `nix develop` (flake.nix), which provides python, uv and just. A command
# with nothing to do keeps its recipe and says so.

# List the commands
default:
    @just --list

# Install everything from a fresh clone
setup:
    uv sync

# Run it locally, with reload
dev:
    @echo "dev: nothing to run — this is a library, not a service"

# Lint, format, types: fast, no network. pyright runs the copy bundled in its
# wheel on the node in PATH (flake.nix in the dev shell, the runner's in CI);
# PYRIGHT_PYTHON_IGNORE_WARNINGS skips its PyPI "newer version" lookup, since
# uv.lock pins the version.
check:
    uv run ruff check src/ tests/ tools/ && uv run black --check src/ tests/ tools/
    PYRIGHT_PYTHON_IGNORE_WARNINGS=1 uv run pyright

# The test suite
test:
    uv run pytest -v -m "not integration" --cov=blesta_sdk --cov-report=term-missing --cov-fail-under=97

# The deployable artifact
build:
    uv build

# Deploy to stage or prod
deploy env:
    @echo "deploy: this repo releases via release-please -> tag -> publish.yml -> PyPI; there is no ~/.config/infra target for a published package"

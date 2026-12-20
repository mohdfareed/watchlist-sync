#!/bin/sh
set -eu

# Fix permissions on scripts.
for script in scripts/*.sh; do
    chmod +x "$script"
done

# Upgrade dependencies.
uv lock --upgrade
uv sync --dev --locked

# Run checks and fixes.
uv run --locked ruff format .
uv run --locked ruff check --fix .
uv run --locked pyright

# Check spelling.
uv run --locked typos --write-changes

# Run unit tests.
uv run --locked pytest -q

# Build the wheel and source distribution.
uv build

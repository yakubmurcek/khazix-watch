#!/bin/sh
# The one quality gate, same locally and in CI: format, lint, unit tests, page smoke test.
set -eu
cd "$(dirname "$0")/.."
RUFF="uvx ruff@0.14.0"
step() { printf '\n== %s\n' "$1"; }

step "python format";  $RUFF format --check .
step "python lint";    $RUFF check .
step "js/css lint";    npx biome ci
step "unit tests";     python3 -m unittest discover -s tests
step "page smoke";     node tests/smoke.mjs
printf '\ncheck: all green\n'

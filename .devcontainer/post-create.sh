#!/bin/bash
# SPDX-License-Identifier: 0BSD
# Post-create setup for the Meshchat neXt devcontainer.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

echo "==> Installing locked developer tools"
# Integrity-check all inputs; run only pnpm's pinned local native-shim setup.
npm ci --prefix .devcontainer/tooling --ignore-scripts --no-audit --no-fund
env -u npm_lifecycle_event node .devcontainer/tooling/node_modules/pnpm/install.js
export PATH="$REPO_ROOT/.devcontainer/tooling/node_modules/.bin:$PATH"

echo "==> Installing uv"
UV_VERSION=0.13.6 UV_INSTALL_DIR="$HOME/.local/bin" \
    bash scripts/ci/github-install-uv.sh
export PATH="$HOME/.local/bin:$PATH"

echo "==> Installing Task"
sh scripts/ci/setup-task.sh 3.49.1 || sudo sh scripts/ci/setup-task.sh 3.49.1

echo "==> Installing TinyGo"
sh scripts/ci/setup-tinygo.sh 0.42.0
export PATH="/usr/local/tinygo/bin:$PATH"

echo "==> Installing Python deps"
uv venv .venv
uv pip install -e ".[dev]" --python .venv/bin/python

echo "==> Installing Node deps"
pnpm install --frozen-lockfile

echo "==> Building WASM artifacts"
node scripts/build-geo-wasm.mjs
node scripts/build-visualiser-wasm.mjs

echo "==> Fetching micron WASM"
node scripts/fetch-micron-wasm.mjs || echo "micron wasm fetch skipped (offline or missing)"

echo ""
echo "Dev container ready. Useful commands:"
echo "  task dev          - run backend + vite"
echo "  task test:quick   - fast test loop"
echo "  task test:ui:selfcheck - crawl all routes"
echo "  npm run typecheck - vue-tsc check"

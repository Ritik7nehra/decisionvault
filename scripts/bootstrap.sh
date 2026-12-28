#!/usr/bin/env bash
set -euo pipefail

python -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt

if command -v npm >/dev/null 2>&1; then
  npm --prefix web ci
  npm --prefix web run build
else
  echo "Node.js 22.18 or later is needed to build the web page: https://nodejs.org"
fi

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add CockroachDB, Bedrock, and MCP values before migrating."
else
  echo ".env already exists; leaving it unchanged."
fi

echo "Environment created. Activate it with: source .venv/bin/activate"

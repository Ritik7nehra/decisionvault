#!/usr/bin/env bash
set -euo pipefail

python -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add CockroachDB, Bedrock, and MCP values before migrating."
else
  echo ".env already exists; leaving it unchanged."
fi

echo "Environment created. Activate it with: source .venv/bin/activate"

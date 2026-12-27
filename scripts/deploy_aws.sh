#!/usr/bin/env bash
set -euo pipefail

command -v sam >/dev/null 2>&1 || {
  echo "ERROR: AWS SAM CLI is required." >&2
  exit 2
}
command -v docker >/dev/null 2>&1 || {
  echo "ERROR: Docker is required for sam build --use-container." >&2
  exit 2
}

sam validate --lint
sam build --use-container
sam deploy --guided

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

command -v npm >/dev/null 2>&1 || {
  echo "ERROR: Node.js 22.18 or later is required to build the web page." >&2
  exit 2
}

npm --prefix web ci
npm --prefix web run build
# SAM copies the whole folder, so leave the downloaded web packages out of the function.
rm -rf web/node_modules

sam validate --lint
sam build --use-container
sam deploy --guided

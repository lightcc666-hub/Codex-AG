#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert (3,12)<=sys.version_info<(3,13), "需要 Python 3.12"'
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
cd apps/web
corepack pnpm install --frozen-lockfile
npm run build

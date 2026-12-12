#!/usr/bin/env bash
# Commit and push today's snapshots after a local `atlas crawl`.
# Only data/snapshots and data/features are added; description text is never committed
# (see docs/legal_ethics.md). Safe to run repeatedly.
set -euo pipefail
cd "$(dirname "$0")/.."
git add data/snapshots data/features
if git diff --cached --quiet; then
  echo "nothing new to commit"
  exit 0
fi
git commit -m "data: crawl $(date -u +%F) (local run)"
git pull --rebase
git push

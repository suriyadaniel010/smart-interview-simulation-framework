#!/bin/bash
set -e
cd "$(dirname "$0")"
echo "Stopping project and removing ONLY this project's database volumes..."
docker compose down -v
echo "Clean demo database ready. Run: docker compose up -d"

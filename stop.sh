#!/usr/bin/env bash
# Stops the project. Interviews, recordings and reports are KEPT.
cd "$(dirname "$0")" || exit 1
docker compose down
echo "Stopped. Your data is kept. Start again with:  bash start.sh"

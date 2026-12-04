#!/usr/bin/env bash
# Smart Interview Simulation Framework - one-command start (Mac / Linux)
# Website:  http://localhost:3100      Backend: http://localhost:8200
# Uses its own ports and its own data, so it never clashes with older copies.
cd "$(dirname "$0")" || exit 1

say() { printf '\n%s\n' "$1"; }

# 1. Docker must be running
if ! docker info >/dev/null 2>&1; then
  say "Docker Desktop is not running. Open Docker Desktop, wait until it says it is running, then run:  bash start.sh"
  exit 1
fi

# 2. Settings file (.env). Re-use the one from an older copy if it is next to this folder.
if [ ! -f .env ]; then
  for old in ../AI_RECRUITMENT_PLATFORM_PROFESSIONAL_FINAL/.env ../AI_RECRUITMENT_PLATFORM_PROFESSIONAL_FINAL-2/.env; do
    if [ -f "$old" ]; then cp "$old" .env; say "Copied your existing settings from $old"; break; fi
  done
fi
if [ ! -f .env ]; then
  cp .env.example .env
  say "Created .env from the template. Emails and AI need your keys: open .env, fill SMTP_* and GEMINI_API_KEY, save, then run:  bash start.sh"
fi

# 3. Invitation links must point to this copy's website port
# To open invitation links on a phone, run:  PUBLIC_URL=https://your-tunnel-address bash start.sh
BASE_URL="${PUBLIC_URL:-http://localhost:3100}"
BASE_URL="${BASE_URL%/}"
if grep -q '^APP_BASE_URL=' .env; then
  sed "s#^APP_BASE_URL=.*#APP_BASE_URL=${BASE_URL}#" .env > .env.tmp && mv .env.tmp .env
else
  echo "APP_BASE_URL=${BASE_URL}" >> .env
fi

# 4. Stop an earlier run of THIS copy (data is kept), then make sure the ports are free
docker compose down --remove-orphans >/dev/null 2>&1
busy=""
for p in 3100 8200 8300 5450 6390; do
  if lsof -iTCP:"$p" -sTCP:LISTEN -nP >/dev/null 2>&1; then busy="$busy $p"; fi
done
if [ -n "$busy" ]; then
  say "These ports are already used by another program:$busy"
  say "Close that program (or run 'docker ps' to see which container uses it) and run:  bash start.sh"
  exit 1
fi

# 5. Build and start everything in the background
say "Building and starting (the first time takes several minutes)..."
if ! docker compose up --build -d; then
  say "Docker could not start the project. Run:  docker compose logs --tail 50   and send me the output."
  exit 1
fi

# 6. Wait until the backend answers
say "Waiting for the backend to be ready..."
ok=0
for i in $(seq 1 120); do
  if curl -fsS http://localhost:8200/health >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
if [ "$ok" -ne 1 ]; then
  say "The backend did not become ready. Run:  docker compose logs --tail 60 backend"
  exit 1
fi

say "READY"
echo "  Website (open this):  http://localhost:3100"
echo "  Backend health:       http://localhost:8200/health"
echo "  Watch logs:           docker compose logs -f backend"
echo "  Stop (keeps data):    bash stop.sh"
echo "  Never run 'docker compose down -v' after real interviews: it deletes recordings and reports."

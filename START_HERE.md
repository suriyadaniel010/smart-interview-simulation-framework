# Smart Interview Simulation Framework - FINAL CODE

Ports (new, different from the earlier copies):

| What | Address |
|---|---|
| Website (open this) | http://localhost:3100 |
| Backend | http://localhost:8200 |
| Voice/face engine | http://localhost:8300 |
| Database / Redis | 5450 / 6390 |

## Start
1. Open Docker Desktop and wait until it is running.
2. Open Terminal in this folder and run:  `bash start.sh`
3. When it prints READY, open http://localhost:3100

The script copies your old `.env` if it finds one next to this folder; otherwise it creates `.env` from the template - fill in SMTP_* (email) and GEMINI_API_KEY, then run `bash start.sh` again.

## Stop
`bash stop.sh`  (data is kept). Never run `docker compose down -v` after real interviews.

## Warnings in the interview
Head turned (left/right/up/down) for more than 7 s, a phone in view, more than one person, a second voice and a tab switch each show a big warning on screen and in the recorded video. Answers are evaluated after 5 s of silence; if the candidate keeps speaking it is the same answer.

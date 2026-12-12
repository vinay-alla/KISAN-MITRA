# Chaos check

Run on 12 December 2026 by `python scripts/chaos_check.py` (one development machine, PostgreSQL 16 and Redis 7 in Docker, one server process). Every line is a measurement from that run; the last column says whether it met what the script expected. Other machines and real traffic will differ.

| Scenario | What was looked at | Result | Expected | Met |
|---|---|---|---|---|
| baseline | server ready after start | 1.6 s |  | yes |
| baseline | sign-up | 201 | 201 | yes |
| baseline | create a lot | 201 | 201 | yes |
| Redis stopped | /healthz while it is down | 200 in 0.02 s | 200 | yes |
| Redis stopped | /readyz while it is down | 503 in 2.06 s | 503 | yes |
| Redis stopped | reading lots (needs the database, not Redis) | 200 in 0.02 s | 200 | yes |
| Redis stopped | signing in (rate limits fall back to this process) | 200 in 2.14 s | 200 | yes |
| Redis stopped | ready again after the restart, with no restart of the server | 0.0 s | under 60 s | yes |
| Redis stopped | every lot made before is still there | 200, 1 lot(s) | status 200, 1 lots | yes |
| Redis stopped | writing works again | 201 | 201 | yes |
| PostgreSQL stopped | /healthz while it is down | 200 in 0.00 s | 200 | yes |
| PostgreSQL stopped | /readyz while it is down | 503 in 2.03 s | 503 | yes |
| PostgreSQL stopped | reading lots | 503 in 2.04 s | 503 database_unavailable within 30 s, no stack trace | yes |
| PostgreSQL stopped | ready again after the restart, with no restart of the server | 0.6 s | under 60 s | yes |
| PostgreSQL stopped | every lot made before is still there | 200, 2 lot(s) | status 200, 2 lots | yes |
| PostgreSQL stopped | writing works again | 201 | 201 | yes |
| server killed | nothing answers | 0 | 0 | yes |
| server killed | a new process is ready | 1.6 s | under 30 s | yes |
| server killed | the old session still works | 200 | 200 | yes |
| server killed | lots are all there | 3 | 3 | yes |
| database frozen | a request while nothing answers | 503 after 30.0 s | 503 timeout in about 30 s | yes |
| database frozen | /healthz while the database is frozen | 200 in 0.02 s | 200 | yes |
| database frozen | /readyz while the database is frozen | 503 in 5.02 s | 503 within 10 s | yes |
| database frozen | ready again after it thaws | 0.0 s | under 60 s | yes |
| database frozen | a request works again | 200 | 200 | yes |

25 of 25 expectations met.

## What this does not show

- One server process. With several, a stopped Redis or PostgreSQL affects all of them the same way, but nothing here measured that.
- The worker and scheduler were not running, so queued jobs and their retry were not exercised (they are tested with a real Redis in `server/tests/test_jobs.py`).
- Outages of seconds to a minute. A day-long outage, a full disk, a slow disk, and a database restore are not covered (the restore is in `scripts/restore_check.py`).
- Nothing about the network between the server and its users, the proxy in front of it, or object storage.

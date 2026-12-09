# Redis, background jobs and running more than one server (P4)

Redis 7 is required, like PostgreSQL (`KM_REDIS_URL`). It is a courier and a counter, not a place where truth lives: every
fact is in PostgreSQL. A lost event costs a client one re-read; a lost counter lets one extra request through.

| Part | Where | What it does |
|---|---|---|
| Live events | `server/bus.py` `EventHub` | A Redis Stream (`km:events`). Any process publishes with `XADD`; every web server reads the stream and hands each event to the connections it holds. `STREAM_MAXLEN` 10 000 events are kept (approximately). |
| Resume | `/api/stream?...&last=<id>` | Each event has an `id:` (its stream id). A client that reconnects says where it stopped and is sent what it missed. Over 500 missed events, or Redis away for a while: it is sent `resync` and re-reads. |
| Streams per account | `EventHub.subscribe` | At most 5 per account over all servers (a sorted set with expiry scores and a Lua script). Heartbeat every 20 s; a connection that is not renewed counts as gone after 60 s. |
| Online count | `EventHub.online` | The same sorted sets: people with a live connection on any server. |
| Rate limits | `bus.RateLimiter` | The same sliding-window calls as before (`blocked_for`, `hit`, `clear`), in Redis, with Redis's own clock. |
| Caches | `bus.Cache` | The mandi proxy (5 min) and the price trend (6 h). Every entry has a time limit. |
| Job queue | `server/queueing.py` | RQ on Redis. |
| Worker | `server/worker.py`, `python -m server.worker` | Runs the jobs. RQ's normal worker forks (Linux, the container); on Windows it uses the simple worker. |
| Scheduler | `server/scheduler.py`, `python -m server.scheduler` | Queues each periodic job once per time slot. |
| Jobs | `server/jobs.py` | `price_check` (prices, then alerts), `contract_sweep`, `clean_sessions` (6 h; deletes sessions that expired over a day ago), `clean_notifications` (daily; older than `KM_NOTIFICATION_KEEP_DAYS`), `reset_demo` (demo mode only), `send_push` (one per subscription). |

## Jobs

- Every job is safe to run twice. A job that raises is retried after 30 s, 2 min and 10 min (`queueing.RETRY`), then stays in
  RQ's failed registry for 7 days. A push service that is down (no answer, 429, 5xx) makes `send_push` fail so it is retried; 404 and
  410 delete the dead subscription.
- **Once, however many schedulers run.** For a job that runs every N seconds, a scheduler claims the current slot
  (`now // N`) with `SET key NX`. Only the winner queues it. Two schedulers, or a restart in the middle of a slot, never double a
  job, and no leader election is needed. Redis's clock is used, so machines need not agree on the time.
- A queued job is taken by exactly one worker (RQ). Several workers are safe.
- The web servers no longer start any background thread. Without a scheduler and a worker nothing periodic happens: no
  alerts from new prices, no contract expiry in the background (contracts still move along when someone reads them), no cleanup.

## When Redis is not there

| What | Behaviour |
|---|---|
| Requests | Keep working. The first request after the failure waits for one connect timeout (3 s); then a circuit breaker keeps requests away from Redis for 5 s at a time. |
| Events | Not published (logged). Clients re-read when they reconnect or on their regular poll. When the reader reconnects, every open stream gets `resync`. |
| Rate limits | Fall back to this process's own counts: stricter in total with several servers, never open. |
| Caches | Always a miss. |
| New streams | Allowed without counting. |
| `/readyz` | `503` until Redis answers. |
| Jobs | Not queued (logged). The notification itself is already in the database. |

## Running it locally

```bash
docker compose up -d db redis                  # both are published on 127.0.0.1 only
export KM_DATABASE_URL=postgresql+psycopg://km:<password>@127.0.0.1:5432/kisan_mitra
export KM_REDIS_URL=redis://:<password>@127.0.0.1:6379/0
alembic upgrade head
python devserver.py                             # the web server
python -m server.scheduler                      # in a second terminal (optional)
python -m server.worker                         # in a third (optional)
```

For a quick look without a scheduler or worker, `KM_JOBS_INLINE=1` runs pushes where they are asked for.

Tests: `KM_TEST_REDIS_URL` (default `redis://127.0.0.1:6379/0`). Each test class prefixes its Redis keys with its own schema
name and deletes them afterwards, as with the PostgreSQL schema. `server/tests/test_two_instances.py` starts two servers on one
database and one Redis and checks that an event, a login limit, the stream limit and the online count are shared.

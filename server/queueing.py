"""The job queue (RQ on Redis). Kept apart from bus.py because RQ needs a client that returns bytes, not text."""
import redis
from rq import Queue, Retry

RETRY = Retry(max=3, interval=[30, 120, 600])      # for a job that raised: after 30 s, 2 min, 10 min
JOB_PATH = 'server.jobs.'


def job_queue(cfg, inline=None):
    """The queue every job goes through. `inline` (tests, or KM_JOBS_INLINE=1) runs a job at once in the calling
    thread instead of waiting for a worker; without a worker, queued jobs simply wait."""
    connection = redis.Redis.from_url(cfg.redis_url, socket_timeout=5, socket_connect_timeout=3, health_check_interval=30)
    return Queue(cfg.redis_prefix + 'jobs', connection=connection, is_async=not (cfg.jobs_inline if inline is None else inline))

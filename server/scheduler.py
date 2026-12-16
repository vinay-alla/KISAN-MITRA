"""The scheduler: puts each job on the queue once per time slot, however many schedulers are running.

A job with an interval of N seconds has one slot per N seconds. To enqueue it, a scheduler first claims the slot
with `SET ... NX` in Redis; only the one that wins enqueues. Two schedulers (or a restart in the middle of a slot)
therefore never double a job, and no leader election is needed. Time comes from Redis, so clocks need not agree.

    python -m server.scheduler          # run it (one or two processes; docker compose starts one)
"""
import signal
import sys
import threading
import time
import uuid

from . import envfile, jobs, settings_check
from .bus import connect
from .config import Config
from .queueing import RETRY, job_queue

TICK_S = 5


class Scheduler:
    def __init__(self, cfg: Config, queue=None, redis=None):
        self.cfg = cfg
        self.redis = redis or connect(cfg.redis_url)
        self.queue = queue or job_queue(cfg)
        self.prefix = cfg.redis_prefix + 'sched:'
        self.me = uuid.uuid4().hex[:8]

    def tick(self):
        """Claims and enqueues every job whose slot has not been taken yet. Returns the names it enqueued."""
        now = int(self.redis.time()[0])
        queued = []
        for name, path, interval in jobs.schedule(self.cfg):
            if not interval:
                continue
            slot = now // interval
            if self.redis.set(f'{self.prefix}{name}:{slot}', self.me, nx=True, ex=interval * 2):
                self.queue.enqueue(path, job_id=f'{name}-{slot}', retry=RETRY, job_timeout=900, result_ttl=3600, failure_ttl=7 * 86400)
                queued.append(name)
        return queued

    def run(self, stop: threading.Event):
        while not stop.is_set():
            try:
                self.tick()
            except Exception as e:                    # Redis away for a moment: try again on the next tick
                if not self.cfg.quiet:
                    print(f'scheduler: {e}', file=sys.stderr)
            stop.wait(TICK_S)


def main():
    envfile.load()
    cfg = Config()
    if not cfg.redis_url:
        raise SystemExit('KM_REDIS_URL is not set. Example: redis://localhost:6379/0')
    settings_check.enforce(cfg, 'scheduler')
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    print('scheduler running: ' + ', '.join(f'{n} every {i}s' for n, _p, i in jobs.schedule(cfg) if i))
    Scheduler(cfg).run(stop)
    print('scheduler stopped.')


if __name__ == '__main__':
    main()

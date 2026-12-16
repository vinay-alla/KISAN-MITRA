"""The worker: takes jobs off the queue and runs them (see jobs.py).

    python -m server.worker             # run it (as many as you like; docker compose starts one)

RQ's normal worker forks a child for each job, which needs Linux (the container). Where fork does not exist (Windows
development machines) the simple worker runs jobs in its own process instead.
"""
import os
import sys

from rq import SimpleWorker, Worker

from . import envfile, settings_check
from .config import Config
from .queueing import job_queue


def make_worker(cfg: Config, queue=None):
    queue = queue or job_queue(cfg, inline=False)
    return (Worker if hasattr(os, 'fork') else SimpleWorker)([queue], connection=queue.connection)


def main():
    envfile.load()
    cfg = Config()
    if not cfg.redis_url:
        raise SystemExit('KM_REDIS_URL is not set. Example: redis://localhost:6379/0')
    if not cfg.database_url:
        raise SystemExit('KM_DATABASE_URL is not set.')
    settings_check.enforce(cfg, 'worker')
    worker = make_worker(cfg)
    print(f'worker running on queue {worker.queues[0].name}', file=sys.stderr)
    worker.work()


if __name__ == '__main__':
    main()

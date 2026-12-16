"""Seeing what the server is doing: one JSON line per request and per error, and a few counters at /metrics.

- `KM_LOG_FORMAT=json` writes one JSON object per line to standard error (what log collectors read); the default is the plain line used so far.
  Request lines carry the request id, method, the route's name (not the path: ids in it would make every line different), status and time.
  They carry **no** address, phone number, name, query string or body. Errors carry the same request id plus the exception type and traceback.
- `/metrics` (Prometheus text) is off unless `KM_METRICS_TOKEN` is set; then it needs `Authorization: Bearer <token>`.
  Counts live in this process only, so with several server processes each one has its own numbers (scrape them all); the worker and scheduler have theirs.
- Nothing here talks to an outside service. To send errors to a service such as Sentry, install its SDK and call it from `error()`.
"""
from __future__ import annotations

import contextvars
import json
import sys
import threading
import time
import traceback

BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)        # seconds


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.started = time.time()
        self.requests: dict[tuple[str, str, str], int] = {}               # (method, route, status class) -> count
        self.duration = [0] * (len(BUCKETS) + 1)                          # cumulative on output; per-bucket here
        self.duration_sum = 0.0
        self.duration_count = 0
        self.errors = 0
        self.jobs: dict[tuple[str, str], int] = {}                        # (job, 'ok' | 'failed') -> count
        self.job_seconds: dict[str, float] = {}

    def request(self, method: str, route: str, status: int, seconds: float):
        klass = f'{status // 100}xx' if status else 'none'
        with self.lock:
            key = (method, route, klass)
            self.requests[key] = self.requests.get(key, 0) + 1
            for i, bound in enumerate(BUCKETS):
                if seconds <= bound:
                    self.duration[i] += 1
                    break
            else:
                self.duration[-1] += 1
            self.duration_sum += seconds
            self.duration_count += 1
            if status >= 500:
                self.errors += 1

    def job(self, name: str, ok: bool, seconds: float):
        with self.lock:
            key = (name, 'ok' if ok else 'failed')
            self.jobs[key] = self.jobs.get(key, 0) + 1
            self.job_seconds[name] = self.job_seconds.get(name, 0.0) + seconds

    def render(self, gauges: dict[str, float] | None = None) -> str:
        """Prometheus text format. `gauges` are read by the caller at the moment of the request (queue sizes and the like)."""
        out = ['# HELP km_requests_total Requests answered, by method, route name and status class.', '# TYPE km_requests_total counter']
        with self.lock:
            for (method, route, klass), n in sorted(self.requests.items()):
                out.append(f'km_requests_total{{method="{method}",route="{_label(route)}",status="{klass}"}} {n}')
            out += ['# HELP km_request_seconds Time to answer a request.', '# TYPE km_request_seconds histogram']
            running = 0
            for bound, n in zip(BUCKETS, self.duration):
                running += n
                out.append(f'km_request_seconds_bucket{{le="{bound}"}} {running}')
            out.append(f'km_request_seconds_bucket{{le="+Inf"}} {running + self.duration[-1]}')
            out += [f'km_request_seconds_sum {self.duration_sum:.6f}', f'km_request_seconds_count {self.duration_count}']
            out += ['# HELP km_server_errors_total Responses with status 500 or above.', '# TYPE km_server_errors_total counter', f'km_server_errors_total {self.errors}']
            out += ['# HELP km_jobs_total Scheduled jobs run, by outcome.', '# TYPE km_jobs_total counter']
            for (name, outcome), n in sorted(self.jobs.items()):
                out.append(f'km_jobs_total{{job="{_label(name)}",outcome="{outcome}"}} {n}')
            out += ['# HELP km_uptime_seconds Seconds since this process started.', '# TYPE km_uptime_seconds gauge', f'km_uptime_seconds {time.time() - self.started:.0f}']
        for name, value in sorted((gauges or {}).items()):
            out += [f'# TYPE {name} gauge', f'{name} {value}']
        return '\n'.join(out) + '\n'


def _label(text: str) -> str:
    return str(text).replace('\\', '\\\\').replace('"', '\\"').replace('\n', ' ')[:80]


METRICS = Metrics()
REQUEST_ID: contextvars.ContextVar = contextvars.ContextVar('km_request_id', default=None)      # set per request; worker threads started for it inherit it


def line(fields: dict) -> str:
    return json.dumps({'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), **fields}, separators=(',', ':'), default=str)


def access(cfg, rid: str, method: str, route: str, status: int, seconds: float, raw_path: str, ip: str):
    """One request has been answered. The plain format keeps the address and path (as before); the JSON one keeps neither."""
    if cfg.quiet:
        return
    if cfg.log_format == 'json':
        sys.stderr.write(line({'level': 'info', 'event': 'request', 'request_id': rid, 'method': method, 'route': route, 'status': status, 'ms': round(seconds * 1000)}) + '\n')
    else:
        sys.stderr.write(f'{rid} {ip} {method} {raw_path} -> {status} {seconds * 1000:.0f}ms\n')


def error(cfg, e: BaseException, rid: str | None = None, route: str | None = None):
    """An exception nobody expected."""
    if cfg.quiet:
        return
    rid = rid or REQUEST_ID.get()
    if cfg.log_format == 'json':
        # The message is left out unless KM_LOG_ERROR_DETAIL=1: a database error can quote the row it refused, personal data included.
        text = ''.join(traceback.format_exception(e) if cfg.log_error_detail else traceback.format_tb(e.__traceback__))[-4000:]
        sys.stderr.write(line({'level': 'error', 'event': 'unhandled_exception', 'request_id': rid, 'route': route, 'type': type(e).__name__, 'trace': text}) + '\n')
    else:
        traceback.print_exception(e)


def event(cfg, level: str, name: str, **fields):
    """A notable thing that is not a request (a job finished, a backup was made). Fields must not hold personal data."""
    if cfg.quiet:
        return
    if cfg.log_format == 'json':
        sys.stderr.write(line({'level': level, 'event': name, **fields}) + '\n')
    else:
        sys.stderr.write(f'{level}: {name} ' + ' '.join(f'{k}={v}' for k, v in fields.items()) + '\n')

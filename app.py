"""Toy FastAPI service for the Module 11 Core Skills Drill.

Two endpoints (POST /echo, GET /sum) on an in-memory app. Your job:

  1. Declare three Prometheus metrics at module scope (requests_total,
     request_latency_seconds, inflight_requests).
  2. Implement three ASGI middlewares (RequestId, StructuredLogging, Metrics)
     and add them to the app in the correct order.
  3. Mount /metrics via prometheus_client.make_asgi_app().

The published Drill page is the canonical task list. The autograder verifies
the metrics surface, header behavior, and a JSON log line is emitted.
"""

import contextvars
import json
import logging
import time
import uuid

from fastapi import FastAPI
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app
from pydantic import BaseModel
from starlette.datastructures import MutableHeaders


# TODO: declare requests_total Counter (labels: path, status) at module scope.
# TODO: declare request_latency_seconds Histogram at module scope.
#       Labels: ["path"]. Use this explicit bucket sequence
#       (do NOT use prometheus_client.Histogram's DEFAULT_BUCKETS --
#       the published Drill guide pins these exact values):
#         buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10]
requests_total = Counter(
    "requests_total",
    "Total HTTP requests",
    ["path", "status"],
)
request_latency_seconds = Histogram(
    "request_latency_seconds",
    "Request latency in seconds",
    ["path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10],
)
inflight_requests = Gauge("inflight_requests", "In-flight requests")


# TODO: declare a module-level ContextVar named request_id_var (default "").
request_id_var = contextvars.ContextVar("request_id", default="")


# TODO: implement RequestIdMiddleware.
#   - On entry: generate uuid4().hex and store it in request_id_var.
#   - On response: set the X-Request-ID header.
class RequestIdMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid.uuid4().hex
        token = request_id_var.set(request_id)

        async def send_with_request_id(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_id_var.reset(token)


# TODO: implement StructuredLoggingMiddleware.
#   - Time the request.
#   - Emit one JSON line at INFO level via the logging module with keys:
#     ts, level, request_id, path, status, latency_ms.
#   - Do NOT use print(...).
class StructuredLoggingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status = None

        async def send_with_status(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        finally:
            latency_ms = (time.perf_counter() - start) * 1000
            logging.getLogger("app").info(
                json.dumps(
                    {
                        "ts": time.time(),
                        "level": "INFO",
                        "request_id": request_id_var.get(),
                        "path": scope["path"],
                        "status": status,
                        "latency_ms": latency_ms,
                    }
                )
            )


# TODO: implement MetricsMiddleware.
#   - On entry: increment inflight_requests.
#   - Time the handler.
#   - On exit (try/finally): decrement inflight_requests, increment
#     requests_total.labels(path=..., status=...).inc(),
#     call request_latency_seconds.labels(path=...).observe(elapsed).
class MetricsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        path = scope["path"]
        if path.startswith("/metrics"):
            await self.app(scope, receive, send)
            return

        status = None
        inflight_requests.inc()

        async def send_with_status(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = str(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        except Exception:
            status = "500"
            raise
        finally:
            elapsed = time.perf_counter() - start
            inflight_requests.dec()
            if status is not None:
                requests_total.labels(path=path, status=status).inc()
                request_latency_seconds.labels(path=path).observe(elapsed)


class EchoRequest(BaseModel):
    message: str


app = FastAPI(title="M11 Drill — Toy FastAPI Service")


# TODO: wire the three middlewares onto `app` in the correct order.
#       Last add_middleware is outermost (request-id outer, metrics inner).
app.add_middleware(MetricsMiddleware)
app.add_middleware(StructuredLoggingMiddleware)
app.add_middleware(RequestIdMiddleware)


# TODO: mount /metrics on `app` using make_asgi_app().
app.mount("/metrics", make_asgi_app())


# ---------------------------------------------------------------------------
# Endpoints (do not modify — these are what the autograder hits with traffic).
# ---------------------------------------------------------------------------


@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.message}


@app.get("/sum")
def sum_endpoint(a: int = 0, b: int = 0):
    return {"sum": a + b}

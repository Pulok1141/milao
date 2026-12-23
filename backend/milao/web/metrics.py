"""Numbers for a monitoring system, in the format Prometheus reads."""

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import CaseRow, RunRow


class Metrics:
    def __init__(self):
        self.registry = CollectorRegistry()
        self._requests = Counter(
            "milao_requests_total",
            "Requests",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self._seconds = Histogram(
            "milao_request_seconds", "Time to answer", ["route"], registry=self.registry
        )
        self._cases = Gauge(
            "milao_cases", "Cases not yet closed", ["status"], registry=self.registry
        )
        self._last_run = Gauge(
            "milao_last_run_timestamp_seconds", "Last reconciliation", registry=self.registry
        )

    def request(self, method: str, route: str, status: int, seconds: float) -> None:
        self._requests.labels(method, route, status).inc()
        self._seconds.labels(route).observe(seconds)

    def text(self, session: Session) -> bytes:
        query = select(CaseRow.status, func.count()).group_by(CaseRow.status)
        counts = dict(session.execute(query).all())
        for status in ("open", "pending"):
            self._cases.labels(status).set(counts.get(status, 0))
        if last := session.scalar(select(func.max(RunRow.as_of))):
            self._last_run.set(last.timestamp())
        return generate_latest(self.registry)

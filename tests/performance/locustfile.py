"""Locust scenarios.

  ApiUser   - ordinary read/write API traffic.
  QueueUser - queued processing: submits a source, polls the job, and reports
              "queue wait" (queued_at -> started_at) and "processing duration"
              (started_at -> finished_at) as custom Locust metrics.

Run (headless example):
  locust -f tests/performance/locustfile.py --host http://localhost:8000 \
         --users 10 --spawn-rate 2 --run-time 60s --headless --csv tests/performance/results/run
Use JOB_EXECUTION=celery to see real queue wait; with inline execution it is ~0.
"""
import time
import uuid
from datetime import datetime

from locust import HttpUser, between, task

NOTES = (
    "Customers must be able to book a table online.\n"
    "Administrators must be able to cancel any reservation.\n"
    "The booking search should be fast.\n"
    "Customers can cancel a reservation but the cancellation deadline is not decided yet.\n"
)


def _parse(ts: str | None) -> float | None:
    return datetime.fromisoformat(ts).timestamp() if ts else None


class Base(HttpUser):
    abstract = True
    wait_time = between(0.5, 2)

    def on_start(self) -> None:
        email = f"load-{uuid.uuid4().hex[:8]}@example.com"
        r = self.client.post("/api/auth/dev-login", json={"email": email}, name="POST /api/auth/dev-login")
        self.h = {"Authorization": f"Bearer {r.json()['token']}"}
        self.pid = self.client.post("/api/projects", json={"name": "Load test project"}, headers=self.h,
                                    name="POST /api/projects").json()["id"]

    def _report(self, name: str, seconds: float) -> None:
        self.environment.events.request.fire(request_type="JOB", name=name, response_time=seconds * 1000,
                                             response_length=0, exception=None, context={})


class ApiUser(Base):
    weight = 4

    def on_start(self) -> None:
        super().on_start()
        self.client.post(f"/api/projects/{self.pid}/sources/paste", json={"title": "seed", "text": NOTES}, headers=self.h,
                         name="POST /sources/paste")

    @task(5)
    def list_projects(self) -> None:
        self.client.get("/api/projects", headers=self.h, name="GET /api/projects")

    @task(5)
    def list_requirements(self) -> None:
        self.client.get(f"/api/projects/{self.pid}/requirements", headers=self.h, name="GET /requirements")

    @task(3)
    def search(self) -> None:
        self.client.get(f"/api/projects/{self.pid}/search", params={"q": "book a table"}, headers=self.h, name="GET /search")

    @task(2)
    def memory(self) -> None:
        self.client.get(f"/api/projects/{self.pid}/memory", headers=self.h, name="GET /memory")

    @task(1)
    def health(self) -> None:
        self.client.get("/ready", name="GET /ready")


class QueueUser(Base):
    weight = 1
    wait_time = between(2, 5)

    @task
    def process_source(self) -> None:
        t0 = time.time()
        r = self.client.post(f"/api/projects/{self.pid}/sources/paste", headers=self.h, name="POST /sources/paste (enqueue)",
                             json={"title": f"load {uuid.uuid4().hex[:6]}", "text": NOTES + f"\nNote {uuid.uuid4()}: Staff must print a daily list."})
        if r.status_code != 202:
            return
        job_id = r.json()["job"]["id"]
        for _ in range(120):
            j = self.client.get(f"/api/projects/{self.pid}/jobs/{job_id}", headers=self.h, name="GET /jobs/{id}").json()
            if j["status"] in ("succeeded", "failed"):
                q, s, f = _parse(j["queued_at"]), _parse(j["started_at"]), _parse(j["finished_at"])
                if q and s:
                    self._report("queue wait", max(s - q, 0))
                if s and f:
                    self._report("processing duration", max(f - s, 0))
                self._report("end-to-end (submit -> done)", time.time() - t0)
                return
            time.sleep(0.5)

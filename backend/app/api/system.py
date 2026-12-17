import time
from collections import defaultdict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import BackgroundJob

router = APIRouter(tags=["system"])
_counts: dict[tuple[str, int], int] = defaultdict(int)
_lat_sum: dict[str, float] = defaultdict(float)
_lat_n: dict[str, int] = defaultdict(int)


def install_metrics(app) -> None:  # noqa: ANN001
    @app.middleware("http")
    async def _metrics(request: Request, call_next):  # noqa: ANN001, ANN202
        t0 = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        _counts[(path, response.status_code)] += 1
        _lat_sum[path] += time.perf_counter() - t0
        _lat_n[path] += 1
        return response


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:  # noqa: BLE001
        raise AppError(503, "not_ready", "Database is not reachable") from e
    return {"status": "ready"}


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(db: Session = Depends(get_db)) -> str:
    lines = ["# TYPE http_requests_total counter"]
    for (path, code), n in sorted(_counts.items()):
        lines.append(f'http_requests_total{{path="{path}",status="{code}"}} {n}')
    lines.append("# TYPE http_request_seconds_sum counter")
    for path, s in sorted(_lat_sum.items()):
        lines.append(f'http_request_seconds_sum{{path="{path}"}} {s:.6f}')
        lines.append(f'http_request_seconds_count{{path="{path}"}} {_lat_n[path]}')
    lines.append("# TYPE background_jobs gauge")
    for status, n in db.execute(select(BackgroundJob.status, func.count()).group_by(BackgroundJob.status)).all():
        lines.append(f'background_jobs{{status="{status}"}} {n}')
    return "\n".join(lines) + "\n"

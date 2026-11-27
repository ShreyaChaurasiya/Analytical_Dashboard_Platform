import logging
import time
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import require_role
from app.api.routes.auth import router as auth_router
from app.api.routes.datasets import router as datasets_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.analysis import router as analysis_router
from app.api.routes.quality import router as quality_router
from app.api.routes.reports import router as reports_router
from app.api.routes.settings import router as settings_router
from app.api.routes.jobs import router as jobs_router
from app.core.config import settings
from app.core.observability import configure_logging, request_id_context

configure_logging()
logger = logging.getLogger("adp.http")
app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def structured_request_log(request: Request, call_next):
    request_id = uuid4().hex
    context_token = request_id_context.set(request_id)
    start_time = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception:
        logger.exception(
            "Unhandled request error",
            extra={"method": request.method, "path": request.url.path, "status_code": 500},
        )
        raise
    finally:
        logger.info(
            "HTTP request completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": status_code,
                "duration_ms": round((time.perf_counter() - start_time) * 1000, 2),
            },
        )
        request_id_context.reset(context_token)


@app.get("/api/Check_Status")
def Health():
    return {"status": "ok"}

@app.get("/api/greet")
def greet():
    return {"message":"Welcome To Platform"}

app.include_router(auth_router, prefix="/api/auth")

app.include_router(
    datasets_router,
    prefix="/api/datasets",
    dependencies=[Depends(require_role("admin", "analyst"))],
)
app.include_router(
    dashboard_router,
    prefix="/api/dashboard",
    dependencies=[Depends(require_role("admin", "analyst"))],
)
app.include_router(
    analysis_router,
    prefix="/api/analysis",
    dependencies=[Depends(require_role("admin", "analyst"))],
)
app.include_router(
    jobs_router,
    prefix="/api",
    dependencies=[Depends(require_role("admin", "analyst"))],
)
app.include_router(
    quality_router,
    prefix="/api/quality",
    dependencies=[Depends(require_role("admin", "analyst"))],
)
app.include_router(
    reports_router,
    prefix="/api/reports",
    dependencies=[Depends(require_role("admin", "analyst"))],
)
app.include_router(
    settings_router,
    prefix="/api/settings",
    dependencies=[Depends(require_role("admin", "analyst"))],
)

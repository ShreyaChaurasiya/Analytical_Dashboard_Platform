from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import get_current_user
from app.api.routes.auth import router as auth_router
from app.api.routes.datasets import router as datasets_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.analysis import router as analysis_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.quality import router as quality_router
from app.api.routes.reports import router as reports_router
from app.api.routes.settings import router as settings_router
from app.core.config import settings

app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def upgrade_database_schema() -> None:
    """Apply tracked schema revisions before serving requests."""
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "head")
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
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    dashboard_router,
    prefix="/api/dashboard",
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    analysis_router,
    prefix="/api/analysis",
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    jobs_router,
    prefix="/api",
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    quality_router,
    prefix="/api/quality",
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    reports_router,
    prefix="/api/reports",
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    settings_router,
    prefix="/api/settings",
    dependencies=[Depends(get_current_user)],
)

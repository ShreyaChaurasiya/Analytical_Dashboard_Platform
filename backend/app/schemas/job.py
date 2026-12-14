"""Background analysis job response."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class AnalysisJobResponse(BaseModel):
    id: str
    dataset_id: int
    status: Literal["queued", "running", "completed", "failed"]
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None

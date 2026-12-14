"""Processing job API response shape."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    dataset_id: int
    type: str
    status: Literal["queued", "running", "done", "failed"]
    progress: int
    error: str | None
    analysis_id: int | None
    created_at: datetime
    started_at: datetime | None
    updated_at: datetime
    finished_at: datetime | None

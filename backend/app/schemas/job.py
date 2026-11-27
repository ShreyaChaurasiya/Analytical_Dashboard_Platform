"""Background job API response shapes."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class JobCreated(BaseModel):
    id: str
    status: str
    progress: int
    status_url: str


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    dataset_id: int
    dataset_version_id: int
    type: str
    status: str
    progress: int = Field(ge=0, le=100)
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

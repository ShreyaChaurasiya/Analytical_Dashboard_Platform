"""Dashboard export request and response shapes."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


DashboardWidget = Literal[
    "custom-chart",
    "value-distribution",
    "numeric-profile",
    "missing-values",
    "column-overview",
    "insights",
    "data-quality",
    # Keep accepting saved layouts created before the quality panel replaced correlations.
    "correlations",
]


class DashboardLayoutUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    visible_widgets: list[DashboardWidget] = Field(min_length=1, max_length=7)
    category_column: str | None = Field(default=None, max_length=255)
    numeric_column: str | None = Field(default=None, max_length=255)
    x_axis_column: str | None = Field(default=None, max_length=255)
    y_axis_column: str | None = Field(default=None, max_length=255)
    series_column: str | None = Field(default=None, max_length=255)
    distribution_chart: Literal["bar", "column", "pie", "donut"] = "bar"
    axis_chart_type: Literal["bar", "line"] = "bar"
    stacked_chart: Literal["none", "bar", "area"] = "none"
    aggregation: Literal["sum", "average", "count", "min", "max"] = "sum"
    axis_aggregation: Literal["sum", "average", "count", "min", "max"] = "sum"

    @field_validator("title")
    @classmethod
    def reject_blank_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The dashboard title cannot be blank.")
        return value

    @field_validator("visible_widgets")
    @classmethod
    def reject_duplicate_widgets(cls, value: list[DashboardWidget]) -> list[DashboardWidget]:
        if len(set(value)) != len(value):
            raise ValueError("Dashboard widgets must be unique.")
        return value


class DashboardLayout(DashboardLayoutUpdate):
    pass


class DashboardExportCreate(BaseModel):
    dataset_id: int | None = Field(default=None, ge=1)
    time_range: Literal["all", "7", "30"] = "all"


class DashboardExportSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    created_at: datetime


class DashboardTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=255)
    theme: Literal["light", "dark", "teal", "executive"] = "light"
    layout: DashboardLayoutUpdate

    @field_validator("name")
    @classmethod
    def reject_blank_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The template name cannot be blank.")
        return value


class DashboardTemplate(DashboardTemplateCreate):
    id: str
    created_at: datetime
    updated_at: datetime

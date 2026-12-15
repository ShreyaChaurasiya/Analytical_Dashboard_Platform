"""Report API request and response shapes."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.analysis import AnalysisColumn


class ReportCreate(BaseModel):
    format: str = Field(default="pdf", pattern="^(pdf|xlsx)$")


class ReportSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dataset_id: int
    analysis_id: int
    format: str
    created_at: datetime
    dataset_name: str


class ReportQualityIssue(BaseModel):
    issue_type: str
    column_name: str | None
    severity: str
    affected_rows: int
    description: str
    details: dict[str, Any] = Field(default_factory=dict)


class ReportPreview(ReportSummary):
    row_count: int
    column_count: int
    missing_cells: int
    duplicate_rows: int
    date_column: str | None = None
    columns: list[AnalysisColumn]
    quality_issues: list[ReportQualityIssue]
    dashboard_summary: str | None = None
    target: dict[str, Any] | None = None
    measure_summary: dict[str, Any] | None = None
    insights: list[dict[str, Any]] = Field(default_factory=list)
    dashboard_findings: list[dict[str, str]] = Field(default_factory=list)
    trend: list[dict[str, Any]] = Field(default_factory=list)
    segment_charts: list[dict[str, Any]] = Field(default_factory=list)
    class_feature_charts: list[dict[str, Any]] = Field(default_factory=list)
    feature_distribution_charts: list[dict[str, Any]] = Field(default_factory=list)
    measure_segment_charts: list[dict[str, Any]] = Field(default_factory=list)
    chart_recommendations: list[dict[str, Any]] = Field(default_factory=list)
    analytical_warnings: list[str] = Field(default_factory=list)

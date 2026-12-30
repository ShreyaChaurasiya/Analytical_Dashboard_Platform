"""Analysis API response shapes."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AnalysisColumn(BaseModel):
    name: str
    inferred_type: str
    detected_type: str | None = None
    classification: str | None = None
    date_format: str | None = None
    date_format_ambiguous: bool = False
    missing_count: int
    missing_percentage: float = 0
    unique_count: int
    statistics: dict[str, int | float] | None = None
    statistics_scope: dict[str, Literal["full", "sample"]] = Field(default_factory=dict)
    unique_count_scope: Literal["full", "sample"] | None = None
    histogram: list[dict[str, Any]] | None = None
    histogram_scope: Literal["full", "sample"] | None = None
    top_values: list[dict[str, Any]]
    top_values_scope: Literal["full", "sample"] | None = None


class AnalysisResults(BaseModel):
    row_count: int
    column_count: int
    missing_cells: int
    duplicate_rows: int
    columns: list[AnalysisColumn]
    correlations: dict[str, dict[str, float | None]]
    date_column: str | None = None
    measure_column: str | None = None
    trend: list[dict[str, Any]] = Field(default_factory=list)
    trend_aggregation: str | None = None
    stacked_chart: dict[str, Any] | None = None
    chart_recommendations: list[dict[str, Any]] = Field(default_factory=list)
    filters: list[dict[str, Any]] = Field(default_factory=list)
    insights: list[dict[str, Any]] = Field(default_factory=list)
    dataset_summary: str | None = None
    target: dict[str, Any] | None = None
    classification_model: dict[str, Any] | None = None
    segment_charts: list[dict[str, Any]] = Field(default_factory=list)
    measure_summary: dict[str, Any] | None = None
    measure_segment_charts: list[dict[str, Any]] = Field(default_factory=list)
    feature_distribution_charts: list[dict[str, Any]] = Field(default_factory=list)
    class_feature_charts: list[dict[str, Any]] = Field(default_factory=list)
    analytical_warnings: list[str] = Field(default_factory=list)
    supporting_metrics: dict[str, Any] = Field(default_factory=dict)
    axis_charts: dict[str, Any] = Field(default_factory=dict)
    analysis_scope: dict[str, Any] | None = None
    preparation_summary: dict[str, Any] = Field(default_factory=dict)


class AnalysisResponse(BaseModel):
    id: int
    dataset_id: int
    dataset_version_id: int
    created_at: datetime
    quality_issue_count: int
    results: AnalysisResults


class AnalysisFilterRequest(BaseModel):
    filters: dict[str, Any] = Field(default_factory=dict)


class ManualChartRequest(BaseModel):
    dimension: str = Field(min_length=1, max_length=255)
    measure: str | None = Field(default=None, max_length=255)
    aggregation: str = Field(default="sum", pattern="^(sum|average|count|min|max)$")
    chart_type: str = Field(default="bar", pattern="^(bar|line|area|pie|donut|scatter|histogram)$")


class InteractiveChartRequest(BaseModel):
    chart_type: Literal["histogram", "bar", "line", "scatter", "donut"]
    category_column: str | None = Field(default=None, max_length=255)
    series_column: str | None = Field(default=None, max_length=255)
    date_column: str | None = Field(default=None, max_length=255)
    measure_column: str | None = Field(default=None, max_length=255)
    x_column: str | None = Field(default=None, max_length=255)
    y_column: str | None = Field(default=None, max_length=255)
    z_column: str | None = Field(default=None, max_length=255)
    aggregation: Literal["sum", "average", "count"] = "count"
    filters: dict[str, Any] = Field(default_factory=dict)
    exclude_missing: bool = False
    top_n: int = Field(default=10, ge=1, le=100)
    include_other: bool = True
    sort_by: Literal["value", "label"] = "value"
    sort_direction: Literal["ascending", "descending"] = "descending"
    title: str = Field(default="", max_length=120)


class ColumnTypeOverridesUpdate(BaseModel):
    overrides: dict[str, Literal["numeric", "categorical", "boolean", "datetime"] | None]


class GuidedDashboardColumnOption(BaseModel):
    name: str
    kind: Literal["categorical", "boolean", "numeric", "datetime", "empty"]
    can_be_outcome: bool
    can_be_topic: bool
    values: list[str] = Field(default_factory=list)
    default_value: str | None = None


class GuidedDashboardOptionsResponse(BaseModel):
    columns: list[GuidedDashboardColumnOption]
    default_outcome_column: str | None = None
    analysis_scope: dict[str, Any]


GuidedChartType = Literal[
    "bar",
    "column",
    "line",
    "area",
    "pie",
    "donut",
    "circle",
    "table",
    "lollipop",
    "dot",
    "radar",
    "waffle",
    "bubble",
]


class GuidedDashboardRequest(BaseModel):
    outcome_column: str = Field(min_length=1, max_length=255)
    outcome_value: str | None = Field(default=None, max_length=255)
    topic_columns: list[str] = Field(min_length=1, max_length=2)
    chart_type: GuidedChartType = "bar"


class GuidedDashboardPoint(BaseModel):
    label: str
    value: float
    records: int
    outcome_count: int | None = None


class GuidedDashboardComparison(BaseModel):
    title: str
    topic_columns: list[str]
    points: list[GuidedDashboardPoint]
    omitted_small_groups: int = 0


class GuidedDashboardReversePoint(BaseModel):
    label: str
    value: float
    records: int


class GuidedDashboardReverseGroup(BaseModel):
    outcome_value: str
    records: int
    points: list[GuidedDashboardReversePoint]


class GuidedDashboardReverseComparison(BaseModel):
    topic_columns: list[str]
    outcome_groups: list[GuidedDashboardReverseGroup]
    omitted_small_groups: int = 0


class GuidedDashboardResponse(BaseModel):
    outcome_column: str
    outcome_value: str | None
    outcome_kind: Literal["categorical", "boolean", "numeric", "datetime"]
    metric: Literal["percentage", "average"]
    chart_type: GuidedChartType
    topic_columns: list[str]
    comparisons: list[GuidedDashboardComparison]
    reverse_comparisons: list[GuidedDashboardReverseComparison] = Field(default_factory=list)
    classification_model: dict[str, Any] | None = None
    minimum_group_size: int
    analysis_scope: dict[str, Any]

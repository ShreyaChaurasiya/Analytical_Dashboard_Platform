"""PDF and Excel reports built from the dashboard's stored analysis."""

import json
import math
from datetime import datetime, timezone
from io import BytesIO
from xml.sax.saxutils import escape as escape_xml

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    Flowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class _DashboardBarChart(Flowable):
    def __init__(self, rows: list[tuple[str, float, str]]):
        super().__init__()
        self.rows = rows

    def wrap(self, available_width, available_height):
        self.width = available_width
        self.height = max(28, len(self.rows) * 19 + 10)
        return self.width, self.height

    def draw(self):
        if not self.rows:
            return
        canvas = self.canv
        label_width = min(175, self.width * 0.28)
        value_width = 92
        bar_x = label_width + 8
        bar_width = max(50, self.width - bar_x - value_width - 8)
        minimum = min(0, min(row[1] for row in self.rows))
        maximum = max(0, max(row[1] for row in self.rows))
        span = maximum - minimum or 1
        zero_x = bar_x + bar_width * (0 - minimum) / span
        canvas.setFont("Helvetica", 7)
        for index, (label, value, detail) in enumerate(self.rows):
            y = self.height - 16 - index * 19
            canvas.setFillColor(colors.HexColor("#42566b"))
            canvas.drawString(0, y + 3, _plain_pdf_text(label)[:34])
            canvas.setFillColor(colors.HexColor("#edf2f4"))
            canvas.roundRect(bar_x, y, bar_width, 10, 3, fill=1, stroke=0)
            scaled_x = bar_x + bar_width * (0 - minimum) / span
            scaled_value_x = bar_x + bar_width * (value - minimum) / span
            canvas.setFillColor(colors.HexColor("#2a9572"))
            canvas.roundRect(
                min(scaled_x, scaled_value_x),
                y,
                max(1, abs(scaled_value_x - scaled_x)),
                10,
                3,
                fill=1,
                stroke=0,
            )
            canvas.setFillColor(colors.HexColor("#20344a"))
            canvas.drawRightString(self.width, y + 2, _plain_pdf_text(detail)[:38])


def _column_rows(results: dict) -> list[dict]:
    rows = []
    for column in results.get("columns", []):
        statistics = column.get("statistics") or {}
        rows.append(
            {
                "Column": column["name"],
                "Type": column["inferred_type"],
                "Classification": column.get("classification") or column["inferred_type"],
                "Missing": column["missing_count"],
                "Missing %": column.get("missing_percentage", 0),
                "Unique": column["unique_count"],
                "Mean": statistics.get("mean"),
                "Median": statistics.get("median"),
                "Minimum": statistics.get("minimum"),
                "Maximum": statistics.get("maximum"),
                "Top values": ", ".join(
                    f"{item['value']} ({item['count']})"
                    for item in column.get("top_values", [])
                ),
            }
        )
    return rows


def _excel_safe(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _format_value(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return "—"
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return str(value)


def _safe_pdf_text(value) -> str:
    text = "" if value is None else str(value)
    return escape_xml(text.encode("cp1252", "replace").decode("cp1252"))


def _plain_pdf_text(value) -> str:
    return ("" if value is None else str(value)).encode("cp1252", "replace").decode("cp1252")


def _paragraph(value, style):
    return Paragraph(_safe_pdf_text(value), style)


def _paragraph_markup(markup, style):
    return Paragraph(markup, style)


def _target_summary_rows(analysis: dict) -> list[dict]:
    target = analysis.get("target") or {}
    class_counts = target.get("class_counts") or {}
    total = sum(class_counts.values())
    return [
        {
            "Class": str(label),
            "Records": int(count),
            "Share": f"{count / total * 100:.1f}%" if total else "—",
        }
        for label, count in sorted(class_counts.items(), key=lambda item: item[1], reverse=True)
    ]


def _chart_sections(
    analysis: dict,
) -> list[tuple[str, str, list[list[str]], list[tuple[str, float, str]]]]:
    sections = []
    target = analysis.get("target") or {}
    positive_label = target.get("positive_label")

    if target.get("class_counts"):
        target_rows = _target_summary_rows(analysis)
        rows = [["Class", "Records", "Share"]]
        rows.extend(
            [[row["Class"], _format_value(row["Records"]), row["Share"]] for row in target_rows]
        )
        visual_rows = [
            (
                row["Class"],
                float(row["Records"]),
                f"{row['Share']} · {_format_value(row['Records'])} records",
            )
            for row in target_rows
        ]
        sections.append((
            f"{target.get('column', 'Outcome')} distribution",
            "Observed record counts in each outcome class.",
            rows,
            visual_rows,
        ))

    for chart in analysis.get("segment_charts", []):
        rows = [["Feature group", f"{positive_label or 'Positive'} rate", "Records"]]
        rows.extend(
            [
                [
                    str(point.get("label", "")),
                    f"{_format_value(point.get('rate'))}%",
                    _format_value(point.get("count")),
                ]
                for point in chart.get("points", [])
            ]
        )
        visual_rows = [
            (
                str(point.get("label", "")),
                float(point.get("rate") or 0),
                f"{_format_value(point.get('rate'))}% · {_format_value(point.get('count'))} records",
            )
            for point in chart.get("points", [])
        ]
        if len(rows) > 1:
            sections.append((
                f"{chart.get('title', chart.get('dimension', 'Feature'))} · outcome rate",
                chart.get("subtitle") or "Outcome rate by feature group.",
                rows,
                visual_rows,
            ))

    for chart in analysis.get("class_feature_charts", []):
        rows = [["Feature group", "Records", "Observed class mix"]]
        visual_rows = []
        for point in chart.get("points", []):
            group_total = int(point.get("count") or 0)
            class_counts = point.get("class_counts") or {}
            mix = "; ".join(
                f"{label}: {_format_value(count)}"
                for label, count in sorted(class_counts.items(), key=lambda item: item[1], reverse=True)
                if count
            ) or "—"
            rows.append([
                str(point.get("label", "")),
                _format_value(group_total),
                mix,
            ])
            visual_rows.append((
                str(point.get("label", "")),
                float(group_total),
                f"{_format_value(group_total)} records",
            ))
        if len(rows) > 1:
            sections.append((
                f"{chart.get('title', chart.get('dimension', 'Feature'))} · class mix",
                chart.get("subtitle") or "Observed target classes within each feature group.",
                rows,
                visual_rows,
            ))

    for chart in analysis.get("measure_segment_charts", []):
        measure = chart.get("measure_column") or "Measure"
        rows = [["Feature group", f"Average {measure}", "Records"]]
        rows.extend(
            [
                [
                    str(point.get("label", "")),
                    _format_value(point.get("value")),
                    _format_value(point.get("count")),
                ]
                for point in chart.get("points", [])
            ]
        )
        visual_rows = [
            (
                str(point.get("label", "")),
                float(point.get("value") or 0),
                f"{_format_value(point.get('value'))} · {_format_value(point.get('count'))} records",
            )
            for point in chart.get("points", [])
        ]
        if len(rows) > 1:
            sections.append((
                f"{chart.get('title', chart.get('dimension', 'Feature'))} · measure comparison",
                chart.get("subtitle") or f"Average {measure} by feature group.",
                rows,
                visual_rows,
            ))

    for chart in analysis.get("feature_distribution_charts", []):
        rows = [["Feature value", "Records"]]
        rows.extend(
            [
                [str(point.get("label", "")), _format_value(point.get("count"))]
                for point in chart.get("points", [])
            ]
        )
        visual_rows = [
            (
                str(point.get("label", "")),
                float(point.get("count") or 0),
                f"{_format_value(point.get('count'))} records",
            )
            for point in chart.get("points", [])
        ]
        if len(rows) > 1:
            sections.append((
                f"{chart.get('title', chart.get('dimension', 'Feature'))} · value distribution",
                chart.get("subtitle") or "Record counts for the most frequent values.",
                rows,
                visual_rows,
            ))

    if not target:
        for column in [
            item for item in analysis.get("columns", [])
            if item.get("inferred_type") == "numeric"
            and item.get("classification") != "identifier"
            and item.get("histogram")
        ][:8]:
            rows = [["Value range", "Records"]]
            rows.extend(
                [
                    [
                        f"{_format_value(bin_.get('start'))} – {_format_value(bin_.get('end'))}",
                        _format_value(bin_.get("count")),
                    ]
                    for bin_ in column["histogram"]
                ]
            )
            visual_rows = [
                (
                    f"{_format_value(bin_.get('start'))} – {_format_value(bin_.get('end'))}",
                    float(bin_.get("count") or 0),
                    f"{_format_value(bin_.get('count'))} records",
                )
                for bin_ in column["histogram"]
            ]
            sections.append((
                f"{column['name']} · numeric distribution",
                "Record frequency across the value ranges shown on the dashboard.",
                rows,
                visual_rows,
            ))

    trend = analysis.get("trend") or []
    if trend:
        rows = [["Period", "Value", "Records"]]
        rows.extend(
            [
                [
                    str(point.get("period", "")),
                    _format_value(point.get("value")),
                    _format_value(point.get("count")),
                ]
                for point in trend
            ]
        )
        visual_rows = [
            (
                str(point.get("period", "")),
                float(point.get("value") or 0),
                f"{_format_value(point.get('value'))} · {_format_value(point.get('count'))} records",
            )
            for point in trend
        ]
        sections.append((
            f"{analysis.get('measure_column') or 'Measure'} over time",
            f"Trend grouped by {analysis.get('date_column') or 'date'}.",
            rows,
            visual_rows,
        ))

    return sections


def _chart_data_rows(analysis: dict) -> list[dict]:
    rows = []
    for title, subtitle, table, _ in _chart_sections(analysis):
        headers = table[0]
        for point in table[1:]:
            records_index = next(
                (index for index, header in enumerate(headers) if header.casefold() == "records"),
                None,
            )
            metric_indexes = [
                index for index, header in enumerate(headers)
                if index > 0 and index != records_index
            ]
            rows.append({
                "Dashboard chart": title,
                "Description": subtitle,
                "Group / value": point[0],
                "Records": point[records_index] if records_index is not None else "",
                "Metric": " / ".join(headers[index] for index in metric_indexes),
                "Metric value / class mix": " | ".join(point[index] for index in metric_indexes),
            })
    return rows


def build_dashboard_findings(analysis: dict) -> list[dict[str, str]]:
    findings = []
    target = analysis.get("target") or {}
    measure = analysis.get("measure_summary") or {}
    measure_points = [
        {
            **point,
            "dimension": chart.get("dimension", "Feature"),
            "dimension_title": chart.get("title", chart.get("dimension", "Feature")),
        }
        for chart in analysis.get("measure_segment_charts", [])
        for point in chart.get("points", [])
    ]

    if target.get("positive_label"):
        segments = [
            {
                **point,
                "dimension_title": chart.get("title", chart.get("dimension", "Feature")),
            }
            for chart in analysis.get("segment_charts", [])
            for point in chart.get("points", [])
            if int(point.get("count") or 0) >= 30
        ]
        segments.sort(key=lambda point: float(point.get("rate") or 0), reverse=True)
        if segments:
            highest = segments[0]
            findings.append({
                "finding": (
                    f"{highest['label']} in {highest['dimension_title']} has the highest observed "
                    f"{target['positive_label']} rate: {_format_value(highest['rate'])}% across "
                    f"{_format_value(highest['count'])} records."
                ),
                "action": "Check the group size, data quality, and collection context before deciding whether follow-up is appropriate.",
            })
            lowest = next(
                (
                    point for point in reversed(segments)
                    if point["dimension_title"] != highest["dimension_title"]
                    or point["label"] != highest["label"]
                ),
                None,
            )
            if lowest:
                findings.append({
                    "finding": (
                        f"{lowest['label']} in {lowest['dimension_title']} has the lowest observed "
                        f"{target['positive_label']} rate: {_format_value(lowest['rate'])}% across "
                        f"{_format_value(lowest['count'])} records."
                    ),
                    "action": "Compare group sizes and collection conditions; a lower rate does not establish a protective cause.",
                })
        else:
            findings.append({
                "finding": "No segment comparison has at least 30 records to support a stable rate comparison.",
                "action": "Review group definitions or gather more records before comparing outcome rates.",
            })

    elif measure_points:
        measure_points.sort(key=lambda point: float(point.get("value") or 0), reverse=True)
        highest = measure_points[0]
        findings.append({
            "finding": (
                f"{highest['label']} in {highest['dimension_title']} has the highest average "
                f"{measure.get('column', 'measure')}: {_format_value(highest['value'])} across "
                f"{_format_value(highest['count'])} records."
            ),
            "action": "Check the group size, metric definition, and units; compare the source records before drawing conclusions.",
        })
        lowest = next(
            (
                point for point in reversed(measure_points)
                if point["dimension_title"] != highest["dimension_title"]
                or point["label"] != highest["label"]
            ),
            None,
        )
        if lowest:
            findings.append({
                "finding": (
                    f"{lowest['label']} in {lowest['dimension_title']} has the lowest average "
                    f"{measure.get('column', 'measure')}: {_format_value(lowest['value'])} across "
                    f"{_format_value(lowest['count'])} records."
                ),
                "action": "Review whether the difference matters for your use case; this comparison does not show what caused it.",
            })

    elif target.get("class_counts"):
        class_counts = target["class_counts"]
        label, count = max(class_counts.items(), key=lambda item: item[1])
        total = int(target.get("labeled_count") or analysis.get("row_count") or 0)
        findings.append({
            "finding": (
                f"{label} is the most frequent {target.get('column', 'outcome')} class, with "
                f"{_format_value(count)} of {_format_value(total)} labeled records "
                f"({float(count) / max(1, total) * 100:.1f}%)."
            ),
            "action": (
                "Compare the class mix across feature groups and review the source data before acting."
                if analysis.get("class_feature_charts")
                else "Review the class distribution and dataset documentation; no feature-group comparisons were available."
            ),
        })

    else:
        category_candidates = [
            {
                **chart["points"][0],
                "dimension_title": chart.get("title", chart.get("dimension", "Feature")),
            }
            for chart in analysis.get("feature_distribution_charts", [])
            if chart.get("points")
        ]
        if category_candidates:
            highest_category = max(category_candidates, key=lambda point: int(point.get("count") or 0))
            findings.append({
                "finding": (
                    f"{highest_category['label']} is the most frequent displayed value in "
                    f"{highest_category['dimension_title']} ({_format_value(highest_category['count'])} records)."
                ),
                "action": "Check whether this distribution matches expectations and review other features separately; these charts do not establish relationships between them.",
            })
        else:
            numeric_ranges = [
                {
                    **bin_,
                    "dimension_title": column["name"],
                }
                for column in analysis.get("columns", [])
                if column.get("inferred_type") == "numeric"
                and column.get("classification") != "identifier"
                and column.get("histogram")
                for bin_ in column["histogram"]
            ]
            if numeric_ranges:
                highest_range = max(numeric_ranges, key=lambda point: int(point.get("count") or 0))
                findings.append({
                    "finding": (
                        f"{_format_value(highest_range.get('start'))}–{_format_value(highest_range.get('end'))} "
                        f"is the most populated displayed range in {highest_range['dimension_title']} "
                        f"({_format_value(highest_range.get('count'))} records)."
                    ),
                    "action": "Review the histogram and units to understand where values concentrate; this single-feature pattern does not explain why it occurs.",
                })
            else:
                findings.append({
                    "finding": "There were not enough suitable feature values to produce an automatic group comparison.",
                    "action": "Use dashboard filters or Build a chart to explore a specific field, and verify its definition before interpreting it.",
                })

    missing_cells = int(analysis.get("missing_cells") or 0)
    duplicate_rows = int(analysis.get("duplicate_rows") or 0)
    if missing_cells or duplicate_rows:
        findings.append({
            "finding": (
                f"{_format_value(missing_cells)} missing cells and "
                f"{_format_value(duplicate_rows)} duplicate rows were detected."
            ),
            "action": "Review affected fields and duplicate records before relying on group averages or counts.",
        })
    return findings


def _excel_summary_rows(dataset_name: str, analysis: dict, issues: list[dict]) -> list[dict]:
    target = analysis.get("target") or {}
    measure = analysis.get("measure_summary") or {}
    focus = (
        f"Outcome: {target.get('column')}"
        if target
        else f"Measure: {measure.get('column')}"
        if measure
        else "Feature distributions"
    )
    rows = [
        {"Section": "Dataset", "Metric": "Name", "Value": dataset_name},
        {"Section": "Dataset", "Metric": "Generated at", "Value": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        {"Section": "Dataset", "Metric": "Dashboard focus", "Value": focus},
        {"Section": "Overview", "Metric": "Records", "Value": analysis.get("row_count", 0)},
        {"Section": "Overview", "Metric": "Features", "Value": analysis.get("column_count", 0)},
        {"Section": "Data quality", "Metric": "Missing cells", "Value": analysis.get("missing_cells", 0)},
        {"Section": "Data quality", "Metric": "Duplicate rows", "Value": analysis.get("duplicate_rows", 0)},
        {"Section": "Data quality", "Metric": "Quality findings", "Value": len(issues)},
    ]

    if target.get("positive_label"):
        rows.extend([
            {"Section": "Outcome", "Metric": "Outcome feature", "Value": target.get("column", "")},
            {"Section": "Outcome", "Metric": "Positive class", "Value": target["positive_label"]},
            {"Section": "Outcome", "Metric": "Positive rate", "Value": target.get("positive_rate", 0), "Notes": "%"},
        ])
    elif target.get("class_counts"):
        for label, count in sorted(target["class_counts"].items(), key=lambda item: item[1], reverse=True):
            rows.append({"Section": "Outcome classes", "Metric": str(label), "Value": count})

    if measure:
        rows.extend([
            {"Section": "Measure", "Metric": "Selected feature", "Value": measure.get("column", "")},
            {"Section": "Measure", "Metric": "Average", "Value": measure.get("mean")},
            {"Section": "Measure", "Metric": "Median", "Value": measure.get("median")},
            {"Section": "Measure", "Metric": "Minimum", "Value": measure.get("minimum")},
            {"Section": "Measure", "Metric": "Maximum", "Value": measure.get("maximum")},
        ])

    for index, insight in enumerate(analysis.get("insights", []), 1):
        rows.append({
            "Section": "Dashboard insight",
            "Metric": f"{index}. {insight.get('kind', 'finding')}",
            "Value": insight.get("text", ""),
        })
    return rows


def _quality_rows(issues: list[dict]) -> list[dict]:
    ordered_issues = sorted(
        issues,
        key=lambda issue: (
            SEVERITY_ORDER.get(str(issue.get("severity", "")).lower(), 3),
            -int(issue.get("affected_rows") or 0),
        ),
    )
    return [
        {
            "Severity": str(issue.get("severity", "")).upper(),
            "Issue": str(issue.get("issue_type", "")).replace("_", " "),
            "Column": issue.get("column_name") or "All columns",
            "Affected rows": issue.get("affected_rows", 0),
            "Description": issue.get("description", ""),
            "Details": json.dumps(issue.get("details") or {}, ensure_ascii=True, sort_keys=True),
        }
        for issue in ordered_issues
    ]


def _style_workbook(writer) -> None:
    header_fill = PatternFill("solid", fgColor="17324D")
    header_font = Font(color="FFFFFF", bold=True)
    for worksheet in writer.book.worksheets:
        worksheet.freeze_panes = "A2"
        if worksheet.max_row > 1 and worksheet.max_column:
            worksheet.auto_filter.ref = worksheet.dimensions
        worksheet.row_dimensions[1].height = 25
        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for column_cells in worksheet.columns:
            column_letter = column_cells[0].column_letter
            longest = max(
                (len(str(cell.value or "")) for cell in column_cells),
                default=10,
            )
            worksheet.column_dimensions[column_letter].width = min(max(longest + 2, 12), 48)
            for cell in column_cells[1:]:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        for row in range(2, worksheet.max_row + 1):
            worksheet.row_dimensions[row].height = 30

    if "Quality findings" in writer.book.sheetnames:
        worksheet = writer.book["Quality findings"]
        severity_fills = {
            "HIGH": PatternFill("solid", fgColor="FCE4E2"),
            "MEDIUM": PatternFill("solid", fgColor="FFF1D6"),
            "LOW": PatternFill("solid", fgColor="E7F1FB"),
        }
        for row in range(2, worksheet.max_row + 1):
            severity = str(worksheet.cell(row=row, column=1).value or "").upper()
            if severity in severity_fills:
                worksheet.cell(row=row, column=1).fill = severity_fills[severity]


def _build_excel_report(dataset_name: str, analysis: dict, issues: list[dict]) -> bytes:
    output = BytesIO()
    overview = pd.DataFrame(
        _excel_summary_rows(dataset_name, analysis, issues),
        columns=["Section", "Metric", "Value", "Notes"],
    )
    chart_data = pd.DataFrame(
        _chart_data_rows(analysis),
        columns=[
            "Dashboard chart",
            "Description",
            "Group / value",
            "Records",
            "Metric",
            "Metric value / class mix",
        ],
    )
    dashboard_findings = pd.DataFrame(
        [
            {
                "Dashboard finding": item["finding"],
                "Suggested action": item["action"],
            }
            for item in build_dashboard_findings(analysis)
        ],
        columns=["Dashboard finding", "Suggested action"],
    )
    columns = pd.DataFrame(
        _column_rows(analysis),
        columns=[
            "Column",
            "Type",
            "Classification",
            "Missing",
            "Missing %",
            "Unique",
            "Mean",
            "Median",
            "Minimum",
            "Maximum",
            "Top values",
        ],
    )
    findings = pd.DataFrame(
        _quality_rows(issues),
        columns=["Severity", "Issue", "Column", "Affected rows", "Description", "Details"],
    )

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for dataframe, sheet_name in (
            (overview, "Dashboard overview"),
            (chart_data, "Dashboard chart data"),
            (dashboard_findings, "Dashboard findings"),
            (columns, "Field profiles"),
            (findings, "Quality findings"),
        ):
            safe_frame = dataframe.copy()
            for column in safe_frame.select_dtypes(include="object"):
                safe_frame[column] = safe_frame[column].map(_excel_safe)
            safe_frame.to_excel(writer, sheet_name=sheet_name, index=False)
        _style_workbook(writer)
    return output.getvalue()


def _pdf_table(rows: list[list], widths: list[float], body_style) -> Table:
    header_style = ParagraphStyle(
        "ReportTableHeader",
        parent=body_style,
        textColor=colors.white,
        fontName="Helvetica-Bold",
    )
    wrapped_rows = [
        [
            cell if isinstance(cell, Paragraph) else _paragraph(cell, header_style if row_index == 0 else body_style)
            for cell in row
        ]
        for row_index, row in enumerate(rows)
    ]
    table = Table(wrapped_rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17324d")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d7e1e9")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f8fa")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def _build_pdf_report(dataset_name: str, analysis: dict, issues: list[dict]) -> bytes:
    output = BytesIO()
    generated_at = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(letter),
        rightMargin=0.55 * inch,
        leftMargin=0.55 * inch,
        topMargin=0.72 * inch,
        bottomMargin=0.58 * inch,
        title=f"{dataset_name} · Dashboard report",
        author="Analytical Dashboard Platform",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        alignment=TA_LEFT,
        textColor=colors.HexColor("#17324d"),
        fontSize=24,
        leading=29,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "ReportBody",
        parent=styles["BodyText"],
        textColor=colors.HexColor("#42566b"),
        fontSize=8.5,
        leading=12,
    )
    small_style = ParagraphStyle(
        "ReportSmall",
        parent=body_style,
        fontSize=7.5,
        leading=10,
    )
    heading_style = ParagraphStyle(
        "ReportSection",
        parent=styles["Heading2"],
        textColor=colors.HexColor("#17324d"),
        fontSize=14,
        leading=17,
        spaceBefore=11,
        spaceAfter=6,
        keepWithNext=True,
    )
    subheading_style = ParagraphStyle(
        "ReportSubsection",
        parent=styles["Heading3"],
        textColor=colors.HexColor("#236b57"),
        fontSize=10,
        leading=13,
        spaceBefore=8,
        spaceAfter=3,
        keepWithNext=True,
    )
    story = [
        _paragraph("ANALYTICAL DASHBOARD · DATA REPORT", small_style),
        Spacer(1, 5),
        _paragraph(dataset_name, title_style),
        _paragraph(f"Generated {generated_at} · Based on the latest saved dashboard analysis", body_style),
        Spacer(1, 0.18 * inch),
    ]

    target = analysis.get("target") or {}
    measure = analysis.get("measure_summary") or {}
    focus = (
        f"Outcome analysis for {target.get('column')}."
        if target
        else f"Feature comparisons centered on {measure.get('column')}."
        if measure
        else "Feature distributions and data-quality overview."
    )
    metric_data = [
        [
            _paragraph_markup(f"<b>{_format_value(analysis.get('row_count', 0))}</b><br/>Records", body_style),
            _paragraph_markup(f"<b>{_format_value(analysis.get('column_count', 0))}</b><br/>Features", body_style),
            _paragraph_markup(f"<b>{_format_value(analysis.get('missing_cells', 0))}</b><br/>Missing cells", body_style),
            _paragraph_markup(f"<b>{_format_value(analysis.get('duplicate_rows', 0))}</b><br/>Duplicate rows", body_style),
            _paragraph_markup(f"<b>{_format_value(len(issues))}</b><br/>Quality findings", body_style),
        ]
    ]
    metric_table = Table(metric_data, colWidths=[1.9 * inch] * 5, hAlign="LEFT")
    metric_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#edf5f2")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cfdfd8")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cfdfd8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story.extend([
        metric_table,
        Spacer(1, 0.16 * inch),
        _paragraph("Executive summary", heading_style),
        _paragraph(analysis.get("dataset_summary") or f"The dashboard analyzed {analysis.get('row_count', 0)} records across {analysis.get('column_count', 0)} features.", body_style),
        _paragraph_markup(f"<b>Dashboard focus:</b> {_safe_pdf_text(focus)}", body_style),
    ])

    if target.get("positive_label"):
        story.append(_paragraph_markup(
            f"<b>Outcome snapshot:</b> {_safe_pdf_text(target.get('positive_label'))} appears in "
            f"{_format_value(target.get('positive_count', 0))} labeled records "
            f"({_format_value(target.get('positive_rate', 0))}%). Rates below compare observed groups; they do not establish cause.",
            body_style,
        ))
    elif target.get("class_counts"):
        story.append(_paragraph_markup(
            f"<b>Detected outcome:</b> {_safe_pdf_text(target.get('column', ''))} "
            f"has {len(target['class_counts'])} observed classes across "
            f"{_format_value(target.get('labeled_count', 0))} labeled records.",
            body_style,
        ))
    if measure:
        story.append(_paragraph_markup(
            f"<b>Selected measure:</b> {_safe_pdf_text(measure.get('column', ''))} · "
            f"average {_format_value(measure.get('mean'))} · median {_format_value(measure.get('median'))} · "
            f"range {_format_value(measure.get('minimum'))}–{_format_value(measure.get('maximum'))}.",
            body_style,
        ))

    insights = analysis.get("insights") or []
    if insights:
        story.append(_paragraph("Dashboard insights", heading_style))
        for insight in insights:
            story.append(_paragraph_markup(
                f"• <b>{_safe_pdf_text(insight.get('kind', 'finding')).title()}:</b> "
                f"{_safe_pdf_text(insight.get('text', ''))}",
                body_style,
            ))

    dashboard_findings = build_dashboard_findings(analysis)
    if dashboard_findings:
        story.append(_paragraph("Dashboard findings and suggested actions", heading_style))
        finding_rows = [["Finding", "Suggested action"]]
        finding_rows.extend(
            [
                _paragraph(item["finding"], small_style),
                _paragraph(item["action"], small_style),
            ]
            for item in dashboard_findings
        )
        story.append(_pdf_table(
            finding_rows,
            [4.5 * inch, 5 * inch],
            small_style,
        ))

    chart_sections = _chart_sections(analysis)
    if chart_sections:
        story.append(_paragraph("Dashboard charts and comparisons", heading_style))
        story.append(_paragraph(
            "The following tables reproduce the groups, measures, and values represented in the generated dashboard.",
            body_style,
        ))
        for title, description, rows, visual_rows in chart_sections:
            story.append(_paragraph(title, subheading_style))
            story.append(_paragraph(description, small_style))
            story.append(Spacer(1, 3))
            if visual_rows:
                story.append(_DashboardBarChart(visual_rows))
                story.append(Spacer(1, 4))
            if len(rows[0]) == 2:
                widths = [6.8 * inch, 2.7 * inch]
            elif len(rows[0]) == 3:
                widths = [2.4 * inch, 1.5 * inch, 5.6 * inch]
            else:
                widths = [9.5 * inch / len(rows[0])] * len(rows[0])
            story.append(_pdf_table(rows, widths, small_style))
            story.append(Spacer(1, 0.11 * inch))

    warnings = analysis.get("analytical_warnings") or []
    story.append(_paragraph("Data quality", heading_style))
    if issues:
        issue_rows = [["Severity", "Issue", "Column", "Affected rows", "Finding"]]
        for issue in sorted(
            issues,
            key=lambda item: (
                SEVERITY_ORDER.get(str(item.get("severity", "")).lower(), 3),
                -int(item.get("affected_rows") or 0),
            ),
        ):
            issue_rows.append([
                str(issue.get("severity", "")).upper(),
                str(issue.get("issue_type", "")).replace("_", " "),
                issue.get("column_name") or "All columns",
                _format_value(issue.get("affected_rows", 0)),
                _paragraph(issue.get("description", ""), small_style),
            ])
        story.append(_pdf_table(
            issue_rows,
            [0.9 * inch, 1.55 * inch, 1.4 * inch, 1.1 * inch, 4.55 * inch],
            small_style,
        ))
    else:
        story.append(_paragraph("No quality findings were recorded for this analysis.", body_style))
    for warning in warnings:
        story.append(_paragraph(f"Analysis note: {_safe_pdf_text(warning)}", small_style))

    story.append(_paragraph("Field profiles", heading_style))
    field_rows = [["Column", "Type", "Missing", "Missing %", "Unique", "Mean", "Median", "Minimum", "Maximum", "Frequent values"]]
    for row in _column_rows(analysis):
        field_rows.append([
            row["Column"],
            row["Classification"],
            _format_value(row["Missing"]),
            f"{_format_value(row['Missing %'])}%",
            _format_value(row["Unique"]),
            _format_value(row["Mean"]),
            _format_value(row["Median"]),
            _format_value(row["Minimum"]),
            _format_value(row["Maximum"]),
            row["Top values"] or "—",
        ])
    story.append(_pdf_table(
        field_rows,
        [1.45 * inch, 1.05 * inch, 0.55 * inch, 0.7 * inch, 0.55 * inch, 0.65 * inch, 0.65 * inch, 0.7 * inch, 0.7 * inch, 2.5 * inch],
        small_style,
    ))
    story.append(Spacer(1, 0.12 * inch))
    story.append(_paragraph(
        "Interpretation: This report summarizes descriptive patterns from the selected analysis. "
        "Group differences are not evidence of causation, and outliers or missing values should be reviewed in the source context.",
        small_style,
    ))

    def draw_page(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#d7e1e9"))
        canvas.line(doc.leftMargin, 0.42 * inch, document.pagesize[0] - doc.rightMargin, 0.42 * inch)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#718198"))
        canvas.drawString(doc.leftMargin, 0.25 * inch, "Analytical Dashboard Platform")
        canvas.drawRightString(document.pagesize[0] - doc.rightMargin, 0.25 * inch, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    return output.getvalue()


def generate_report(
    file_format: str,
    dataset_name: str,
    analysis: dict,
    issues: list[dict],
) -> bytes:
    if file_format == "xlsx":
        return _build_excel_report(dataset_name, analysis, issues)
    if file_format == "pdf":
        return _build_pdf_report(dataset_name, analysis, issues)
    raise ValueError("Report format must be PDF or XLSX.")

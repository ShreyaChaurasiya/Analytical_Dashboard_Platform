import unittest
from io import BytesIO

from openpyxl import load_workbook

from app.services.report_service import generate_report


class ReportServiceTests(unittest.TestCase):
    def setUp(self):
        self.analysis = {
            "row_count": 4,
            "column_count": 3,
            "missing_cells": 1,
            "duplicate_rows": 0,
            "dataset_summary": "The dataset contains 4 records across 3 columns.",
            "date_column": None,
            "measure_column": "Revenue",
            "target": {
                "column": "Outcome",
                "positive_label": "Yes",
                "positive_count": 2,
                "positive_rate": 50.0,
                "class_counts": {"Yes": 2, "No": 2},
                "class_count": 2,
                "labeled_count": 4,
            },
            "measure_summary": {
                "column": "Revenue",
                "mean": 30,
                "median": 25,
                "minimum": 10,
                "maximum": 50,
            },
            "insights": [{"kind": "overview", "text": "Revenue is summarized by region."}],
            "segment_charts": [{
                "dimension": "Region",
                "title": "Region",
                "subtitle": "Yes rate, scale 0 to 100%",
                "points": [
                    {"label": "North", "rate": 50.0, "count": 2},
                    {"label": "South", "rate": 50.0, "count": 2},
                ],
            }],
            "class_feature_charts": [],
            "feature_distribution_charts": [],
            "measure_segment_charts": [],
            "trend": [],
            "analytical_warnings": [],
            "columns": [
                {
                    "name": "Region",
                    "inferred_type": "categorical",
                    "classification": "categorical",
                    "missing_count": 0,
                    "missing_percentage": 0,
                    "unique_count": 2,
                    "statistics": None,
                    "histogram": None,
                    "top_values": [{"value": "North", "count": 2}],
                },
                {
                    "name": "Revenue",
                    "inferred_type": "numeric",
                    "classification": "numeric",
                    "missing_count": 1,
                    "missing_percentage": 25,
                    "unique_count": 3,
                    "statistics": {
                        "mean": 30,
                        "median": 25,
                        "minimum": 10,
                        "maximum": 50,
                    },
                    "histogram": [
                        {"start": 10, "end": 30, "count": 2},
                        {"start": 30, "end": 50, "count": 1},
                    ],
                    "top_values": [],
                },
            ],
        }
        self.issues = [{
            "issue_type": "missing_values",
            "column_name": "Revenue",
            "severity": "medium",
            "affected_rows": 1,
            "description": "1 of 4 rows have a missing value.",
            "details": {"missing_count": 1, "percentage": 25},
        }]

    def test_pdf_report_contains_dashboard_summary_and_chart_visuals(self):
        report = generate_report("pdf", "Sales overview", self.analysis, self.issues)

        self.assertTrue(report.startswith(b"%PDF"))
        self.assertGreater(len(report), 2000)

    def test_excel_report_includes_dashboard_aligned_worksheets(self):
        report = generate_report("xlsx", "Sales overview", self.analysis, self.issues)
        workbook = load_workbook(BytesIO(report), data_only=True)

        self.assertEqual(
            workbook.sheetnames,
            [
                "Dashboard overview",
                "Dashboard chart data",
                "Dashboard findings",
                "Field profiles",
                "Quality findings",
            ],
        )
        overview = workbook["Dashboard overview"]
        overview_rows = list(overview.iter_rows(values_only=True))
        self.assertIn(("Outcome", "Positive rate", 50.0, "%"), overview_rows)
        chart_rows = list(workbook["Dashboard chart data"].iter_rows(values_only=True))
        self.assertTrue(any(
            row[0] == "Region · outcome rate"
            and row[2] == "North"
            and row[3] == "2"
            and row[5] == "50%"
            for row in chart_rows
        ))
        dashboard_findings = list(workbook["Dashboard findings"].iter_rows(values_only=True))
        self.assertTrue(any(
            row[0] == "No segment comparison has at least 30 records to support a stable rate comparison."
            for row in dashboard_findings
        ))
        quality_rows = list(workbook["Quality findings"].iter_rows(values_only=True))
        self.assertTrue(any(row[0] == "MEDIUM" and row[2] == "Revenue" for row in quality_rows))
        self.assertEqual(workbook["Dashboard overview"].freeze_panes, "A2")

    def test_excel_report_includes_generic_feature_distributions(self):
        analysis = {
            **self.analysis,
            "target": None,
            "measure_summary": None,
            "segment_charts": [],
            "class_feature_charts": [],
            "measure_segment_charts": [],
            "feature_distribution_charts": [{
                "dimension": "Region",
                "title": "Region",
                "subtitle": "Record counts by Region",
                "points": [{"label": "North", "count": 2}],
            }],
        }
        workbook = load_workbook(
            BytesIO(generate_report("xlsx", "Sales overview", analysis, [])),
            data_only=True,
        )

        chart_rows = list(workbook["Dashboard chart data"].iter_rows(values_only=True))
        self.assertTrue(any(row[0] == "Region · value distribution" and row[2] == "North" for row in chart_rows))
        self.assertTrue(any(
            row[0].startswith("Revenue")
            and "numeric distribution" in row[0]
            and row[2] == f"10 {chr(0x2013)} 30"
            for row in chart_rows
        ))

    def test_excel_report_includes_multiclass_feature_mix(self):
        analysis = {
            **self.analysis,
            "target": {
                "column": "Attack",
                "class_counts": {"Benign": 3, "DDoS": 1},
                "class_count": 2,
                "labeled_count": 4,
            },
            "measure_summary": None,
            "segment_charts": [],
            "measure_segment_charts": [],
            "class_feature_charts": [{
                "dimension": "Protocol",
                "title": "Protocol",
                "subtitle": "Attack class mix by Protocol",
                "points": [{
                    "label": "6",
                    "count": 3,
                    "class_counts": {"Benign": 2, "DDoS": 1},
                }],
            }],
        }
        workbook = load_workbook(
            BytesIO(generate_report("xlsx", "Network traffic", analysis, [])),
            data_only=True,
        )

        chart_rows = list(workbook["Dashboard chart data"].iter_rows(values_only=True))
        self.assertTrue(any(
            row[0] == "Protocol · class mix"
            and row[2] == "6"
            and "Benign: 2" in row[5]
            and "DDoS: 1" in row[5]
            for row in chart_rows
        ))

    def test_empty_analysis_still_generates_both_supported_formats(self):
        analysis = {
            "row_count": 0,
            "column_count": 0,
            "missing_cells": 0,
            "duplicate_rows": 0,
            "columns": [],
        }

        self.assertTrue(generate_report("pdf", "Empty dataset", analysis, []).startswith(b"%PDF"))
        workbook = load_workbook(
            BytesIO(generate_report("xlsx", "Empty dataset", analysis, [])),
            data_only=True,
        )
        self.assertEqual(workbook.sheetnames[0], "Dashboard overview")


if __name__ == "__main__":
    unittest.main()

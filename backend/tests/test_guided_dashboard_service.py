import unittest

import pandas as pd
from pydantic import ValidationError

from app.schemas.analysis import (
    GuidedDashboardOptionsResponse,
    GuidedDashboardRequest,
    GuidedDashboardResponse,
)
from app.services.guided_dashboard_service import (
    build_guided_dashboard,
    build_guided_dashboard_options,
)


class GuidedDashboardServiceTests(unittest.TestCase):
    def setUp(self):
        self.columns = [
            {"name": "Depression", "inferred_type": "boolean", "classification": "boolean"},
            {"name": "Relationship_status", "inferred_type": "categorical", "classification": "categorical"},
            {"name": "friend_circle", "inferred_type": "boolean", "classification": "boolean"},
        ]
        self.analysis_scope = {
            "method": "full",
            "total_rows": 120,
            "rows_analyzed": 120,
            "sampled": False,
        }

    def _comparison_data(self):
        rows = []
        groups = [
            ("Single", "No", 20, 8),
            ("Single", "Yes", 20, 6),
            ("Complicated", "No", 30, 10),
            ("Complicated", "Yes", 10, 2),
            ("In a Relationship", "No", 10, 1),
            ("In a Relationship", "Yes", 30, 3),
        ]
        for relationship, friends, count, yes_count in groups:
            for index in range(count):
                rows.append({
                    "Depression": "Yes" if index < yes_count else "No",
                    "Relationship_status": relationship,
                    "friend_circle": friends,
                })
        return pd.DataFrame(rows)

    def test_options_default_to_an_affirmative_binary_outcome(self):
        options = build_guided_dashboard_options(
            self._comparison_data(),
            self.columns,
            self.analysis_scope,
        )
        GuidedDashboardOptionsResponse.model_validate(options)
        by_name = {column["name"]: column for column in options["columns"]}

        self.assertEqual(options["default_outcome_column"], "Depression")
        self.assertEqual(by_name["Depression"]["default_value"], "Yes")
        self.assertTrue(by_name["Relationship_status"]["can_be_topic"])
        self.assertTrue(by_name["friend_circle"]["can_be_topic"])

    def test_guided_request_accepts_all_chart_styles_and_rejects_unknown_styles(self):
        chart_types = (
            "bar", "column", "line", "area", "pie", "donut", "circle",
            "table", "lollipop", "dot", "radar", "waffle", "bubble",
        )
        for chart_type in chart_types:
            with self.subTest(chart_type=chart_type):
                request = GuidedDashboardRequest.model_validate({
                    "outcome_column": "Depression",
                    "outcome_value": "Yes",
                    "topic_columns": ["Relationship_status", "friend_circle"],
                    "chart_type": chart_type,
                })
                self.assertEqual(request.chart_type, chart_type)

        one_topic_request = GuidedDashboardRequest.model_validate({
            "outcome_column": "Depression",
            "outcome_value": "Yes",
            "topic_columns": ["Relationship_status"],
            "chart_type": "bar",
        })
        self.assertEqual(one_topic_request.topic_columns, ["Relationship_status"])

        with self.assertRaises(ValidationError):
            GuidedDashboardRequest.model_validate({
                "outcome_column": "Depression",
                "outcome_value": "Yes",
                "topic_columns": ["Relationship_status", "friend_circle"],
                "chart_type": "unknown",
            })

    def test_builds_a_dashboard_for_one_comparison_topic(self):
        result = build_guided_dashboard(
            self._comparison_data(),
            self.columns,
            outcome_column="Depression",
            outcome_value="Yes",
            topic_columns=["friend_circle"],
            chart_type="bar",
            analysis_scope=self.analysis_scope,
        )

        GuidedDashboardResponse.model_validate(result)
        self.assertEqual(result["topic_columns"], ["friend_circle"])
        self.assertEqual(len(result["comparisons"]), 1)
        self.assertEqual(
            {point["label"] for point in result["comparisons"][0]["points"]},
            {"No", "Yes"},
        )
        no_friend_circle = next(
            point for point in result["comparisons"][0]["points"]
            if point["label"] == "No"
        )
        self.assertEqual(no_friend_circle["outcome_count"], 19)
        self.assertEqual(no_friend_circle["records"], 60)
        self.assertEqual(no_friend_circle["value"], 31.7)
        reverse = result["reverse_comparisons"][0]
        self.assertEqual(reverse["topic_columns"], ["friend_circle"])
        no_depression = next(
            group for group in reverse["outcome_groups"]
            if group["outcome_value"] == "No"
        )
        self.assertEqual(no_depression["records"], 90)
        has_friend_circle = next(
            point for point in no_depression["points"] if point["label"] == "Yes"
        )
        self.assertEqual(has_friend_circle["records"], 49)
        self.assertEqual(has_friend_circle["value"], 54.4)
        self.assertTrue(result["classification_model"]["available"])
        self.assertEqual(result["classification_model"]["target_column"], "Depression")
        self.assertEqual(
            set(result["classification_model"]["feature_columns"]),
            {"Relationship_status", "friend_circle"},
        )

    def test_classifier_uses_all_eligible_predictors_except_target_and_identifiers(self):
        data = self._comparison_data()
        data["Age"] = [index % 60 for index in range(len(data))]
        data["record_id"] = range(len(data))
        columns = self.columns + [
            {"name": "Age", "inferred_type": "numeric", "classification": "numeric"},
            {"name": "record_id", "inferred_type": "numeric", "classification": "identifier"},
        ]

        result = build_guided_dashboard(
            data,
            columns,
            outcome_column="Depression",
            outcome_value="Yes",
            topic_columns=["friend_circle"],
            chart_type="bar",
            analysis_scope=self.analysis_scope,
        )

        self.assertEqual(
            set(result["classification_model"]["feature_columns"]),
            {"Relationship_status", "friend_circle", "Age"},
        )

    def test_builds_two_individual_comparisons_and_omits_small_combined_groups(self):
        result = build_guided_dashboard(
            self._comparison_data(),
            self.columns,
            outcome_column="Depression",
            outcome_value="Yes",
            topic_columns=["Relationship_status", "friend_circle"],
            chart_type="circle",
            analysis_scope=self.analysis_scope,
        )

        GuidedDashboardResponse.model_validate(result)
        self.assertEqual(result["metric"], "percentage")
        self.assertEqual(result["chart_type"], "circle")
        self.assertEqual(len(result["comparisons"]), 3)
        combined = result["comparisons"][2]
        self.assertEqual(combined["omitted_small_groups"], 4)
        self.assertEqual(
            {point["label"] for point in combined["points"]},
            {"Complicated + No", "In a Relationship + Yes"},
        )
        self.assertTrue(all(point["records"] >= 30 for point in combined["points"]))
        self.assertEqual(len(result["reverse_comparisons"]), 3)
        self.assertEqual(result["reverse_comparisons"][2]["topic_columns"], [
            "Relationship_status",
            "friend_circle",
        ])

    def test_numeric_outcome_uses_group_averages(self):
        data = pd.DataFrame({
            "Score": range(60),
            "Region": ["North"] * 30 + ["South"] * 30,
            "friend_circle": ["Yes", "No"] * 30,
        })
        columns = [
            {"name": "Score", "inferred_type": "numeric", "classification": "numeric"},
            {"name": "Region", "inferred_type": "categorical", "classification": "categorical"},
            {"name": "friend_circle", "inferred_type": "boolean", "classification": "boolean"},
        ]

        result = build_guided_dashboard(
            data,
            columns,
            outcome_column="Score",
            outcome_value=None,
            topic_columns=["Region", "friend_circle"],
            chart_type="table",
            analysis_scope={**self.analysis_scope, "total_rows": 60, "rows_analyzed": 60},
        )

        GuidedDashboardResponse.model_validate(result)
        self.assertEqual(result["metric"], "average")
        self.assertFalse(result["classification_model"]["available"])
        self.assertIn("needs a categorical result", result["classification_model"]["reason"])
        self.assertEqual(result["reverse_comparisons"], [])
        north = result["comparisons"][0]["points"][0]
        self.assertEqual(north["label"], "North")
        self.assertEqual(north["value"], 14.5)

    def test_reverse_comparison_covers_every_outcome_class_and_topic_group(self):
        data = pd.DataFrame({
            "Plan": ["Basic"] * 20 + ["Plus"] * 20 + ["Premium"] * 20,
            "Segment": ["A", "B"] * 30,
        })
        columns = [
            {"name": "Plan", "inferred_type": "categorical", "classification": "categorical"},
            {"name": "Segment", "inferred_type": "categorical", "classification": "categorical"},
        ]
        result = build_guided_dashboard(
            data,
            columns,
            outcome_column="Plan",
            outcome_value="Plus",
            topic_columns=["Segment"],
            chart_type="bar",
            analysis_scope={**self.analysis_scope, "total_rows": 60, "rows_analyzed": 60},
        )

        reverse_groups = result["reverse_comparisons"][0]["outcome_groups"]
        self.assertEqual(
            {group["outcome_value"] for group in reverse_groups},
            {"Basic", "Plus", "Premium"},
        )
        self.assertTrue(all(len(group["points"]) == 2 for group in reverse_groups))

    def test_binary_numeric_outcome_can_be_counted_as_an_answer(self):
        data = pd.DataFrame({
            "Outcome": [0, 1] * 30,
            "Region": ["North"] * 30 + ["South"] * 30,
            "friend_circle": ["Yes", "No"] * 30,
        })
        columns = [
            {"name": "Outcome", "inferred_type": "numeric", "classification": "numeric"},
            {"name": "Region", "inferred_type": "categorical", "classification": "categorical"},
            {"name": "friend_circle", "inferred_type": "boolean", "classification": "boolean"},
        ]
        options = build_guided_dashboard_options(data, columns, self.analysis_scope)
        outcome_option = next(
            column for column in options["columns"] if column["name"] == "Outcome"
        )

        result = build_guided_dashboard(
            data,
            columns,
            outcome_column="Outcome",
            outcome_value=outcome_option["default_value"],
            topic_columns=["Region", "friend_circle"],
            chart_type="bar",
            analysis_scope=self.analysis_scope,
        )

        GuidedDashboardResponse.model_validate(result)
        self.assertEqual(result["metric"], "percentage")
        self.assertEqual(result["outcome_kind"], "numeric")


if __name__ == "__main__":
    unittest.main()

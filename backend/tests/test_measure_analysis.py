import unittest
from unittest.mock import patch

import pandas as pd
from scipy import sparse
from sklearn import ensemble

from app.services.analysis_service import analyze_dataframe


class MeasureAnalysisTests(unittest.TestCase):
    def test_classification_keeps_high_cardinality_date_features_sparse(self):
        class SparseInputClassifier(ensemble.RandomForestClassifier):
            def fit(self, features, target):
                assert sparse.issparse(features)
                self.classes_ = list(dict.fromkeys(target.tolist()))
                self._feature_importances = [1.0] * features.shape[1]
                return self

            def predict(self, features):
                return [self.classes_[0]] * features.shape[0]

            @property
            def feature_importances_(self):
                return self._feature_importances

        with patch("sklearn.ensemble.RandomForestClassifier", SparseInputClassifier):
            data = pd.DataFrame(
                {
                    "PaidAt": pd.date_range("2025-01-01", periods=90, freq="h").astype(str),
                    "Status": ["paid", "pending"] * 45,
                    "Amount": range(90),
                    "Method": ["card", "cash", "bank"] * 30,
                }
            )
            results = analyze_dataframe(data, target_column="Method")

        self.assertTrue(results["classification_model"]["available"])

    def test_builds_measure_segments_without_using_identifiers_as_groups(self):
        data = pd.DataFrame(
            {
                "KaggleTeamId": range(40),
                "TeamName": [f"Team{index}" for index in range(40)],
                "Score": range(40),
                "NormalizedScore": range(40),
                "Division": ["East", "West"] * 20,
            }
        )

        results = analyze_dataframe(data)

        self.assertIsNone(results["target"])
        self.assertEqual(
            results["measure_summary"],
            {
                "column": "Score",
                "count": 40,
                "mean": 19.5,
                "median": 19.5,
                "minimum": 0.0,
                "maximum": 39.0,
                "sum": 780.0,
            },
        )
        charts_by_dimension = {
            chart["dimension"]: chart
            for chart in results["measure_segment_charts"]
        }
        feature_charts_by_dimension = {
            chart["dimension"]: chart
            for chart in results["feature_distribution_charts"]
        }
        self.assertIn("Division", charts_by_dimension)
        self.assertIn("Division", feature_charts_by_dimension)
        self.assertIn("NormalizedScore", charts_by_dimension)
        self.assertNotIn("KaggleTeamId", charts_by_dimension)
        self.assertNotIn("TeamName", charts_by_dimension)
        self.assertEqual(charts_by_dimension["Division"]["dimension_type"], "categorical")
        self.assertEqual(charts_by_dimension["NormalizedScore"]["dimension_type"], "numeric_range")
        division_values = {
            point["label"]: point["value"]
            for point in charts_by_dimension["Division"]["points"]
        }
        self.assertEqual(division_values, {"East": 19.0, "West": 20.0})

    def test_builds_feature_distributions_for_categorical_only_datasets(self):
        data = pd.DataFrame(
            {
                "CustomerID": range(40),
                "Region": ["North", "South"] * 20,
                "Plan": ["Basic", "Premium", "Premium", "Basic"] * 10,
            }
        )

        results = analyze_dataframe(data)

        self.assertIsNone(results["measure_summary"])
        charts_by_dimension = {
            chart["dimension"]: chart
            for chart in results["feature_distribution_charts"]
        }
        self.assertEqual(set(charts_by_dimension), {"Region", "Plan"})
        self.assertNotIn("CustomerID", charts_by_dimension)


    def test_numeric_features_without_a_named_measure_still_get_feature_profiles(self):
        data = pd.DataFrame(
            {
                "FeatureA": range(40),
                "FeatureB": [value * 3 for value in range(40)],
                "Protocol": [6, 17] * 20,
                "Group": ["A", "B"] * 20,
            }
        )

        results = analyze_dataframe(data)

        self.assertIsNone(results["target"])
        self.assertIsNone(results["measure_column"])
        self.assertIsNone(results["measure_summary"])
        feature_charts = {chart["dimension"]: chart for chart in results["feature_distribution_charts"]}
        self.assertIn("Protocol", feature_charts)
        self.assertIn("Group", feature_charts)
        self.assertEqual(feature_charts["Protocol"]["dimension_type"], "discrete_numeric")
        for column_name in ("FeatureA", "FeatureB"):
            column = next(column for column in results["columns"] if column["name"] == column_name)
            self.assertTrue(column["histogram"])

    def test_builds_feature_profiles_for_multiclass_attack_labels(self):
        labels = ["BENIGN", "DDoS", "PortScan"] * 20
        data = pd.DataFrame(
            {
                "Source IP": [f"192.0.2.{index}" for index in range(60)],
                "Destination Port": range(60),
                "Protocol": [6, 17, 6] * 20,
                "Flow Duration": range(60),
                "Label": labels,
            }
        )

        results = analyze_dataframe(data)

        self.assertEqual(results["target"]["column"], "Label")
        self.assertEqual(results["target"]["class_count"], 3)
        self.assertEqual(results["target"]["class_counts"], {"BENIGN": 20, "DDoS": 20, "PortScan": 20})
        self.assertNotIn("positive_rate", results["target"])
        self.assertIsNone(results["measure_summary"])
        charts_by_dimension = {
            chart["dimension"]: chart
            for chart in results["class_feature_charts"]
        }
        self.assertIn("Destination Port", charts_by_dimension)
        self.assertIn("Protocol", charts_by_dimension)
        self.assertIn("Flow Duration", charts_by_dimension)
        self.assertNotIn("Source IP", charts_by_dimension)
        self.assertEqual(charts_by_dimension["Destination Port"]["dimension_type"], "category")
        self.assertLessEqual(len(charts_by_dimension["Destination Port"]["points"]), 9)
        self.assertEqual(charts_by_dimension["Protocol"]["dimension_type"], "category")
        self.assertEqual(charts_by_dimension["Flow Duration"]["dimension_type"], "numeric_range")
        protocol_point = next(
            point for point in charts_by_dimension["Protocol"]["points"]
            if point["label"] == "6"
        )
        self.assertEqual(protocol_point["class_counts"], {"BENIGN": 20, "DDoS": 0, "PortScan": 20})

    def test_keeps_binary_depression_outcome_and_groups_numeric_codes(self):
        data = pd.DataFrame(
            {
                "Depression": ["Yes", "No"] * 20,
                "Gender": ["Woman", "Man"] * 20,
                "Protocol": [6, 17] * 20,
                "CGPA": [2.4, 3.8, 2.7, 3.6] * 10,
            }
        )

        results = analyze_dataframe(data)

        self.assertEqual(results["target"]["column"], "Depression")
        self.assertEqual(results["target"]["positive_label"], "Yes")
        chart_dimensions = {chart["dimension"] for chart in results["segment_charts"]}
        self.assertIn("Gender", chart_dimensions)
        self.assertIn("Protocol", chart_dimensions)
        self.assertIn("CGPA", chart_dimensions)
        protocol_chart = next(
            chart for chart in results["segment_charts"]
            if chart["dimension"] == "Protocol"
        )
        self.assertEqual({point["label"] for point in protocol_chart["points"]}, {"6", "17"})

        attack_results = analyze_dataframe(
            pd.DataFrame({
                "Label": ["BENIGN", "DDoS"] * 20,
                "Protocol": [6, 17] * 20,
            })
        )
        self.assertEqual(attack_results["target"]["positive_label"], "DDoS")
        self.assertIn("Protocol", {chart["dimension"] for chart in attack_results["segment_charts"]})

    def test_positive_label_matches_whole_values_and_target_name_words(self):
        results = analyze_dataframe(
            pd.DataFrame(
                {
                    "Attack Type": ["Non-Attack", "Attack"] * 20,
                    "Protocol": [6, 17] * 20,
                }
            )
        )

        self.assertEqual(results["target"]["column"], "Attack Type")
        self.assertEqual(results["target"]["positive_label"], "Attack")

        non_target = analyze_dataframe(
            pd.DataFrame({"AttackerStatus": ["BENIGN", "DDoS"] * 20})
        )
        self.assertIsNone(non_target["target"])

    def test_semantic_column_names_match_whole_words_only(self):
        results = analyze_dataframe(
            pd.DataFrame(
                {
                    "paid": ["yes", "no"] * 20,
                    "capacity": list(range(40)),
                    "accountId": list(range(40)),
                }
            )
        )
        columns = {column["name"]: column for column in results["columns"]}

        self.assertEqual(columns["paid"]["classification"], "boolean")
        self.assertEqual(columns["capacity"]["classification"], "numeric")
        self.assertEqual(columns["accountId"]["classification"], "identifier")

    def test_uses_explicit_classification_target_when_selected(self):
        data = pd.DataFrame(
            {
                "Region": ["North", "South"] * 20,
                "Plan": ["Basic", "Premium", "Premium", "Basic"] * 10,
                "Score": range(40),
            }
        )

        results = analyze_dataframe(data, target_column="Plan")

        self.assertEqual(results["target"]["column"], "Plan")
        self.assertEqual(results["target"]["class_counts"], {"Basic": 20, "Premium": 20})
        self.assertIsNone(results["target"].get("positive_label"))
        self.assertEqual(results["classification_model"]["target_column"], "Plan")
        self.assertIn(
            "Region",
            {chart["dimension"] for chart in results["class_feature_charts"]},
        )


if __name__ == "__main__":
    unittest.main()

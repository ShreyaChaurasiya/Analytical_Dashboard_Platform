import unittest

import pandas as pd

from app.services.analysis_service import analyze_dataframe


class MeasureAnalysisTests(unittest.TestCase):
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
        self.assertIn("Division", charts_by_dimension)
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


if __name__ == "__main__":
    unittest.main()

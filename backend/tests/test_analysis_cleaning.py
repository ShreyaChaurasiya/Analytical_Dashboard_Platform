import unittest

import pandas as pd

from app.services.analysis_service import clean_dataframe


class AnalysisCleaningTests(unittest.TestCase):
    def test_cleans_text_in_a_copy_without_dropping_source_rows(self):
        source = pd.DataFrame(
            {
                "category": [" Female ", "   ", "Male"],
                "score": [3.2, 4.1, 2.8],
            }
        )

        cleaned = clean_dataframe(source)

        self.assertEqual(cleaned.loc[0, "category"], "Female")
        self.assertTrue(pd.isna(cleaned.loc[1, "category"]))
        self.assertEqual(source.loc[0, "category"], " Female ")
        self.assertEqual(len(cleaned), len(source))

    def test_cleans_categorical_columns(self):
        source = pd.DataFrame(
            {"category": pd.Categorical([" Female ", "   ", "Male"])}
        )

        cleaned = clean_dataframe(source)

        self.assertEqual(cleaned.loc[0, "category"], "Female")
        self.assertTrue(pd.isna(cleaned.loc[1, "category"]))
        self.assertEqual(source.loc[0, "category"], " Female ")

# Backend learning guide

## Repository snapshot

The local branch inspected is `Adp_abhinav` at `e8943e6`. The fetched `main` revision is `4e5742e`. The local branch contains additional analysis and guided dashboard code. Local frontend edits were present during inspection. This guide describes the local code. No backend behavior was changed to write it.

## How a dataset becomes a dashboard

1. FastAPI registers routes in `app/main.py`. The analysis route creates a job for the latest dataset version and queues a Celery task.
2. `app/workers/tasks.py` loads the stored file through `load_analysis_input()`, runs analysis and quality checks, and saves results in the database.
3. `app/services/analysis_input_service.py` reads CSV, TSV, TXT, Parquet and ORC in batches. Other formats have an 8 MiB analysis limit. The overall file limit is 1 GiB, with separate row and column limits.
4. `app/services/processing_service.py` trims text, normalizes known missing markers and parses unambiguous numbers. It preserves likely identifiers and flags partially numeric columns for review. The original file remains unchanged.
5. `app/services/analysis_service.py` infers column types, assigns semantic labels, calculates descriptive statistics and creates chart data. It also contains the Random Forest classifier.
6. `app/services/quality_service.py` identifies missing values, duplicate rows, inconsistent numeric values and possible outliers using the 1.5 × IQR rule.
7. `app/services/guided_dashboard_service.py` builds comparisons from the chosen outcome and one or two topics. For categorical outcomes it can train the classifier using those topics as features.
8. SQLAlchemy stores analysis results as JSON in `analyses.results`, linked to the dataset and its version. Dataset files have paths recorded in `dataset_versions`. Job progress is persisted separately.

## Important functions

| Function | Input and output | Why it matters |
| --- | --- | --- |
| `load_analysis_input()` | File path and type to `AnalysisInput` | Reads batches and retains a bounded sample for heavier calculations. |
| `prepare_dataframe_with_report()` | DataFrame to prepared copy and report | Records transformations for review. |
| `parse_numeric_value()` | Scalar to number or `None` | Handles clear numeric formats. |
| `_column_type()` | Series to inferred type and optional numeric values | Distinguishes numeric, boolean, datetime, categorical and empty fields. |
| `_semantic_classification()` | Name, values and type to label | Uses rules for labels such as currency, duration and identifier. |
| `analyze_dataframe()` | DataFrame and optional target to result dictionary | Builds summaries, correlations, charts and optional model evaluation. |
| `find_quality_issues()` | DataFrame to issue list | Flags potential problems for review. |
| `build_classification_model()` | DataFrame, column metadata, target and optional features to metrics | Trains and evaluates a Random Forest when the target is eligible. |
| `build_guided_dashboard()` | Outcome, topics and data to comparisons and model results | Supports the guided dashboard workflow. |

## Exact counts and samples

The reader retains at most 50,000 rows and 2,000,000 cells for heavier analysis. Row and missing-cell counts are accumulated over the full input. Distributions, correlations, duplicates, outliers and model evaluation may use the retained sample. Sampling can miss rare classes or patterns. Check `analysis_scope` before interpreting a result.

## What the classifier currently does

`build_classification_model()` needs a target with at least two classes and at least four records per class. It excludes the target and columns classified as identifiers. Numeric features use median imputation. Other features use most-frequent imputation and one-hot encoding. A pipeline fits preprocessing on the training data.

The model uses a Random Forest with 160 trees, balanced class weights and random seed 42. It uses a stratified 75% training and 25% test split. The returned report includes accuracy, weighted and macro precision and recall, a confusion matrix and feature importance. The current report does not calculate F1. A selected target is required for training, either through the analysis flow or guided dashboard. General analysis can also infer a target from column names, so confirm that the target is meaningful.

## Understanding F1

For a chosen positive class, precision is TP / (TP + FP) and recall is TP / (TP + FN). F1 is 2 × precision × recall / (precision + recall). TP means correct positive predictions, FP means incorrect positive predictions and FN means missed positives.

For example, TP = 40, FP = 10 and FN = 20 gives precision 0.80, recall 0.67 and F1 about 0.73. F1 is between 0 and 1. For multiple classes, macro F1 gives each class equal weight. Weighted F1 weights each class by its number of examples. Report per-class scores when minority classes matter.

## Plan to improve evaluation and model quality

1. Define the target, positive class and intended use. Check label quality, class counts and whether features would be available at prediction time.
2. Add per-class precision, recall and F1, macro F1, weighted F1 and support to the evaluation report. Compare against a simple baseline that predicts the most frequent class.
3. Keep a final test set untouched. Use a validation split or cross-validation on training data to compare feature choices and model settings. Use group or time splits when records share an entity or have a time ordering.
4. Review missing values, rare categories, class imbalance and possible target leakage. Compare balanced weights with alternatives using validation F1. For binary classification, tune the decision threshold on validation predictions if appropriate.
5. Evaluate the chosen approach once on the held-out test set. Record the data version, split method, seed, feature list, class counts and scores. Repeat on representative datasets.

Higher F1 is not guaranteed. An honest score requires a representative evaluation and a clear definition of the positive class. For the student dataset, a predicted depression label is a dataset label and does not establish a clinical diagnosis.

## Questions to practice

- Which values are counted over the full file, and which can be sampled?
- Why does the preprocessing pipeline fit on training data only?
- Why can accuracy be high while minority-class F1 is low?
- Which features were used in the guided dashboard model?
- What evidence would show that a change improved F1 on unseen data?

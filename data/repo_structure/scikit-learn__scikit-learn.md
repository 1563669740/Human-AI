# Repository structure - scikit-learn/scikit-learn

- snapshot commit: `3d997697fdd166eff428ea9fd35734b6a8ba113e`
- files: 1193 (725 Python, 8.6 MB of Python source)
- test files: 206 under sklearn

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `sklearn` | 610 | 79 |
| `examples` | 270 | 28 |
| `doc` | 227 | 30 |
| `benchmarks` | 34 | 0 |
| `build_tools` | 28 | 4 |
| `.` | 21 | 7 |
| `maint_tools` | 2 | 0 |
| `.circleci` | 1 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `examples/linear_model` | 34 |
| `benchmarks` | 33 |
| `examples/cluster` | 27 |
| `sklearn/utils` | 22 |
| `sklearn/utils/tests` | 22 |
| `examples/ensemble` | 21 |
| `sklearn/tests` | 20 |
| `sklearn` | 17 |
| `examples/model_selection` | 16 |
| `sklearn/linear_model` | 16 |
| `sklearn/linear_model/tests` | 16 |
| `examples/svm` | 14 |
| `sklearn/datasets` | 14 |
| `sklearn/decomposition` | 13 |
| `examples/decomposition` | 12 |
| `sklearn/cluster` | 12 |
| `sklearn/cluster/tests` | 12 |
| `sklearn/datasets/tests` | 12 |
| `examples/applications` | 11 |
| `examples/neighbors` | 11 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `pytest configuration section`
- sample test files: `sklearn/cluster/tests/__init__.py`, `sklearn/cluster/tests/common.py`, `sklearn/cluster/tests/test_affinity_propagation.py`, `sklearn/cluster/tests/test_bicluster.py`, `sklearn/cluster/tests/test_birch.py`, `sklearn/cluster/tests/test_dbscan.py`, `sklearn/cluster/tests/test_feature_agglomeration.py`, `sklearn/cluster/tests/test_hierarchical.py`

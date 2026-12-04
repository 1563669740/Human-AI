# Repository structure - pylint-dev/pylint

- snapshot commit: `cb6db062ffcecc0928358d26c9c094da8aa0efaa`
- files: 3799 (2282 Python, 3.5 MB of Python source)
- test files: 1206 under doc, pylint, tests

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `tests` | 2254 | 255 |
| `doc` | 1304 | 544 |
| `pylint` | 182 | 17 |
| `.` | 24 | 6 |
| `.github` | 21 | 2 |
| `examples` | 7 | 0 |
| `script` | 7 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `tests/functional/r/regression` | 37 |
| `tests/regrtest_data` | 34 |
| `pylint/checkers` | 31 |
| `tests/functional/r/regression_02` | 28 |
| `pylint/extensions` | 27 |
| `tests/input` | 26 |
| `tests/functional/u/unused` | 25 |
| `tests/functional/u/used` | 25 |
| `tests/functional/w` | 25 |
| `tests/functional/c` | 23 |
| `tests/functional/n/no` | 23 |
| `tests/functional/t/too` | 23 |
| `tests/functional/n` | 21 |
| `tests/functional/b` | 20 |
| `tests/functional/c/consider` | 19 |
| `tests/functional/i` | 19 |
| `tests/functional/i/invalid` | 19 |
| `tests/functional/s` | 19 |
| `tests/functional/m` | 18 |
| `tests/functional/u` | 18 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `pytest configuration section`, `.github/workflows/backport.yml`
- sample test files: `doc/test_messages_documentation.py`, `pylint/testutils/configuration_test.py`, `pylint/testutils/functional/test_file.py`, `pylint/testutils/lint_module_test.py`, `tests/benchmark/test_baseline_benchmarks.py`, `tests/checkers/__init__.py`, `tests/checkers/base/unittest_base.py`, `tests/checkers/base/unittest_multi_naming_style.py`

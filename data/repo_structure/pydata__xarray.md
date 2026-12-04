# Repository structure - pydata/xarray

- snapshot commit: `863184dfaa9c89b3f272da3042e5e9beaac200f3`
- files: 368 (207 Python, 6.0 MB of Python source)
- test files: 73 under properties, xarray

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `xarray` | 178 | 13 |
| `doc` | 97 | 11 |
| `asv_bench` | 23 | 1 |
| `.github` | 20 | 2 |
| `.` | 19 | 9 |
| `ci` | 12 | 1 |
| `licenses` | 8 | 0 |
| `properties` | 7 | 0 |
| `design_notes` | 3 | 0 |
| `.binder` | 1 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `xarray/tests` | 66 |
| `xarray/core` | 47 |
| `asv_bench/benchmarks` | 21 |
| `xarray/backends` | 15 |
| `xarray/namedarray` | 10 |
| `xarray/coding` | 8 |
| `properties` | 6 |
| `xarray/plot` | 6 |
| `xarray` | 5 |
| `xarray/util` | 5 |
| `doc/gallery` | 4 |
| `xarray/testing` | 3 |
| `.` | 2 |
| `ci` | 2 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `.github/workflows/benchmarks-last-release.yml`
- sample test files: `properties/test_encode_decode.py`, `properties/test_index_manipulation.py`, `properties/test_pandas_roundtrip.py`, `properties/test_properties.py`, `xarray/testing/__init__.py`, `xarray/testing/assertions.py`, `xarray/testing/strategies.py`, `xarray/tests/__init__.py`

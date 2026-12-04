# Repository structure - pytest-dev/pytest

- snapshot commit: `c98bc4cd3d687fe9b392d8eecd905627191d4f06`
- files: 504 (209 Python, 2.2 MB of Python source)
- test files: 126 under doc, testing

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `doc` | 228 | 13 |
| `testing` | 137 | 39 |
| `src` | 60 | 7 |
| `changelog` | 37 | 0 |
| `.` | 21 | 8 |
| `.github` | 7 | 1 |
| `scripts` | 7 | 0 |
| `bench` | 5 | 0 |
| `extra` | 2 | 1 |

## Largest packages

| package | .py files |
|---|---|
| `testing` | 47 |
| `src/_pytest` | 39 |
| `testing/python` | 7 |
| `testing/example_scripts/fixtures/fill_fixtures` | 6 |
| `testing/example_scripts/unittest` | 6 |
| `bench` | 5 |
| `doc/en/example` | 4 |
| `scripts` | 4 |
| `src/_pytest/assertion` | 4 |
| `src/_pytest/config` | 4 |
| `src/_pytest/mark` | 4 |
| `testing/example_scripts/dataclasses` | 4 |
| `doc/en/example/assertion` | 3 |
| `src/_pytest/_code` | 3 |
| `src/_pytest/_io` | 3 |
| `src/pytest` | 3 |
| `testing/code` | 3 |
| `testing/example_scripts/fixtures/fill_fixtures/test_conftest_funcargs_only_available_in_subdir/sub1` | 3 |
| `testing/example_scripts/fixtures/fill_fixtures/test_conftest_funcargs_only_available_in_subdir/sub2` | 3 |
| `testing/example_scripts/fixtures/fill_fixtures/test_extend_fixture_conftest_conftest/pkg` | 3 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `pytest configuration section`, `.github/workflows/main.yml`
- sample test files: `doc/en/example/assertion/global_testmodule_config/test_hello_world.py`, `doc/en/example/assertion/test_failures.py`, `doc/en/example/assertion/test_setup_flow_example.py`, `doc/en/example/fixtures/test_fixtures_order.py`, `testing/acceptance_test.py`, `testing/code/test_code.py`, `testing/code/test_excinfo.py`, `testing/code/test_source.py`

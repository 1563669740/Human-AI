# Repository structure - conan-io/conan

- snapshot commit: `8ebf1ca548854919398c38d9f15912ad01f3b18a`
- files: 1041 (1004 Python, 6.1 MB of Python source)
- test files: 528 under conan, test

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `test` | 668 | 123 |
| `conan` | 220 | 44 |
| `conans` | 129 | 21 |
| `.` | 12 | 5 |
| `.github` | 9 | 1 |
| `.ci` | 3 | 1 |

## Largest packages

| package | .py files |
|---|---|
| `conan/cli/commands` | 24 |
| `test/integration/conanfile` | 22 |
| `conans/model` | 20 |
| `test/integration/remote` | 19 |
| `test/functional/toolchains/cmake/cmakedeps` | 18 |
| `test/integration/command` | 18 |
| `conan/api/subapi` | 17 |
| `conan/internal/api/new` | 17 |
| `test/integration/command_v2` | 17 |
| `test/integration/package_id` | 17 |
| `test/integration/lockfile` | 16 |
| `test/functional/toolchains/cmake` | 15 |
| `test/unittests/util` | 15 |
| `conans/client/graph` | 14 |
| `test/functional/toolchains/meson` | 14 |
| `test/integration` | 14 |
| `test/integration/graph` | 14 |
| `test/integration/configuration` | 13 |
| `conans/client` | 12 |
| `test/unittests/model` | 12 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `pytest configuration section`
- sample test files: `conan/test/utils/test_files.py`, `test/functional/command/config_install_test.py`, `test/functional/command/devflow_test.py`, `test/functional/command/export_test.py`, `test/functional/command/new_test.py`, `test/functional/command/profile_test.py`, `test/functional/command/runner_test.py`, `test/functional/command/test_build.py`

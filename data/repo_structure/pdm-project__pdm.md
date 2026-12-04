# Repository structure - pdm-project/pdm

- snapshot commit: `3275dfd082df245956f8999caa595999b5beb7f7`
- files: 353 (208 Python, 1.1 MB of Python source)
- test files: 84 under src, tests

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `tests` | 162 | 46 |
| `src` | 130 | 22 |
| `docs` | 27 | 5 |
| `.` | 17 | 8 |
| `.github` | 5 | 2 |
| `chatbot` | 5 | 0 |
| `news` | 3 | 0 |
| `tasks` | 3 | 0 |
| `typings` | 1 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `src/pdm/cli/commands` | 24 |
| `tests/cli` | 24 |
| `src/pdm/models` | 20 |
| `src/pdm` | 10 |
| `tests` | 9 |
| `src/pdm/cli/commands/venv` | 8 |
| `tests/models` | 8 |
| `src/pdm/formats` | 7 |
| `src/pdm/cli` | 6 |
| `src/pdm/installers` | 6 |
| `src/pdm/project` | 6 |
| `src/pdm/resolver` | 6 |
| `src/pdm/builders` | 5 |
| `src/pdm/models/in_process` | 5 |
| `src/pdm/environments` | 4 |
| `src/pdm/cli/commands/publish` | 3 |
| `tasks` | 3 |
| `tests/fixtures/projects/test-removal` | 3 |
| `src/pdm/cli/commands/fix` | 2 |
| `src/pdm/pep582` | 2 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `pytest configuration section`, `.github/workflows/ci.yml`
- sample test files: `src/pdm/cli/templates/default/tests/__init__.py`, `tests/__init__.py`, `tests/cli/__init__.py`, `tests/cli/conftest.py`, `tests/cli/test_add.py`, `tests/cli/test_build.py`, `tests/cli/test_cache.py`, `tests/cli/test_config.py`

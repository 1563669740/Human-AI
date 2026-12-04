# Repository structure - falconry/falcon

- snapshot commit: `11076b8fc78bb61707c271953783198f4b6a04f1`
- files: 411 (257 Python, 2.0 MB of Python source)
- test files: 109 under e2e-tests, examples, falcon, tests, tools

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `falcon` | 113 | 23 |
| `tests` | 86 | 1 |
| `docs` | 84 | 12 |
| `examples` | 59 | 14 |
| `.` | 18 | 11 |
| `.github` | 10 | 1 |
| `e2e-tests` | 10 | 2 |
| `logo` | 10 | 0 |
| `tools` | 9 | 1 |
| `requirements` | 6 | 0 |
| `docker` | 5 | 0 |
| `.devcontainer` | 1 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `tests` | 63 |
| `falcon` | 24 |
| `tests/asgi` | 22 |
| `examples/recipes` | 16 |
| `falcon/asgi` | 11 |
| `falcon/util` | 9 |
| `examples/asgilook/asgilook` | 7 |
| `falcon/media` | 7 |
| `tools` | 7 |
| `docs/ext` | 6 |
| `examples` | 6 |
| `falcon/bench/dj/hello` | 6 |
| `falcon/bench/queues` | 6 |
| `falcon/testing` | 6 |
| `e2e-tests/server` | 5 |
| `falcon/routing` | 5 |
| `examples/asgilook/tests` | 4 |
| `examples/look/tests` | 4 |
| `examples/ws_tutorial/tests` | 4 |
| `examples/ws_tutorial/ws_tutorial` | 4 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `.github/workflows/cibuildwheel.yaml`
- sample test files: `e2e-tests/test_e2e.py`, `examples/asgilook/tests/__init__.py`, `examples/asgilook/tests/conftest.py`, `examples/asgilook/tests/test_images.py`, `examples/asgilook/tests/test_thumbnails.py`, `examples/look/tests/__init__.py`, `examples/look/tests/conftest.py`, `examples/look/tests/test_app.py`

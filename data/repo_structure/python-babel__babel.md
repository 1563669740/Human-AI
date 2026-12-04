# Repository structure - python-babel/babel

- snapshot commit: `f1c8633a7d765f07b94e0a6097b3f0c7912b955f`
- files: 163 (72 Python, 0.8 MB of Python source)
- test files: 37 under tests

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `tests` | 64 | 17 |
| `docs` | 44 | 7 |
| `babel` | 30 | 3 |
| `.` | 16 | 7 |
| `scripts` | 5 | 0 |
| `.github` | 2 | 1 |
| `cldr` | 1 | 0 |
| `contrib` | 1 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `tests` | 15 |
| `tests/messages` | 14 |
| `babel` | 11 |
| `babel/messages` | 11 |
| `babel/localtime` | 5 |
| `scripts` | 5 |
| `tests/messages/data/project` | 3 |
| `.` | 2 |
| `tests/interop` | 2 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `pytest configuration section`, `.github/workflows/ci.yml`
- sample test files: `tests/__init__.py`, `tests/conftest.py`, `tests/interop/__init__.py`, `tests/interop/test_jinja2_interop.py`, `tests/messages/__init__.py`, `tests/messages/consts.py`, `tests/messages/data/project/__init__.py`, `tests/messages/data/project/_hidden_by_default/hidden_file.py`

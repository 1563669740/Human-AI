# Repository structure - sphinx-doc/sphinx

- snapshot commit: `5f3846f8c6c3c40262ca02c733affc9ec8c71c23`
- files: 1878 (690 Python, 4.4 MB of Python source)
- test files: 483 under sphinx, tests

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `tests` | 1046 | 301 |
| `sphinx` | 591 | 208 |
| `doc` | 202 | 26 |
| `.` | 20 | 5 |
| `.github` | 12 | 2 |
| `utils` | 7 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `tests/roots/test-ext-autodoc/target` | 53 |
| `tests/test_extensions` | 38 |
| `sphinx/util` | 36 |
| `tests/test_builders` | 29 |
| `tests/test_util` | 21 |
| `sphinx` | 19 |
| `sphinx/search` | 18 |
| `sphinx/ext` | 17 |
| `tests` | 14 |
| `sphinx/builders` | 13 |
| `tests/test_domains` | 11 |
| `sphinx/domains` | 9 |
| `sphinx/writers` | 8 |
| `tests/test_directives` | 8 |
| `sphinx/ext/autodoc` | 7 |
| `tests/test_transforms` | 7 |
| `sphinx/builders/latex` | 6 |
| `sphinx/environment/collectors` | 6 |
| `sphinx/ext/intersphinx` | 6 |
| `sphinx/domains/c` | 5 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `.github/workflows/builddoc.yml`
- sample test files: `sphinx/testing/__init__.py`, `sphinx/testing/fixtures.py`, `sphinx/testing/path.py`, `sphinx/testing/restructuredtext.py`, `sphinx/testing/util.py`, `tests/__init__.py`, `tests/conftest.py`, `tests/js/roots/cpp/conf.py`

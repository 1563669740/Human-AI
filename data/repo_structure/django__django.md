# Repository structure - django/django

- snapshot commit: `db1fc5cd3c5d36cdb5d0fe4404efd6623dd3e8fb`
- files: 6480 (2698 Python, 14.9 MB of Python source)
- test files: 1836 under tests

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `django` | 3506 | 2362 |
| `tests` | 2353 | 690 |
| `docs` | 579 | 48 |
| `.` | 19 | 8 |
| `js_tests` | 11 | 2 |
| `.github` | 6 | 1 |
| `extras` | 3 | 0 |
| `scripts` | 2 | 0 |
| `.tx` | 1 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `tests/template_tests/filter_tests` | 60 |
| `django/utils` | 43 |
| `tests/utils_tests` | 38 |
| `tests/template_tests/syntax_tests` | 35 |
| `tests/urlpatterns_reverse` | 30 |
| `tests/forms_tests/field_tests` | 29 |
| `tests/auth_tests` | 27 |
| `django/core/management/commands` | 25 |
| `tests/forms_tests/widget_tests` | 25 |
| `tests/db_functions/math` | 24 |
| `tests/model_fields` | 24 |
| `tests/template_tests` | 24 |
| `tests/db_functions/text` | 22 |
| `tests/postgres_tests` | 21 |
| `django/contrib/auth` | 19 |
| `tests/user_commands/management/commands` | 18 |
| `tests/admin_views` | 17 |
| `tests/check_framework/urls` | 17 |
| `tests/migrations` | 17 |
| `django/db/models` | 16 |

## Testing

- inferred style: **django**
- command template: `python tests/runtests.py --settings=test_sqlite --parallel 1 <TEST_ID>`
- evidence: `tests/runtests.py`, `.github/workflows/docs.yml`
- sample test files: `tests/absolute_url_overrides/__init__.py`, `tests/absolute_url_overrides/tests.py`, `tests/admin_autodiscover/__init__.py`, `tests/admin_autodiscover/admin.py`, `tests/admin_autodiscover/models.py`, `tests/admin_autodiscover/tests.py`, `tests/admin_changelist/__init__.py`, `tests/admin_changelist/admin.py`

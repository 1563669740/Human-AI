# Repository structure - sympy/sympy

- snapshot commit: `94fb720696f5f5d12bad8bc813699fd696afd2fb`
- files: 1764 (1398 Python, 28.6 MB of Python source)
- test files: 603 under bin, sympy

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `sympy` | 1364 | 153 |
| `doc` | 284 | 42 |
| `examples` | 55 | 4 |
| `bin` | 24 | 0 |
| `.` | 22 | 7 |
| `release` | 7 | 0 |
| `.ci` | 5 | 0 |
| `data` | 3 | 3 |

## Largest packages

| package | .py files |
|---|---|
| `sympy/polys` | 41 |
| `sympy/core/tests` | 38 |
| `sympy/polys/tests` | 38 |
| `sympy/physics/quantum` | 35 |
| `sympy/physics/quantum/tests` | 35 |
| `sympy/printing` | 32 |
| `sympy/core` | 31 |
| `sympy/printing/tests` | 31 |
| `sympy/polys/domains` | 30 |
| `sympy/matrices/expressions/tests` | 23 |
| `sympy/combinatorics` | 22 |
| `sympy/combinatorics/tests` | 21 |
| `sympy/matrices/expressions` | 21 |
| `sympy/utilities` | 21 |
| `sympy/matrices` | 20 |
| `sympy/integrals/rubi/rules` | 19 |
| `sympy/matrices/tests` | 18 |
| `sympy/integrals/tests` | 17 |
| `sympy/plotting/pygletplot` | 17 |
| `sympy/stats` | 17 |

## Testing

- inferred style: **sympy**
- command template: `bin/test -C --verbose <TEST_ID>`
- evidence: `bin/test`, `pytest configuration section`
- sample test files: `bin/test_executable.py`, `bin/test_external_imports.py`, `bin/test_import.py`, `bin/test_py2_import.py`, `bin/test_setup.py`, `sympy/algebras/tests/__init__.py`, `sympy/algebras/tests/test_quaternion.py`, `sympy/assumptions/tests/__init__.py`

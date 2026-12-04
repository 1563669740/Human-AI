# Repository structure - matplotlib/matplotlib

- snapshot commit: `e8654e11da3634bba866c5ad7781da76f2b77d65`
- files: 4630 (905 Python, 9.2 MB of Python source)
- test files: 130 under galleries, lib

## Top-level layout

| entry | files | dirs |
|---|---|---|
| `lib` | 3112 | 94 |
| `galleries` | 643 | 42 |
| `doc` | 539 | 36 |
| `extern` | 191 | 16 |
| `src` | 31 | 2 |
| `.github` | 28 | 2 |
| `.` | 24 | 13 |
| `tools` | 16 | 0 |
| `ci` | 15 | 1 |
| `LICENSE` | 11 | 0 |
| `requirements` | 8 | 3 |
| `subprojects` | 7 | 8 |
| `.circleci` | 3 | 0 |
| `.devcontainer` | 2 | 0 |

## Largest packages

| package | .py files |
|---|---|
| `lib/matplotlib/tests` | 94 |
| `lib/matplotlib` | 75 |
| `galleries/examples/images_contours_and_fields` | 47 |
| `galleries/examples/lines_bars_and_markers` | 47 |
| `galleries/examples/text_labels_and_annotations` | 47 |
| `galleries/examples/mplot3d` | 46 |
| `lib/matplotlib/backends` | 35 |
| `galleries/examples/subplots_axes_and_figures` | 33 |
| `galleries/examples/misc` | 31 |
| `galleries/examples/user_interfaces` | 25 |
| `galleries/examples/axes_grid1` | 23 |
| `galleries/examples/ticks` | 23 |
| `galleries/examples/event_handling` | 21 |
| `galleries/examples/statistics` | 21 |
| `galleries/examples/axisartist` | 17 |
| `galleries/examples/shapes_and_collections` | 17 |
| `galleries/examples/widgets` | 17 |
| `galleries/examples/animation` | 15 |
| `tools` | 14 |
| `galleries/examples/specialty_plots` | 12 |

## Testing

- inferred style: **pytest**
- command template: `python -m pytest -rA <TEST_ID>`
- evidence: `.github/workflows/cibuildwheel.yml`
- sample test files: `galleries/examples/text_labels_and_annotations/usetex_baseline_test.py`, `galleries/examples/units/evans_test.py`, `lib/matplotlib/testing/__init__.py`, `lib/matplotlib/testing/_markers.py`, `lib/matplotlib/testing/compare.py`, `lib/matplotlib/testing/conftest.py`, `lib/matplotlib/testing/decorators.py`, `lib/matplotlib/testing/exceptions.py`

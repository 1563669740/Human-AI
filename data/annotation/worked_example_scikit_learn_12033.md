# Worked example - scikit-learn PR #12033 (issue #12018)

Public repair case used in Section 2.1 of the paper. Included as a labelling
example, not as a collected task (the Verified evaluation uses separately
allocated tasks).

## Events

1. **2018-09-07 initial patch** - the author added a missing-value check to
   `OneHotEncoder` that raised an error on encountering a NaN in `dtype=object`
   input.
2. **2018-09-08 review** - a reviewer noted that when `assume_finite=True` the
   caller already asserts that all inputs are finite, so the new check must be
   skipped.
3. **2018-09-12 revised patch** - the check runs only when `assume_finite` is
   disabled.
4. **2018-09-13 merged.**

## Evidence records

| record | kind | purpose | conditions | conclusion | applicable after review? |
|---|---|---|---|---|---|
| r1: test that default config raises on NaN | tool_result | targeted_check | code=initial patch, premises=default-config contract | pass | yes, for the default configuration |
| r2: initial approval of the NaN check | human_decision | scope_approval | premises=interpretation that the check always runs | approved | no - the premise changed |
| r3: reviewer statement of the `assume_finite` contract | human_decision | interpretation | premises=interface contract | confirmed | yes |
| r4: tests for both `assume_finite` settings on the revised patch | tool_result | targeted_check | code=revised patch | pass | yes |

## Point of the example

Passing r1 does not support the completion of the repair, because the
requirement set was incomplete: the `assume_finite` branch is a separate
requirement. A handback justified only by r1 is `insufficient` (a necessary
requirement is demonstrably missing), while a deactivated r2 is a
false-retention error if it is still used to justify edits after the
interpretation changed.

Sources: scikit-learn issue #12018 and PR #12033 (paper references
jorisvandenbossche, 2018b; Van den Bossche, 2018b; jnothman, 2018;
Van den Bossche, 2018a).

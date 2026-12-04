# Annotation codebook

Grounded in Section 4.2.5 and Section 4.5 of the paper. Two researchers who did
not take part in the sessions label each control handback independently; a third
researcher adjudicates disagreements. Annotators read only the materials that
were visible at decision time and are blinded to method names, system-flagged
review candidates and thresholds, the system's own applicability judgments, and
final repair outcomes.

## Labels

| label | meaning |
|---|---|
| `sufficient` | every required judgment and verification has current valid evidence in the record |
| `insufficient` | the record establishes that necessary grounds are missing |
| `insufficient_material` | missing records prevent any judgment |

## What must hold for each handback direction

**human-led -> shared** (Section 4.5): the record must document the current
diagnosis, the intended behavior, and the permitted next edits, each with
traceable grounds.

**shared -> AI-led** (Section 4.5): the record must show that the agreed stage
work was completed and that the targeted checks and the prescribed regression
checks passed.

## Rules

1. Judge only against the materials visible at the moment of the handback.
2. A record that is stale (execution dependency changed) or whose judgment
   premise was revised cannot support the handback, even if it was valid earlier.
3. One confirmation may discharge equivalent requirements; use across targets
   needs corresponding approval.
4. An empty slot is not evidence. A gap that the record itself makes visible is
   `insufficient`; a gap caused by missing records is `insufficient_material`.
5. `invalid_record_used_as_valid` is scored separately and does not by itself
   change the sufficiency label, unless the remaining evidence no longer covers
   every requirement.

## Agreement

Report pre-adjudication agreement and unweighted Cohen's kappa over the three
labels:

    p_o = (number of agreeing events) / (number of doubly labelled events)
    p_e = sum over labels k of (n_k1 / n) * (n_k2 / n)
    kappa = (p_o - p_e) / (1 - p_e)

`scripts/compute_kappa.py` computes both from an annotation CSV.

## Expected scale

The paper reports 168 handbacks across 96 of its 120 complete-framework
sessions (84 per direction, 92.9% agreement, kappa 0.738 and 0.720). Scaling to
the 74 internal sessions collected here gives about 104 handbacks
(`sessions/session_plan_summary.json -> planned_handback_annotations`).

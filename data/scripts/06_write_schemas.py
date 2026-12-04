"""Step 6 - JSON Schemas, annotation codebook and collection instruments.

The record structures follow Section 3 (CAR / ESR / RCS) and Section 4.2.5 of
the paper: evidence records carry applicability conditions and support links,
approvals carry the authorized scope, handbacks carry their grounds, and every
handback gets a three-way sufficiency label.
"""
from __future__ import annotations

import json
from pathlib import Path

from common import ROOT, write_json

SCHEMA_DIR = ROOT / "schema"
ANN_DIR = ROOT / "annotation"

DEFS = {
    "$defs": {
        "task_id": {"type": "string", "pattern": "^[A-Za-z0-9_.:-]+$"},
        "commit": {"type": "string", "pattern": "^[0-9a-f]{40}$"},
        "timestamp": {"type": "string", "format": "date-time"},
        "path": {"type": "string", "minLength": 1},
        "control_level": {"type": "integer", "enum": [0, 1, 2],
                          "description": "0 = AI-led, 1 = shared, 2 = human-led"},
        "actor": {"type": "string", "enum": ["developer", "agent", "incoming_developer"]},
    }
}

SCHEMAS = {}

SCHEMAS["task.schema.json"] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "task.schema.json",
    "title": "Repair task record (one line of data/tasks/tasks.jsonl)",
    "type": "object",
    "required": ["task_id", "instance_id", "stage", "dataset", "repo", "base_commit",
                 "condition", "problem_statement", "patch", "test_patch",
                 "FAIL_TO_PASS", "PASS_TO_PASS"],
    "additionalProperties": True,
    "properties": {
        "task_id": {"$ref": "#/$defs/task_id"},
        "instance_id": {"type": "string"},
        "stage": {"type": "string", "enum": ["formative", "tuning", "mechanism",
                                             "heldout_live", "heldout_verified"]},
        "stage_label": {"type": "string"},
        "dataset": {"type": "string", "enum": ["SWE-bench-Live", "SWE-bench Verified"]},
        "repo": {"type": "string", "pattern": "^[^/]+/[^/]+$"},
        "base_commit": {"$ref": "#/$defs/commit"},
        "condition": {"type": "string", "enum": ["low_context", "high_context"]},
        "pair_id": {"type": "string"},
        "pair_distance": {"type": ["number", "null"]},
        "created_at": {"type": ["string", "null"]},
        "issue_chars": {"type": "integer"},
        "issue_words": {"type": "integer"},
        "test_count": {"type": "integer"},
        "f2p_count": {"type": "integer"},
        "p2p_count": {"type": "integer"},
        "patch_files": {"type": "integer"},
        "patch_lines": {"type": "integer"},
        "problem_statement": {"type": "string", "minLength": 100},
        "patch": {"type": "string", "minLength": 1, "description": "reference fix, evaluation only"},
        "test_patch": {"type": "string", "minLength": 1, "description": "benchmark test patch, evaluation only"},
        "FAIL_TO_PASS": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "PASS_TO_PASS": {"type": "array", "items": {"type": "string"}},
        "hints_text": {"type": ["string", "null"]},
        "all_hints_text": {"type": ["string", "null"]},
        "issue_numbers": {"type": "array", "items": {"type": "string"}},
        "pull_number": {"type": ["string", "null"]},
        "commit_url": {"type": ["string", "null"]},
        "test_cmds": {"type": "array", "items": {"type": "string"}},
        "log_parser": {"type": ["string", "null"]},
        "docker_image": {"type": ["string", "null"]},
        "rebuild_cmds": {"type": "array", "items": {"type": "string"}},
        "source_splits": {"type": "string"},
        "requested_count": {"type": "integer"},
    },
}

SCHEMAS["material.schema.json"] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "material.schema.json",
    "title": "Material bundle handed to a participant (low or high context)",
    "type": "object",
    "required": ["task_id", "context_level", "dataset", "repo", "base_commit",
                 "issue_report", "instructions", "materials_inventory"],
    "additionalProperties": True,
    "properties": {
        "task_id": {"$ref": "#/$defs/task_id"},
        "context_level": {"type": "string", "enum": ["low_context", "high_context"]},
        "dataset": {"type": "string"},
        "repo": {"type": "string"},
        "base_commit": {"$ref": "#/$defs/commit"},
        "stage": {"type": "string"},
        "condition": {"type": "string"},
        "issue_report": {"type": "string"},
        "instructions": {"type": "string"},
        "environment": {
            "type": "object",
            "properties": {
                "docker_image": {"type": ["string", "null"]},
                "rebuild_cmds": {"type": "array", "items": {"type": "string"}},
                "test_commands": {"type": "array", "items": {"type": "string"}},
            },
        },
        "materials_inventory": {
            "type": "array", "minItems": 2,
            "items": {
                "type": "object",
                "required": ["item", "type", "source", "version", "recipient"],
                "properties": {
                    "item": {"type": "string"},
                    "type": {"type": "string", "enum": ["text", "code", "container", "instructions"]},
                    "source": {"type": "string"},
                    "version": {"type": "string"},
                    "recipient": {"type": "array", "items": {"$ref": "#/$defs/actor"}},
                },
            },
        },
        "materials_delivered_at": {"type": ["string", "null"]},
        "repository_structure": {
            "type": "object",
            "description": "high context only",
            "properties": {
                "snapshot_commit": {"$ref": "#/$defs/commit"},
                "files_total": {"type": "integer"},
                "top_level": {"type": "array", "items": {"type": "object"}},
                "packages": {"type": "array", "items": {"type": "object"}},
                "test_roots": {"type": "array", "items": {"type": "string"}},
                "full_snapshot": {"type": "string"},
            },
        },
        "testing_instructions": {
            "type": "object",
            "description": "high context only",
            "properties": {
                "suite_command": {"type": "array", "items": {"type": "string"}},
                "single_test_template": {"type": "string"},
                "visible_test_entry_points": {"type": "array", "items": {"type": "string"}},
            },
        },
        "pretest_prompt": {"type": "string"},
    },
}

SCHEMAS["evidence_record.schema.json"] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "evidence_record.schema.json",
    "title": "ESR evidence record with applicability conditions and support links",
    "type": "object",
    "required": ["record_id", "session_id", "kind", "source_event", "purpose",
                 "conditions", "conclusion", "supported", "applicable"],
    "additionalProperties": True,
    "properties": {
        "record_id": {"type": "string"},
        "session_id": {"type": "string"},
        "kind": {"type": "string", "enum": ["tool_result", "human_decision"]},
        "source_event": {
            "type": "object",
            "required": ["action_id", "actor", "started_at"],
            "properties": {
                "action_id": {"type": "string"},
                "actor": {"$ref": "#/$defs/actor"},
                "stage_index": {"type": "integer"},
                "started_at": {"$ref": "#/$defs/timestamp"},
                "completed_at": {"type": ["string", "null"]},
            },
        },
        "purpose": {"type": "string",
                    "enum": ["diagnosis", "implementation", "targeted_check",
                             "regression_check", "scope_approval", "interpretation"]},
        "conditions": {
            "type": "object",
            "properties": {
                "execution": {
                    "type": "object",
                    "properties": {
                        "code_version": {"type": ["string", "null"], "description": "commit / patch hash"},
                        "test_files_digest": {"type": ["string", "null"]},
                        "environment_digest": {"type": ["string", "null"]},
                        "dependencies_digest": {"type": ["string", "null"]},
                    },
                },
                "premises": {
                    "type": "object",
                    "properties": {
                        "task_interpretation": {"type": ["string", "null"]},
                        "interface_contracts": {"type": "array", "items": {"type": "string"}},
                        "approved_scope": {
                            "type": "object",
                            "properties": {
                                "files": {"type": "array", "items": {"$ref": "#/$defs/path"}},
                                "modules": {"type": "array", "items": {"type": "string"}},
                                "behaviors": {"type": "array", "items": {"type": "string"}},
                            },
                        },
                    },
                },
            },
        },
        "conclusion": {"type": "string",
                       "enum": ["pass", "fail", "error", "reproduced", "approved",
                                "rejected", "confirmed", "disputed", "inconclusive"]},
        "supported": {
            "type": "array", "minItems": 1,
            "items": {
                "type": "object",
                "required": ["target_kind", "target_id"],
                "properties": {
                    "target_kind": {"type": "string", "enum": ["obligation", "issue"]},
                    "target_id": {"type": "string"},
                    "issue_revision": {"type": ["integer", "null"]},
                    "source_location": {"type": ["string", "null"]},
                },
            },
        },
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["link_id", "dependency_type"],
                "properties": {
                    "link_id": {"type": "string"},
                    "to_record": {"type": "string"},
                    "dependency_type": {"type": "string", "enum": ["execution", "premise"]},
                    "reverse_index": {"type": "integer"},
                },
            },
        },
        "applicable": {"type": "boolean",
                       "description": "still supports its target under current conditions"},
        "invalidated_by": {"type": "array", "items": {"type": "string"}},
        "developer_checked": {"type": "boolean"},
        "created_at": {"$ref": "#/$defs/timestamp"},
    },
}

SCHEMAS["approval.schema.json"] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "approval.schema.json",
    "title": "Developer approval bound to the authorized scope and issue revision",
    "type": "object",
    "required": ["approval_id", "session_id", "actor", "decision", "authorized_scope",
                 "grounds_evidence_ids", "created_at"],
    "additionalProperties": True,
    "properties": {
        "approval_id": {"type": "string"},
        "session_id": {"type": "string"},
        "actor": {"type": "string", "enum": ["developer"]},
        "decision": {"type": "string",
                     "enum": ["approved", "rejected", "revised_scope", "deferred"]},
        "authorized_scope": {
            "type": "object",
            "properties": {
                "files": {"type": "array", "items": {"$ref": "#/$defs/path"}},
                "modules": {"type": "array", "items": {"type": "string"}},
                "behaviors": {"type": "array", "items": {"type": "string"}},
            },
        },
        "issue_revision": {"type": "integer"},
        "grounds_evidence_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "recheck_of": {"type": ["string", "null"]},
        "created_at": {"$ref": "#/$defs/timestamp"},
    },
}

SCHEMAS["handback_annotation.schema.json"] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "handback_annotation.schema.json",
    "title": "Two-annotator sufficiency label for one control handback (Sec. 4.2.5)",
    "type": "object",
    "required": ["handback_event_id", "session_id", "direction", "annotator_id", "label"],
    "additionalProperties": True,
    "properties": {
        "handback_event_id": {"type": "string"},
        "session_id": {"type": "string"},
        "direction": {"type": "string", "enum": ["human_led_to_shared", "shared_to_ai_led"]},
        "annotator_id": {"type": "string"},
        "label": {"type": "string",
                  "enum": ["sufficient", "insufficient", "insufficient_material"]},
        "grounds_checked": {
            "type": "object",
            "properties": {
                "diagnosis_documented": {"type": ["boolean", "null"]},
                "intended_behavior_documented": {"type": ["boolean", "null"]},
                "permitted_next_edits_documented": {"type": ["boolean", "null"]},
                "traceable_grounds_present": {"type": ["boolean", "null"]},
                "stage_work_complete": {"type": ["boolean", "null"]},
                "targeted_checks_passed": {"type": ["boolean", "null"]},
                "regression_checks_passed": {"type": ["boolean", "null"]},
            },
        },
        "rationale": {"type": "string"},
        "blinded_to": {"type": "array", "items": {"type": "string"}},
        "adjudicated": {"type": "boolean"},
        "adjudicated_label": {"type": ["string", "null"],
                              "enum": ["sufficient", "insufficient", "insufficient_material", None]},
        "adjudicator_id": {"type": ["string", "null"]},
    },
}

SCHEMAS["evidence_link_annotation.schema.json"] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "evidence_link_annotation.schema.json",
    "title": "Annotator listing of the judgments one evidence record can support (RQ2)",
    "type": "object",
    "required": ["annotation_id", "session_id", "record_id", "annotator_id", "supported_judgments"],
    "additionalProperties": True,
    "properties": {
        "annotation_id": {"type": "string"},
        "session_id": {"type": "string"},
        "record_id": {"type": "string"},
        "annotator_id": {"type": "string"},
        "supported_judgments": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["requirement_text", "category"],
                "properties": {
                    "requirement_id": {"type": ["string", "null"]},
                    "requirement_text": {"type": "string"},
                    "category": {"type": "string",
                                 "enum": ["behavioral_requirement", "interface_contract",
                                          "approved_scope", "key_observation", "diagnosis"]},
                },
            },
        },
        "system_missed": {"type": "boolean"},
        "adjudicated": {"type": "boolean"},
        "adjudicated_supported_judgments": {"type": ["array", "null"]},
    },
}

SCHEMAS["session.schema.json"] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "session.schema.json",
    "title": "One complete repair attempt (one row of the session log)",
    "type": "object",
    "required": ["session_id", "task_id", "stage", "configuration", "method",
                 "condition", "control_level_initial", "started_at", "ended_at",
                 "termination_reason", "outcome", "timing"],
    "additionalProperties": True,
    "properties": {
        "session_id": {"type": "string"},
        "task_id": {"$ref": "#/$defs/task_id"},
        "stage": {"type": "string"},
        "rq": {"type": "string"},
        "configuration": {"type": "string"},
        "method": {"type": "string"},
        "dataset": {"type": "string"},
        "repo": {"type": "string"},
        "condition": {"type": "string", "enum": ["low_context", "high_context"]},
        "participant_id": {"type": "string"},
        "control_level_initial": {"$ref": "#/$defs/control_level"},
        "control_level_changes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["at", "from", "to", "trigger"],
                "properties": {
                    "at": {"$ref": "#/$defs/timestamp"},
                    "from": {"$ref": "#/$defs/control_level"},
                    "to": {"$ref": "#/$defs/control_level"},
                    "trigger": {"type": "string",
                                "enum": ["search_dispersion", "repeated_hypothesis_rejection",
                                         "scope_drift", "behavioral_inconsistency",
                                         "evidence_gap", "stage_complete", "developer_request"]},
                    "reason": {"type": "string"},
                },
            },
        },
        "stage_witnesses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "stage_index": {"type": "integer"},
                    "obligation_id": {"type": "string"},
                    "witness_evidence_ids": {"type": "array", "items": {"type": "string"}},
                    "fresh": {"type": "boolean"},
                },
            },
        },
        "evidence_records": {"type": "array",
                             "items": {"$ref": "evidence_record.schema.json"}},
        "approvals": {"type": "array", "items": {"$ref": "approval.schema.json"}},
        "handbacks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["handback_id", "direction", "at", "grounds"],
                "properties": {
                    "handback_id": {"type": "string"},
                    "direction": {"type": "string",
                                  "enum": ["human_led_to_shared", "shared_to_ai_led"]},
                    "at": {"$ref": "#/$defs/timestamp"},
                    "grounds": {
                        "type": "object",
                        "properties": {
                            "diagnosis": {"type": "string"},
                            "intended_behavior": {"type": "string"},
                            "permitted_next_edits": {"type": "array", "items": {"type": "string"}},
                            "stage_work_complete": {"type": "boolean"},
                            "targeted_checks": {"type": "array", "items": {"type": "string"}},
                            "regression_checks": {"type": "array", "items": {"type": "string"}},
                            "evidence_ids": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                    "annotation": {"$ref": "handback_annotation.schema.json"},
                },
            },
        },
        "started_at": {"$ref": "#/$defs/timestamp"},
        "ended_at": {"$ref": "#/$defs/timestamp"},
        "termination_reason": {"type": "string",
                               "enum": ["patch_submitted", "time_limit", "token_limit",
                                        "cost_limit", "abandoned", "error"]},
        "outcome": {
            "type": "object",
            "required": ["patch_submitted", "repair_success"],
            "properties": {
                "patch_submitted": {"type": "boolean"},
                "passed_benchmark_tests": {"type": ["boolean", "null"]},
                "passed_hidden_tests": {"type": ["boolean", "null"]},
                "repair_success": {"type": "boolean",
                                   "description": "benchmark tests AND independent hidden tests both pass"},
            },
        },
        "timing": {
            "type": "object",
            "required": ["active_developer_minutes"],
            "properties": {
                "active_developer_minutes": {"type": "number", "minimum": 0},
                "machine_runtime_minutes": {"type": ["number", "null"]},
                "end_to_end_minutes": {"type": ["number", "null"]},
                "waiting_minutes_excluded": {"type": ["number", "null"]},
            },
        },
        "budget_use": {
            "type": "object",
            "properties": {
                "minutes_used": {"type": ["number", "null"]},
                "tokens_used": {"type": ["integer", "null"]},
                "cost_usd": {"type": ["number", "null"]},
            },
        },
        "notes": {"type": "string"},
    },
}

CODEBOOK = """# Annotation codebook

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
"""

WORKED_EXAMPLE = """# Worked example - scikit-learn PR #12033 (issue #12018)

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
"""


def main() -> None:
    SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    ANN_DIR.mkdir(parents=True, exist_ok=True)
    for name, schema in SCHEMAS.items():
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema",
                  **{k: v for k, v in schema.items() if k != "$schema"}}
        merged = {**schema, **DEFS}
        write_json(SCHEMA_DIR / name, merged)

    (ANN_DIR / "codebook.md").write_text(CODEBOOK, encoding="utf-8")
    (ANN_DIR / "worked_example_scikit_learn_12033.md").write_text(WORKED_EXAMPLE,
                                                                  encoding="utf-8")

    import pandas as pd
    pd.DataFrame(columns=["handback_event_id", "session_id", "direction", "annotator_id",
                          "label", "diagnosis_documented", "intended_behavior_documented",
                          "permitted_next_edits_documented", "traceable_grounds_present",
                          "stage_work_complete", "targeted_checks_passed",
                          "regression_checks_passed", "rationale", "adjudicated_label",
                          "adjudicator_id"]).to_csv(
        ANN_DIR / "handback_annotations_template.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(columns=["annotation_id", "session_id", "record_id", "annotator_id",
                          "requirement_id", "requirement_text", "category",
                          "system_missed", "adjudicated", "adjudicated_requirement_text"]
                 ).to_csv(ANN_DIR / "evidence_link_annotations_template.csv",
                          index=False, encoding="utf-8-sig")
    print(f"wrote {len(SCHEMAS)} schemas, codebook, worked example, 2 annotation templates")


if __name__ == "__main__":
    main()

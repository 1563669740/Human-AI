# Repair-task dataset collected for *Adaptive Delegation for Repository-Level Bug Repair*

This directory contains the task-level data specified by the paper's design
(Table 2, Section 4.1–4.2): the repair tasks, the low/high-context material
bundles handed to participants, the held-out evaluation records, the pairing
and condition assignment, the session design manifest, the record schemas, and
the annotation instruments.

**What is real here:** every task record, issue text, base commit, reference
patch, benchmark test list and repository snapshot was retrieved from the
public SWE-bench-Live / SWE-bench Verified releases and from GitHub. Nothing in
`tasks/`, `heldout/`, `materials/` or `repo_structure/` is synthesised.

**What is not here:** the paper's human sessions. No repair sessions were run,
so there are no measured success rates, developer times, control-level changes,
or annotator labels in this dataset. Per-session rows in `sessions/` are
*planned* rows (`status = planned`) that fix the design, not observations. The
`annotation/` files are codebook plus empty instruments. Treat any claim that
needs outcomes as future work.

Collected: **359 of the 552 requested tasks (65.0%)** across **12 repositories**,
because five Live repositories no longer contain enough instances in the public
release (see [Coverage](#coverage)).

---

## 1. Layout

```
data/
├── README.md                     this file
├── manifest.json                 counts, sha256 of the key files, provenance
├── _raw/                         immutable downloads (parquet sources, the paper text, logs)
├── pool/
│   ├── task_pool.parquet         every eligible candidate task (817 rows, full text)
│   ├── task_pool_summary.csv     the same without patch / issue text
│   └── pool_report.json          availability per repository + shortfalls
├── tasks/
│   ├── tasks.jsonl               ★ the 359 selected tasks, complete records
│   ├── tasks.csv                 the same without issue / patch text
│   ├── tasks_for_code.jsonl      the same in code/experiments field names
│   └── selection_report.json     pairing, balance (SMD), shortfall, seed
├── splits/pairing.csv            task → condition, pair id, pairing features
├── materials/
│   ├── low_context/<task>.json   issue + pre-repair version + environment
│   ├── high_context/<task>.json  ... plus repository structure and testing instructions
│   └── index.csv                 task → material files
├── heldout/<task>.json           ★ evaluation only: reference patch, test patch,
│                                   FAIL_TO_PASS / PASS_TO_PASS, issue discussion
├── repo_structure/<repo>.json    one repository snapshot per repository (+ .md digest)
├── sessions/
│   ├── session_plan.csv          ★ every planned session (design, not outcomes)
│   ├── session_counts.csv        planned sessions by stage and RQ
│   ├── session_plan_summary.json budgets, pools, scale note
│   ├── record_check_plan.csv     incoming-developer record checks (RQ4)
│   └── session_log_template.csv  empty collection instrument for real runs
├── schema/                       JSON Schemas for task / material / session /
│                                 evidence record / approval / annotations
├── annotation/
│   ├── codebook.md               labelling rules for the three-way judgement
│   ├── handback_annotations_template.csv
│   ├── evidence_link_annotations_template.csv
│   └── worked_example_scikit_learn_12033.md
└── scripts/                      the reproducible pipeline (see §7)
```

★ = the artefacts most analyses need.

## 2. Coverage

Table 2 asks for 552 tasks. The released pools bound what can be collected:

| stage | dataset | repository | requested | available | collected |
|---|---|---|---|---|---|
| Formative study | Live | matplotlib/matplotlib | 60 | 103 | **60** |
| Formative study | Live | pydata/xarray | 60 | 29 | **29** |
| Internal tuning | Live | pylint-dev/pylint | 24 | 62 | **24** |
| Internal mechanism study | Live | sphinx-doc/sphinx | 60 | 39 | **39** |
| Internal mechanism study | Live | pdm-project/pdm | 60 | 35 | **35** |
| Independent evaluation | Live | conan-io/conan | 72 | 164 | **72** |
| Independent evaluation | Live | python-babel/babel | 72 | 12 | **12** |
| Independent evaluation | Live | falconry/falcon | 72 | 16 | **16** |
| Independent evaluation | Verified | django/django | 24 | 231 | **24** |
| Independent evaluation | Verified | scikit-learn/scikit-learn | 24 | 32 | **24** |
| Independent evaluation | Verified | sympy/sympy | 12 | 75 | **12** |
| Independent evaluation | Verified | pytest-dev/pytest | 12 | 19 | **12** |
| **total** | | | **552** | **817** | **359** |

The shortfall is entirely structural: `pydata/xarray` (29), `sphinx-doc/sphinx`
(39), `pdm-project/pdm` (35), `python-babel/babel` (12) and `falconry/falcon`
(16) have no further instances in the current public release, and every instance
of those repositories that satisfies the metadata eligibility rule is already
included. The surplus capacity of the other seven repositories is preserved in
`pool/task_pool.parquet` if someone wants to scale the design up instead of
matching Table 2 exactly.

Tasks per stage and condition:

```text
stage              low_context  high_context  total
formative                   45            44     89
tuning                      12            12     24
mechanism                   38            36     74
heldout_live                50            50    100
heldout_verified            36            36     72
```

## 3. Task records

`tasks/tasks.jsonl` — one JSON object per line, validated against
`schema/task.schema.json`. Key fields:

| field | meaning |
|---|---|
| `task_id` | instance id, e.g. `python-babel__babel-1120`; unique across stages |
| `stage` | `formative` / `tuning` / `mechanism` / `heldout_live` / `heldout_verified` |
| `dataset`, `repo` | source benchmark and repository |
| `base_commit` | pre-repair commit the participant starts from |
| `condition` | `low_context` / `high_context` material group |
| `pair_id`, `pair_distance` | the matching from Section 4.1 and its distance |
| `problem_statement` | the issue report given to participants |
| `patch` | **reference fix — evaluation only** |
| `test_patch` | **benchmark tests — evaluation only** |
| `FAIL_TO_PASS`, `PASS_TO_PASS` | targeted and regression tests — **evaluation only** |
| `test_cmds`, `docker_image`, `rebuild_cmds` | how the task is run (Live only) |
| `hints_text`, `all_hints_text` | issue discussion — held out |

`patch`, `test_patch`, the two test lists and the hint text are duplicated in
`heldout/<task>.json` on purpose: an evaluation run can be granted read access
to `heldout/` alone without exposing the task file to a participant, and
`materials/` deliberately never contains any of them. The
leak check in `scripts/04_build_materials.py` and again in
`scripts/07_validate_and_manifest.py` fails the build if any of those strings
appear in a material bundle.

## 4. Materials

Two bundles per task, identical in everything except context:

* `low_context` — the issue report, the pre-repair commit, the execution
  environment (docker image and rebuild commands), delivery instructions and a
  materials inventory recording type, source, version, delivery time and
  recipient of each item (the CAR provenance record of Section 3.1).
* `high_context` — the same plus `repository_structure` (snapshot commit,
  top-level layout, package sizes, test roots, file counts), `testing_instructions`
  (suite command, single-test template, visible test entry points, evidence for
  the inferred test style) and the pretest prompt used to check whether the
  extra material helped participants locate modules and test entry points.

Structural material comes from one snapshot per repository, taken at the base
commit of the temporally median task of that repository; the exact
`base_commit` of each task is still in the bundle. This is the one substantive
deviation forced by retrieval limits: Live tasks are spread over 277 distinct
base commits (349 across both benchmarks), so a per-task archive download is
not feasible. The approximation is recorded in every high-context bundle as
`repository_structure.snapshot_commit`.

## 5. Session design

`sessions/session_plan.csv` reproduces the paper's design at this task scale.
Multipliers are kept verbatim; the 120 internal tasks become 74, the 216 Live
held-out tasks become 100, Verified stays at 72.

| stage | RQ | rows | meaning |
|---|---|---|---|
| formative | formative | 267 | 89 tasks × 3 fixed modes |
| mechanism | RQ1 | 370 | 74 CAR sessions + 296 fixed-start controls (2 attempts for shared/low, AI-led/high) |
| mechanism | RQ2 | 296 | 74 complete-framework sessions + 3 evidence-update controls × 74 |
| mechanism | RQ3 | 370 | 74 complete-framework sessions + 4 RCS-rule variants × 74 |
| heldout_live | RQ2-heldout | 600 | 2 evidence rules × 100 tasks × 3 attempts |
| heldout_verified | RQ2-heldout | 432 | 2 × 72 × 3 |
| heldout_live | RQ4 | 800 | 8 methods × 100 tasks |
| heldout_verified | RQ4 | 576 | 8 × 72 |

3 711 planned rows, 3 563 unique session ids (the complete-framework sessions
are shared across RQ1/RQ2/RQ3 and marked with `shared_with`), plus 344 planned
incoming-developer record checks and about 104 planned handback annotations.

Each row carries the paper's budget (75 minutes, 120 000 tokens, 5 USD), the
initial control level, the participant pool and a `participant_slot` allocated
so that one participant never attempts the same defect twice and different
configurations of a task go to different participants (Section 4.2.2).
`participant_slot` is a slot label, not a real person.

## 6. Schemas and annotation instruments

`schema/` contains JSON Schema (draft 2020-12) definitions for the task record,
the material bundle, a complete session log, an ESR evidence record, a developer
approval, a handback annotation and an evidence-link annotation. The evidence
record mirrors Section 3.2 literally: source event and actor, purpose, execution
conditions (code version, test digest, environment, dependencies), judgment
premises (interpretation, interface contracts, approved scope), the supported
obligation or issue revision, support links typed as `execution` or `premise`,
and the `applicable` flag that RCS reads.

`annotation/codebook.md` states the three labels (`sufficient`, `insufficient`,
`insufficient_material`), what must hold for `human-led → shared` and
`shared → AI-led` handbacks, the blinding rules and the unweighted Cohen's κ
formula. `scripts/compute_kappa.py` computes agreement and κ from a filled CSV.
The worked example is the scikit-learn PR #12033 case the paper uses in
Section 2.1.

## 7. Reproducing the collection

```bash
cd data/scripts
python 01_build_pool.py            # parquet -> pool/  (needs _raw/*.parquet)
python 02_select_tasks.py          # pool   -> tasks/, splits/
python 03_fetch_repo_structure.py  # GitHub -> repo_structure/
python 04_build_materials.py       # tasks  -> materials/, heldout/
python 05_build_sessions.py        # design -> sessions/
python 06_write_schemas.py         # schema/, annotation/
python 07_validate_and_manifest.py # validation + manifest.json
```

The download step itself (not scripted here) was:

```bash
curl -L -o data/_raw/live_full_0.parquet \
  https://hf-mirror.com/datasets/SWE-bench-Live/SWE-bench-Live/resolve/main/data/full-00000-of-00002.parquet
# ... full-00001, test, lite, verified, 202401..202506, and
#     https://hf-mirror.com/datasets/princeton-nlp/SWE-bench_Verified/resolve/main/data/test-00000-of-00001.parquet
```

`huggingface.co` and `github.com` were unreachable from the collection host;
`hf-mirror.com`, `codeload.github.com` and `api.github.com` were reachable. That
is why the pool comes from the mirror and why the matplotlib snapshot was taken
through the GitHub tree API instead of an archive.

## 8. Deviations from the paper and limitations

1. **Task shortfall.** 359 of 552 tasks; 5 Live repositories are exhausted in
   the public release (§2). Stage and repository membership still follows
   Table 2, so the stage boundaries and the "one repository, one stage" rule
   hold.
2. **Test-runtime proxy.** Live exposes no test-runtime field, so pairing used
   the number of targeted plus regression tests as the runtime proxy, issue
   length from `problem_statement`, and the reference-patch line count as the
   module-size proxy. `tasks/selection_report.json` records this and reports
   standardised mean differences per repository; most pairs are close, and the
   small ones (`pytest-dev/pytest`, `python-babel/babel`) are flagged there.
3. **Per-repository, not per-task, structure snapshot.** See §4.
4. **No execution-based eligibility check.** The paper required a restorable
   environment and a failing targeted test. Docker images were not pulled here,
   so eligibility is checked on metadata only (non-empty issue, patch, test
   patch, targeted tests, 40-hex base commit). Every collected task satisfies
   that rule, but environment restoration and the "fails before, passes after"
   property were not re-verified.
5. **No hidden tests.** The paper's independent hidden tests were written and
   frozen by personnel. Here `heldout/<task>.json` carries the benchmark's own
   targeted and regression tests plus a `hidden_test_plan` describing what an
   independent test author must cover; the tests themselves were not written.
6. **No human data.** No participants, sessions, times, control-level changes or
   annotator labels. `sessions/*` are design manifests and `annotation/*` are
   instruments.
7. **Verified test commands.** The Verified release has no `test_cmds` field.
   The testing instructions for django / scikit-learn / sympy / pytest use a
   per-repository template inferred from the snapshot (`tests/runtests.py`,
   `bin/test`, pytest configuration); the evidence for each inference is stored
   in `repo_structure/*.json -> test_cmd_evidence`. These templates are for the
   participants' testing instructions, not the official evaluation harness.

## 9. Provenance and licensing

* Tasks: `SWE-bench-Live/SWE-bench-Live` (MIT) and
  `princeton-nlp/SWE-bench_Verified`, retrieved through `hf-mirror.com` on
  2026-12-04.
* Repository snapshots: `codeload.github.com` / `api.github.com` at the recorded
  commits. The snapshots are not redistributed here — only derived structure
  facts (paths, counts, config excerpts) are stored.
* Issue text, patches and test names remain under the licence of the upstream
  projects. Use them only for research on these benchmarks; do not publish
  reference patches alongside task prompts where participants could read them.
* No human subjects were involved, so no ethics approval applies to this
  collection. Running the planned sessions would require one.

## 10. Using the selection with `code/`

`code/experiments/tasks.py` selects a stage itself and raises `ValueError` when a
repository has fewer instances than Table 2 asks for, which is exactly what
happens to xarray, sphinx, pdm, babel and falcon with the released data. The two
exports below let the framework run on the collected selection instead:

* `tasks/tasks_for_code.jsonl` - the same 359 tasks using the field names of
  `experiments.tasks.RepairTask` (`instance_id`, `repo`, `dataset`, `problem_statement`,
  `base_commit`, `fail_to_pass`, `pass_to_pass`, `test_cmds`, `docker_image`,
  `difficulty`, `created_at`, `patch`) plus `stage`, `condition` and `pair_id`.
* `repo_structure/repo_trees.json` - per repository
  `{snapshot_commit, tree: {module: [files]}, visible_test_paths, test_cmds}`,
  ready for `experiments.materials.build_materials(repo_tree=..., visible_test_paths=...)`.

```python
import json
from experiments.tasks import RepairTask, AssignedTask, StudyStage
from adf.model import ContextCondition

rows = [json.loads(line) for line in open("data/tasks/tasks_for_code.jsonl")]
assigned = [
    AssignedTask(
        task=RepairTask(**{k: r[k] for k in (
            "instance_id", "repo", "dataset", "problem_statement", "base_commit",
            "fail_to_pass", "pass_to_pass", "test_cmds", "docker_image",
            "difficulty", "created_at", "patch")} | {"stage": StudyStage(r["stage"])}),
        stage=StudyStage(r["stage"]),
        condition=ContextCondition(r["condition"]),
        pair_id=r["pair_id"],
        repo=r["repo"].split("/")[-1].lower(),
    )
    for r in rows
]
```

## 11. Quick start

```python
import json, pandas as pd

tasks = pd.read_json("data/tasks/tasks.jsonl", lines=True)
held  = {t: json.load(open(f"data/heldout/{t}.json")) for t in tasks.task_id}

# what a participant sees
mat = json.load(open("data/materials/high_context/python-babel__babel-1120.json"))
print(mat["context_level"], mat["base_commit"], len(mat["issue_report"]))
print(mat["testing_instructions"]["single_test_template"])

# what the evaluator keeps back
print(list(held["python-babel__babel-1120"]["FAIL_TO_PASS"]))

# the planned design
plan = pd.read_csv("data/sessions/session_plan.csv")
plan.groupby(["stage", "rq"]).size()
```

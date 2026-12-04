# Adaptive Delegation for Repository-Level Bug Repair

Code and data for the paper *Adaptive Delegation for Repository-Level Bug Repair*
(TIFS). The repository contains two self-contained parts:

| Directory | Content |
| --- | --- |
| [`code/`](code/README.md) | The framework (CAR / ESR / RCS, Algorithm 1), the experiment harness and the RQ1–RQ4 analyses. |
| [`data/`](data/README.md) | The collected repair-task dataset: 359 tasks from 12 repositories, low/high-context material bundles, held-out evaluation records, schemas, annotation instruments and the reproducible collection pipeline. |

## Quick start

```bash
cd code
pip install -r requirements.txt

# 1. environment check: no checkout, no model required
python scripts/run_demo.py --out runs/demo
```

To run on the collected tasks instead of the paper's full 552-task design:

```bash
python scripts/run_experiment.py \
    --stage mechanism \
    --methods full_framework,fixed_shared,rq2_module_deactivation \
    --workspace-root /path/to/checkouts \
    --out runs/mechanism

python scripts/run_all_rq.py --sessions runs/mechanism/sessions.jsonl --out results
```

`data/tasks/tasks_for_code.jsonl` and `data/repo_structure/repo_trees.json` are the
two exports that let `code/experiments` run directly on the collected selection
(see [`data/README.md`](data/README.md) §10).

## Dataset at a glance

* **359 of 552 requested tasks (65.0 %)**, 12 repositories, two benchmarks:
  SWE-bench-Live (287) and SWE-bench Verified (72).
* Stage split: formative 89, tuning 24, mechanism 74, heldout_live 100,
  heldout_verified 72; context split: 178 high / 181 low.
* Every task record, issue text, base commit, reference patch, benchmark test list
  and repository snapshot comes from the public releases and GitHub — nothing is
  synthesised.
* What is **not** included: the paper's human sessions. `data/sessions/` holds the
  *planned* design (3 711 planned rows), not observations, and
  `data/annotation/` holds the codebook plus empty instruments. The known
  deviations and limitations are listed in [`data/README.md`](data/README.md) §8.

## Layout

```text
.
├── README.md                this file
├── .gitattributes           Git LFS rules for the two >100 MB JSONL files
├── code/
│   ├── adf/                 framework: CAR, ESR, RCS, host, session, policies, records
│   ├── experiments/         study harness: tasks, materials, methods, runner, scenarios
│   ├── rq/                  RQ1–RQ4 analyses and statistics
│   └── scripts/             command-line entry points
└── data/
    ├── README.md            dataset documentation (coverage, schemas, pipeline, deviations)
    ├── manifest.json        counts and SHA-256 of the key artefacts
    ├── _raw/                immutable downloads (parquet sources, paper text, logs)
    ├── pool/                the 817 eligible candidates + availability report
    ├── tasks/               the 359 selected tasks (complete records)
    ├── splits/              task → condition / pair assignment
    ├── materials/           low_context / high_context bundles handed to participants
    ├── heldout/             evaluation-only records (patches, tests, hints)
    ├── repo_structure/      one repository snapshot per repository
    ├── sessions/            planned session design and collection instruments
    ├── schema/              JSON Schemas (draft 2020-12)
    ├── annotation/          codebook, worked example, empty annotation files
    └── scripts/             reproducible collection pipeline (01–08)
```

## Large files

`data/tasks/tasks.jsonl` (132 MB) and `data/tasks/tasks_for_code.jsonl` (127 MB)
exceed GitHub's 100 MB per-file limit and are stored with **Git LFS**. Install
Git LFS and clone as usual:

```bash
git lfs install
git clone https://github.com/1563669740/Human-AI.git
```

## Reproducing the dataset

```bash
cd data/scripts
python 01_build_pool.py            # parquet -> pool/        (needs _raw/*.parquet)
python 02_select_tasks.py          # pool    -> tasks/, splits/
python 03_fetch_repo_structure.py  # GitHub  -> repo_structure/
python 04_build_materials.py       # tasks   -> materials/, heldout/
python 05_build_sessions.py        # design  -> sessions/
python 06_write_schemas.py         # schema/, annotation/
python 07_validate_and_manifest.py # validation + manifest.json
```

## Provenance and licensing

* Tasks: `SWE-bench-Live/SWE-bench-Live` (MIT) and `princeton-nlp/SWE-bench_Verified`,
  retrieved on 2026-12-04.
* Repository snapshots: GitHub at the recorded commits; only derived structure
  facts are stored, not the snapshots themselves.
* Issue text, patches and test names remain under the licence of the upstream
  projects and are provided for research on these benchmarks only. Reference
  patches are kept in `data/heldout/` and must not be shown to participants.
* No human subjects were involved in the collection.

See [`data/README.md`](data/README.md) §9 for details.

## Security notes

GitHub secret scanning reports five `aws_temporary_access_key_id` alerts on
`data/_raw/live_202505.parquet`, `data/_raw/live_full.parquet` and
`data/_raw/live_full_1.parquet`. They are resolved as **used in tests** and are
not credentials of this repository's authors. The strings are `x-amz-credential`
values of *presigned S3 POST policies* inside the `test_patch` of the public
SWE-bench-Live task `praw-dev__praw-2067`, a mocked image-upload test fixture
signed on 2025-05-07/08 with short-lived temporary credentials that expired long
before this repository was created. They are upstream dataset content kept
verbatim for reproducibility and cannot grant access to any AWS account.

No credential belonging to the authors is present in this repository.

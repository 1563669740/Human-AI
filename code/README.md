# Usage

Code for the paper's framework (CAR / ESR / RCS + Algorithm 1) and the RQ1–RQ4 analyses.

## Install

```bash
cd code
pip install -r requirements.txt
```

Requires Python 3.9+. `pyarrow` is only needed to read `data/_raw/*.parquet`.

## Layout

```
adf/          framework (CAR, ESR, RCS, host, session, policies, records)
experiments/  study harness (task splits, materials, methods, runner, scenarios, record checks)
rq/           RQ1-RQ4 analyses and statistics
scripts/      command-line entry points
```

## 1. Run the demo first

No checkout and no model required; use it to verify the environment:

```bash
python scripts/run_demo.py --out runs/demo
```

Outputs:

| File | Content |
| --- | --- |
| `runs/demo/ledger.jsonl` | full event trace |
| `runs/demo/sessions.jsonl` | one session record |
| `runs/demo/record.md` / `record.json` | handover record |
| `runs/demo/record_check.jsonl` | one timed record check |
| `runs/demo/scenarios.json` | RQ2 event-sequence results |

## 2. Run real tasks

Provide one checkout per repository, laid out as `<root>/<owner>/<name>`:

```bash
python scripts/run_experiment.py \
    --stage mechanism \
    --methods full_framework,fixed_shared,rq2_module_deactivation \
    --workspace-root /path/to/checkouts \
    --attempts 2 \
    --participants 60 \
    --out runs/mechanism
```

Common options:

| Option | Meaning |
| --- | --- |
| `--stage` | `formative` / `tuning` / `mechanism` / `heldout_live` / `heldout_verified` |
| `--methods` | comma-separated names from `METHODS` in `experiments/study.py` |
| `--agent` | `scripted` (default, exercises the framework only) or `llm` |
| `--llm-command` | with `--agent llm`: command that reads a prompt on stdin and writes the answer to stdout |
| `--run-commands` | execute real test commands for checks (default uses the scripted runner) |
| `--preselect` | keyword-search a few visible files for the agent |

Records are appended to `runs/mechanism/sessions.jsonl`, one row per session.

## 3. Run the RQ analyses

```bash
python scripts/run_all_rq.py --sessions runs/mechanism/sessions.jsonl --out results
```

Runs RQ1–RQ4 by default and writes `results/rq1` … `results/rq4`, each with `.csv`, `.json`
and `report.md`. Use `--rq 2,4` for a subset, `--no-scenarios` to skip the scenario enumeration.

For the process analyses, add annotation files (schemas are in the module docstrings):

```bash
python scripts/run_all_rq.py --sessions runs/mechanism/sessions.jsonl \
    --signals runs/annotation/signals.jsonl \
    --links runs/annotation/links.jsonl \
    --records runs/annotation/record_applicability.jsonl \
    --process runs/annotation/process.jsonl \
    --handbacks runs/annotation/handbacks.jsonl \
    --record-checks runs/annotation/record_checks.jsonl \
    --out results
```

A missing annotation file yields `"available": false` for that section instead of an error.

## Use as a library

```python
from adf import AdaptiveDelegationSession, FrameworkConfig, TaskSpec

session = AdaptiveDelegationSession(task, materials, config=FrameworkConfig(),
                                    host=host, agent=agent, developer=developer)
result = session.run()
record = session.final_record()
print(result.status, result.active_dev_min, result.end_to_end_min)
```

For real runs, replace `ScriptedAgent` with `LLMAgentPolicy(chat=...)`, `VirtualRepository`
with `WorkspaceRepository(path)`, and `ScriptedCheckRunner` with `CommandCheckRunner`.

## Run one RQ on its own

```bash
python -m rq.rq1_initial_delegation --sessions runs/mechanism/sessions.jsonl --out results/rq1
python -m rq.rq2_evidence_reuse --sessions runs/mechanism/sessions.jsonl --out results/rq2
python -m rq.rq3_control_adjustment --sessions runs/mechanism/sessions.jsonl --out results/rq3
python -m rq.rq4_overall --sessions runs/mechanism/sessions.jsonl --out results/rq4
```

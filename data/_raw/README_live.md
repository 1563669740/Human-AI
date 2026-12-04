---
license: mit
configs:
- config_name: default
  data_files:
  - split: test
    path: data/test-*
  - split: lite
    path: data/lite-*
  - split: verified
    path: data/verified-*
  - split: full
    path: data/full-*
dataset_info:
  features:
  - name: repo
    dtype: string
  - name: pull_number
    dtype: string
  - name: instance_id
    dtype: string
  - name: issue_numbers
    list: string
  - name: base_commit
    dtype: string
  - name: patch
    dtype: string
  - name: test_patch
    dtype: string
  - name: problem_statement
    dtype: string
  - name: hints_text
    dtype: string
  - name: all_hints_text
    dtype: string
  - name: commit_urls
    list: string
  - name: created_at
    dtype: timestamp[s]
  - name: commit_url
    dtype: string
  - name: test_cmds
    list: string
  - name: log_parser
    dtype: string
  - name: difficulty
    struct:
    - name: files
      dtype: int64
    - name: hunks
      dtype: int64
    - name: lines
      dtype: int64
  - name: FAIL_TO_PASS
    list: string
  - name: PASS_TO_PASS
    list: string
  - name: rebuild_cmds
    list: string
  - name: docker_image
    dtype: string
  splits:
  - name: test
    num_bytes: 294240694
    num_examples: 1000
  - name: lite
    num_bytes: 81054498
    num_examples: 300
  - name: verified
    num_bytes: 141261369
    num_examples: 500
  - name: full
    num_bytes: 539948267
    num_examples: 1888
  download_size: 189503892
  dataset_size: 1056504828
---

<p align="center">
  <a href="http://swe-bench.github.io">
    <img src="assets/banner.png" style="height: 10em" alt="swe-bench-live" />
  </a>
</p>

<p align="center">
  <em>A brand-new, continuously updated SWE-bench-like dataset powered by an automated curation pipeline.</em>
</p>

---

- **Research Paper:** [arxiv:2505.23419](https://arxiv.org/abs/2505.23419)
- **Benchmark Leaderboard:** [SWE-bench-Live Leaderboard](https://swe-bench-live.github.io/)
- **Evaluation Script:** [microsoft/SWE-bench-Live](https://github.com/microsoft/SWE-bench-Live).

## Dataset Summary
SWE-bench-Live is a live benchmark for issue resolving, designed to evaluate an AI system’s ability to complete real-world software engineering tasks. 
Thanks to our automated dataset creation pipeline driven by our [RepoLaunch Agent](https://github.com/microsoft/RepoLaunch), we plan to update SWE-bench-Live on a monthly basis to provide the community with up-to-date task instances and support rigorous and contamination-free evaluation.


### News

- **9/17/2025**: Dataset updated! We’ve finalized the update process for SWE-bench-Live: Each month, we will add 50 newly verified, high-quality issues to the dataset. The `lite` and `verified` splits will remain frozen, ensuring fair leaderboard comparisons and keeping evaluation costs manageable. To access the latest issues, please refer to the `full` split!
- **07/19/2025**: We've employed a LLM filter to automatically filter full dataset to create SWE-bench-Live Verified. The initial Verified subset contains 500 instances from 2024-07 to 2025-04.
- **06/30/2025**: We’ve updated the dataset — it now includes a total of **1,565** task instances across **164** repositories!
- **05/21/2025**: The initial release of SWE-bench-Live includes 1,319 latest (created after 2024) task instances, each paired with an instance-level Docker image for test execution, covering 93 repositories.

<p align="center">
  <img src="assets/overview.png" alt="SWE-bench-Live Curation Pipeline" style="width: 100%; max-width: 800px;" />
  <br>
  <em>SWE-bench-Live Curation Pipeline</em>
</p>

## Dataset Structure

| Field | Type | Description |
|-------|------|-------------|
| `repo` | `str` | Repository full name |
| `pull_number` | `str` | Pull request number |
| `instance_id` | `str` | Unique identifier of the task instance |
| `issue_numbers` | `str` | Issues that are resolved by the pull request |
| `base_commit` | `str` | The commit on which the PR is based |
| `patch` | `str` | Gold patch in `.diff` format |
| `test_patch` | `str` | Test suite modifications |
| `problem_statement` | `str` | Issue description text |
| `FAIL_TO_PASS` | `List[str]` | Tests that should transition from failing to passing |
| `PASS_TO_PASS` | `List[str]` | Tests that should remain passing |
| `docker_image` | `str` | Evaluation image reference; corrected instances use an immutable digest. |
| `rebuild_cmds` | `List[str]` | Setup commands run after applying patches and before tests; an empty list means no extra setup. |
| `test_cmds` | `List[str]` | Commands to run test suite |
| `log_parser` | `str` | Type of log parser, `pytest` by default |

The issue #100 environment corrections apply to 51 existing instances across `full`, `test`, `verified`, and `lite`. Other instances retain their default Linux image references and empty `rebuild_cmds`. The evaluation harness must honor both fields when running these records.

## Evaluation Protocol

> [!NOTE]
> Several users have raised questions about the evaluation protocol, so we would like to clarify that SWE-bench-Live evaluation strictly follows the original [`SWE-bench`](https://github.com/swe-bench/SWE-bench) protocol:
>
> 1. During a rollout, the agent may access only the `problem_statement` field of the Hugging Face dataset and the docker image of the task instance. It must not access any other fields, such as `hint`, `FAIL_TO_PASS`, or `test_patch`. The `test_patch` must not be applied to the repository before or during the rollout. The agent must perform a single rollout based solely on the `problem_statement` on the docker container started from the image of the task instance.
> 2. Prompts, skills, and workflow instructions provided to the agent must not contain solutions specific to any task instance. They may contain only general instructions for the entire benchmark or, at most, for a specific repository. The agent must not use results from the ground-truth evaluation script to refine its solution. The agent must not access future commits and PRs published after the target issue to be resolved for the target repo, and must not access oracle solution & test patches by git operations or searching on the target GitHub repo / Huggingface benchmark dataset on the Internet.
>
> Compliant prompts should follow the [SWE-agent prompt](https://github.com/SWE-agent/SWE-agent/blob/a1193dd8fd84eb3e2cd6b0ecbd0bed1cdbb84993/config/default.yaml) and the [OpenHands prompt](https://github.com/OpenHands/benchmarks/blob/701700e6cad1f6309f456213a974544644bda0f4/benchmarks/swtbench/prompts/default.j2), which contain only the problem statement and general workflow instructions.
>
> When submitting results to our [submissions repository](https://github.com/SWE-bench-Live/submission), you must include your agent's raw rollout trajectories so that the maintainers can verify compliance with the SWE-bench protocol. A trajectory consists of the complete sequence of inputs to and outputs from your agent across all rollout rounds for a given task instance, including the initial prompt provided to the agent. Please follow this [SWE-agent compliant trajectory example](https://github.com/SWE-bench-Live/submission/blob/main/submissions/multilang/all_languages/sweagent/gpt-5.5-medium/oxc-project__oxc-21092/trajectory.txt) when submitting your result. If your organization's policies prohibit sharing the complete set of trajectories, you must provide at least 10 representative samples for verification. There is a checklist when submitting a PR to help you check whether you meet the protocol requirements again.

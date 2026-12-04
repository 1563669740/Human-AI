"""Analyses for the four research questions.

Each module exposes ``analyze(...)`` (pure functions over rows) and a ``main``
CLI so that the analyses can be run on the session records produced by
``experiments.runner``:

    python -m rq.rq1_initial_delegation --sessions runs/sessions.jsonl --out results/rq1
"""

from .report import markdown_table, write_csv, write_json, write_markdown
from .stats import (
    BootstrapResult,
    Estimate,
    GLMMResult,
    cohens_kappa,
    crossed_bootstrap,
    glmm_logit,
    logit_fit,
    rate_difference,
    success_rate,
    wald_test,
)

__all__ = [
    "Estimate",
    "BootstrapResult",
    "GLMMResult",
    "success_rate",
    "rate_difference",
    "logit_fit",
    "glmm_logit",
    "wald_test",
    "crossed_bootstrap",
    "cohens_kappa",
    "markdown_table",
    "write_csv",
    "write_json",
    "write_markdown",
]

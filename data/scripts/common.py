"""Shared helpers for the SWE-bench-Live / Verified collection pipeline.

Everything here is deterministic: all random choices use SEED.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import pandas as pd

SEED = 20260601
ROOT = Path(__file__).resolve().parents[1]          # .../data
RAW = ROOT / "_raw"
OUT = ROOT

# Table 2 of the paper: stage -> dataset -> repo -> requested task count
TABLE2 = [
    # stage_key, stage_label, dataset, repo, requested
    ("formative", "Formative study", "SWE-bench-Live", "matplotlib/matplotlib", 60),
    ("formative", "Formative study", "SWE-bench-Live", "pydata/xarray", 60),
    ("tuning", "Internal tuning", "SWE-bench-Live", "pylint-dev/pylint", 24),
    ("mechanism", "Internal mechanism study", "SWE-bench-Live", "sphinx-doc/sphinx", 60),
    ("mechanism", "Internal mechanism study", "SWE-bench-Live", "pdm-project/pdm", 60),
    ("heldout_live", "Independent evaluation", "SWE-bench-Live", "conan-io/conan", 72),
    ("heldout_live", "Independent evaluation", "SWE-bench-Live", "python-babel/babel", 72),
    ("heldout_live", "Independent evaluation", "SWE-bench-Live", "falconry/falcon", 72),
    ("heldout_verified", "Independent evaluation", "SWE-bench Verified", "django/django", 24),
    ("heldout_verified", "Independent evaluation", "SWE-bench Verified", "scikit-learn/scikit-learn", 24),
    ("heldout_verified", "Independent evaluation", "SWE-bench Verified", "sympy/sympy", 12),
    ("heldout_verified", "Independent evaluation", "SWE-bench Verified", "pytest-dev/pytest", 12),
]

LIVE_REPOS = [r for _, _, d, r, _ in TABLE2 if d == "SWE-bench-Live"]
VERIFIED_REPOS = [r for _, _, d, r, _ in TABLE2 if d == "SWE-bench Verified"]


def sha1(text: str, n: int = 12) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _coerce(v):
    if v is None:
        return []
    if isinstance(v, float) and pd.isna(v):
        return []
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v]
    try:
        import numpy as np
        if isinstance(v, np.ndarray):
            return [str(x) for x in v.tolist()]
    except Exception:
        pass
    return [str(v)]


def as_list(v):
    """Normalise parquet list/ndarray/None into a list of str.

    SWE-bench Verified wraps the real Python list in a JSON string inside a
    1-element array (``['["test_a", "test_b"]']``); unwrap that form too.
    """
    out = _coerce(v)
    if len(out) == 1:
        s = out[0].strip()
        if s.startswith("[") and s.endswith("]"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return [str(x) for x in parsed]
            except Exception:
                pass
    return out


_DIFF_FILE = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)


def patch_stats(patch: str) -> dict:
    """File/hunk/line counts from a unified diff, used as the module-size proxy."""
    if not isinstance(patch, str) or not patch:
        return {"files": 0, "added": 0, "removed": 0, "lines": 0, "paths": []}
    paths = sorted({m.group(2) for m in _DIFF_FILE.finditer(patch)})
    added = removed = 0
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return {
        "files": len(paths) or len(re.findall(r"^--- a/", patch, re.MULTILINE)),
        "added": added,
        "removed": removed,
        "lines": added + removed,
        "paths": paths,
    }


_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")


def to_iso(v):
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        try:
            return pd.Timestamp(v, unit="s").tz_localize("UTC").isoformat()
        except Exception:
            return None
    s = str(v)
    if _ISO.match(s):
        try:
            ts = pd.Timestamp(s)
            return ts.isoformat()
        except Exception:
            return s
    return s


def norm_ws(text: str) -> str:
    if not isinstance(text, str):
        return ""
    return re.sub(r"[ \t]+", " ", text.replace("\r\n", "\n")).strip()


def load_task_records(path=None) -> list[dict]:
    """Read tasks.jsonl losslessly (pd.read_json would retype numeric-looking ids)."""
    path = Path(path) if path else ROOT / "tasks" / "tasks.jsonl"
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_tasks_df(path=None) -> pd.DataFrame:
    df = pd.DataFrame(load_task_records(path))
    if "pull_number" in df.columns:
        df["pull_number"] = df["pull_number"].astype("object").where(df["pull_number"].notna(), None)
    return df

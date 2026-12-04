"""Step 3 - fetch one repository snapshot per Table-2 repository.

High-context materials need repository structure and testing instructions at
the pre-repair version.  Because every Live task has (nearly) its own base
commit, one tarball per task would be prohibitively large; we instead take,
per repository, the base commit of the temporally median task and record that
snapshot commit in every material bundle next to the task's exact base_commit.

Download: https://codeload.github.com/{repo}/tar.gz/{sha} (works where
github.com itself is blocked).

Output: data/repo_structure/<repo-slug>.json and .md
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import sys
import tempfile
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

from common import ROOT, RAW, write_json

CACHE = RAW / "repos"
OUT = ROOT / "repo_structure"
UA = {"User-Agent": "dsh-agent/dataset-collection"}
CONFIG_NAMES = {"pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml", "conftest.py",
                "setup.py", "Makefile", "noxfile.py", "requirements.txt"}
TEST_DIR_NAMES = {"test", "tests", "testing", "test_suite", "spec"}


def median_commit(tasks: pd.DataFrame, repo: str) -> str:
    g = tasks[tasks.repo == repo].copy()
    g["created_at"] = pd.to_datetime(g.created_at, errors="coerce", utc=True)
    g = g.sort_values("created_at")
    return str(g.iloc[len(g) // 2].base_commit)


def _tarball_ok(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 4096:
        return False
    try:
        with tarfile.open(path) as tar:
            for _ in tar:                     # forces a full decompress
                pass
        return True
    except Exception:                         # noqa: BLE001
        return False


def download(repo: str, sha: str) -> Path | None:
    """Return a complete tarball, or None when codeload cannot produce one."""
    CACHE.mkdir(parents=True, exist_ok=True)
    slug = repo.replace("/", "__")
    dst = CACHE / f"{slug}-{sha[:12]}.tar.gz"
    if _tarball_ok(dst):
        return dst
    url = f"https://codeload.github.com/{repo}/tar.gz/{sha}"
    for attempt in range(1, 3):
        if dst.exists():
            dst.unlink()                      # never resume a possibly truncated stream
        subprocess.run(["curl.exe", "-sS", "-L", "--retry", "2", "--retry-delay", "2",
                        "--retry-all-errors", "--connect-timeout", "25", "--max-time", "180",
                        "--http1.1", "-o", str(dst), url], check=False)
        if _tarball_ok(dst):
            return dst
        size = dst.stat().st_size if dst.exists() else 0
        print(f"    codeload retry {attempt} {repo}@{sha[:8]} (size={size})")
        time.sleep(2)
    if dst.exists():
        dst.unlink()
    return None


# ---------------------------------------------------------------------------
# GitHub API fallback (used when the archive endpoint stalls, e.g. matplotlib)
# ---------------------------------------------------------------------------

def api_get(url: str, retries: int = 4) -> dict | list:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:                                  # noqa: BLE001
            print(f"    api retry {attempt} {url.split('/repos/')[-1]}: {exc}")
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"api failed: {url}")


def api_snapshot(repo: str, sha: str) -> dict:
    tree = api_get(f"https://api.github.com/repos/{repo}/git/trees/{sha}?recursive=1")
    entries = tree.get("tree", [])
    files = sorted(e["path"] for e in entries if e.get("type") == "blob")
    sizes = {e["path"]: e.get("size", 0) for e in entries if e.get("type") == "blob"}
    dirs = sorted(e["path"] for e in entries if e.get("type") == "tree")
    py_files = [f for f in files if f.endswith(".py")]
    ext = Counter()
    for f in files:
        ext[Path(f).suffix.lower() or "<none>"] += 1
    top = defaultdict(lambda: {"files": 0, "dirs": 0})
    for f in files:
        top[f.split("/", 1)[0] if "/" in f else "."]["files"] += 1
    for d in dirs:
        top[d.split("/", 1)[0] if "/" in d else "."]["dirs"] += 1
    pkg = defaultdict(lambda: {"py_files": 0, "bytes": 0})
    for f in py_files:
        parts = f.split("/")
        pkgdir = "/".join(parts[:-1]) if len(parts) > 1 else "."
        pkg[pkgdir]["py_files"] += 1
        pkg[pkgdir]["bytes"] += sizes.get(f, 0)
    packages = [{"path": k, "py_files": v["py_files"], "bytes": v["bytes"]}
                for k, v in sorted(pkg.items()) if v["py_files"] >= 2]
    packages.sort(key=lambda x: -x["py_files"])

    test_files = [f for f in files
                  if (Path(f).name.startswith("test_") and f.endswith(".py"))
                  or f.endswith("_test.py")
                  or ("/tests/" in f"/{f}" and f.endswith(".py"))
                  or ("/testing/" in f"/{f}" and f.endswith(".py"))]
    test_roots = sorted({f.split("/", 1)[0] for f in test_files if "/" in f})

    cfg, ci = {}, {}
    candidates = [f for f in files
                  if Path(f).name in CONFIG_NAMES and f.count("/") <= 2][:10]
    candidates += [f for f in files if f.startswith(".github/workflows/")][:2]
    for f in candidates:
        try:
            blob = api_get(f"https://api.github.com/repos/{repo}/contents/{f}?ref={sha}")
            text = __import__("base64").b64decode(blob["content"]).decode("utf-8", "replace")
        except Exception:                                          # noqa: BLE001
            continue
        if f.startswith(".github/workflows/"):
            ci[f] = text[:2500]
        else:
            cfg[f] = text[:3500]

    style, template, evidence = "pytest", "python -m pytest -rA <TEST_ID>", []
    if "tests/runtests.py" in files:
        style, template, evidence = ("django", "python tests/runtests.py --settings=test_sqlite "
                                     "--parallel 1 <TEST_ID>", ["tests/runtests.py"])
    elif "bin/test" in files:
        style, template, evidence = "sympy", "bin/test -C --verbose <TEST_ID>", ["bin/test"]
    joined = "\n".join(cfg.values())
    if re.search(r"\[tool\.pytest|\[pytest\]|\[tool:pytest\]", joined):
        evidence.append("pytest configuration section")
    if ci:
        evidence.append(sorted(ci)[0])

    return {
        "repo": repo,
        "snapshot_commit": sha,
        "snapshot_source": f"https://api.github.com/repos/{repo}/git/trees/{sha}?recursive=1",
        "snapshot_method": "github_api_tree",
        "files_total": len(files),
        "dirs_total": len(dirs),
        "bytes_total": int(sum(sizes.values())),
        "python_files": len(py_files),
        "python_bytes": int(sum(sizes.get(f, 0) for f in py_files)),
        "language_mix": [{"ext": e, "files": n} for e, n in ext.most_common(12)],
        "top_level": [{"name": k, **v} for k, v in
                      sorted(top.items(), key=lambda kv: -kv[1]["files"])][:40],
        "packages": packages[:60],
        "test_roots": test_roots,
        "test_files": len(test_files),
        "test_file_samples": test_files[:40],
        "test_cmd_style": style,
        "test_cmd_template": template,
        "test_cmd_evidence": evidence,
        "config_files": cfg,
        "ci_workflows": ci,
        "file_tree": files,
    }


def safe_extract(tar: tarfile.TarFile, dest: Path) -> None:
    dest = dest.resolve()
    for m in tar.getmembers():
        if not (m.isfile() or m.isdir()):
            continue
        target = (dest / m.name).resolve()
        if not str(target).startswith(str(dest)):
            continue                                             # path traversal
        tar.extract(m, dest)


def analyse(repo: str, sha: str, root: Path) -> dict:
    files, dirs, sizes = [], [], {}
    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            dirs.append(rel)
        elif p.is_file():
            files.append(rel)
            try:
                sizes[rel] = p.stat().st_size
            except OSError:
                sizes[rel] = 0
    files.sort()
    dirs.sort()

    ext = Counter()
    for f in files:
        name = f.rsplit("/", 1)[-1]
        ext[Path(name).suffix.lower() or "<none>"] += 1
    py_files = [f for f in files if f.endswith(".py")]
    py_loc = sum(sizes[f] for f in py_files)

    top = defaultdict(lambda: {"files": 0, "dirs": 0})
    for f in files:
        top[f.split("/", 1)[0] if "/" in f else "."]["files"] += 1
    for d in dirs:
        top[d.split("/", 1)[0] if "/" in d else "."]["dirs"] += 1

    # importable packages = directories that contain __init__.py
    pkg = defaultdict(lambda: {"py_files": 0, "bytes": 0})
    for f in py_files:
        parts = f.split("/")
        pkgdir = "/".join(parts[:-1]) if len(parts) > 1 else "."
        pkg[pkgdir]["py_files"] += 1
        pkg[pkgdir]["bytes"] += sizes[f]
    packages = [{"path": k, "py_files": v["py_files"], "bytes": v["bytes"]}
                for k, v in sorted(pkg.items()) if v["py_files"] >= 2]
    packages.sort(key=lambda x: -x["py_files"])

    test_files = [f for f in files
                  if (Path(f).name.startswith("test_") and f.endswith(".py"))
                  or (f.endswith("_test.py"))
                  or ("/tests/" in f"/{f}" and f.endswith(".py"))
                  or ("/testing/" in f"/{f}" and f.endswith(".py"))]
    test_roots = sorted({f.split("/", 1)[0] for f in test_files if "/" in f})

    # configuration excerpts (structure + testing instructions)
    cfg = {}
    for f in files:
        name = Path(f).name
        if name in CONFIG_NAMES and f.count("/") <= 2:
            try:
                text = (root / f).read_text(encoding="utf-8", errors="replace")
            except Exception:                                          # noqa: BLE001
                continue
            cfg[f] = text[:3500]
            if len(cfg) >= 12:
                break

    ci = {}
    for f in files:
        if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml")):
            try:
                ci[f] = (root / f).read_text(encoding="utf-8", errors="replace")[:2500]
            except Exception:                                          # noqa: BLE001
                pass
        if len(ci) >= 3:
            break

    # infer how the project runs tests from the snapshot itself
    style, template, evidence = "pytest", "python -m pytest -rA <TEST_ID>", []
    if "tests/runtests.py" in files:
        style = "django"
        template = "python tests/runtests.py --settings=test_sqlite --parallel 1 <TEST_ID>"
        evidence.append("tests/runtests.py")
    elif "bin/test" in files:
        style = "sympy"
        template = "bin/test -C --verbose <TEST_ID>"
        evidence.append("bin/test")
    joined = "\n".join(cfg.values())
    if re.search(r"\[tool\.pytest|\[pytest\]|\[tool:pytest\]", joined):
        evidence.append("pytest configuration section")
        if style == "pytest":
            template = "python -m pytest -rA <TEST_ID>"
    if any(f.startswith(".github/workflows/") for f in ci):
        evidence.append(sorted(ci)[0])

    return {
        "repo": repo,
        "snapshot_commit": sha,
        "snapshot_source": f"https://codeload.github.com/{repo}/tar.gz/{sha}",
        "files_total": len(files),
        "dirs_total": len(dirs),
        "bytes_total": int(sum(sizes.values())),
        "python_files": len(py_files),
        "python_bytes": int(py_loc),
        "language_mix": [{"ext": e, "files": n} for e, n in ext.most_common(12)],
        "top_level": [{"name": k, **v} for k, v in sorted(top.items(), key=lambda kv: -kv[1]["files"])][:40],
        "packages": packages[:60],
        "test_roots": test_roots,
        "test_files": len(test_files),
        "test_file_samples": test_files[:40],
        "test_cmd_style": style,
        "test_cmd_template": template,
        "test_cmd_evidence": evidence,
        "config_files": cfg,
        "ci_workflows": ci,
        "file_tree": files,
    }


def to_md(s: dict) -> str:
    lines = [f"# Repository structure - {s['repo']}", "",
             f"- snapshot commit: `{s['snapshot_commit']}`",
             f"- files: {s['files_total']} ({s['python_files']} Python, "
             f"{s['python_bytes'] / 1e6:.1f} MB of Python source)",
             f"- test files: {s['test_files']} under {', '.join(s['test_roots'][:6]) or '-'}", "",
             "## Top-level layout", "", "| entry | files | dirs |", "|---|---|---|"]
    lines += [f"| `{t['name']}` | {t['files']} | {t['dirs']} |" for t in s["top_level"][:25]]
    lines += ["", "## Largest packages", "", "| package | .py files |", "|---|---|"]
    lines += [f"| `{p['path']}` | {p['py_files']} |" for p in s["packages"][:20]]
    lines += ["", "## Testing", "",
              f"- inferred style: **{s['test_cmd_style']}**",
              f"- command template: `{s['test_cmd_template']}`",
              f"- evidence: {', '.join('`' + e + '`' for e in s['test_cmd_evidence']) or '-'}",
              f"- sample test files: {', '.join('`' + t + '`' for t in s['test_file_samples'][:8])}"]
    return "\n".join(lines) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tasks = pd.read_json(ROOT / "tasks" / "tasks.jsonl", lines=True)
    repos = sorted(tasks.repo.unique())
    only = sys.argv[1:] if len(sys.argv) > 1 else None
    if only:
        repos = [r for r in repos if r in only]
    index = {}
    idx_path = OUT / "index.json"
    if idx_path.exists():
        index = json.loads(idx_path.read_text(encoding="utf-8"))
    for repo in repos:
        sha = median_commit(tasks, repo)
        print(f"[{repo}] median base commit {sha[:10]}")
        try:
            tarball = download(repo, sha)
            if tarball is not None:
                with tempfile.TemporaryDirectory() as td:
                    tmp = Path(td)
                    with tarfile.open(tarball) as tar:
                        safe_extract(tar, tmp)
                    roots = [p for p in tmp.iterdir() if p.is_dir()]
                    root = roots[0] if roots else tmp
                    summary = analyse(repo, sha, root)
                summary["snapshot_method"] = "codeload_tarball"
            else:
                print("  codeload unavailable -> GitHub API fallback")
                summary = api_snapshot(repo, sha)
            slug = repo.replace("/", "__")
            write_json(OUT / f"{slug}.json", summary)
            (OUT / f"{slug}.md").write_text(to_md(summary), encoding="utf-8")
            index[repo] = {"status": "ok", "snapshot_commit": sha,
                           "files": summary["files_total"], "test_files": summary["test_files"],
                           "test_cmd_style": summary["test_cmd_style"], "file": f"{slug}.json"}
            print(f"  ok: {summary['files_total']} files, {summary['test_files']} test files, "
                  f"style={summary['test_cmd_style']}")
        except Exception as exc:                                   # noqa: BLE001
            print(f"  FAILED: {exc}")
            index.setdefault(repo, {})
            index[repo].update({"status": "failed", "error": str(exc)})
            index[repo].setdefault("snapshot_commit", sha)
        write_json(idx_path, index)
    done = sum(1 for v in index.values() if v.get("status") == "ok")
    print(f"\n{done}/{len(tasks.repo.unique())} repositories with a snapshot")


if __name__ == "__main__":
    main()


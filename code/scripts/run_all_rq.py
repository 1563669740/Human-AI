"""Run the four RQ analyses over one session-records file.

    python scripts/run_all_rq.py --sessions runs/mechanism/sessions.jsonl \
        --out results --rq 1,2,3,4

Optional annotation files (see the module docstrings of ``rq.rq2_evidence_reuse``
and ``rq.rq3_control_adjustment``) enable the process analyses; without them the
corresponding sections are skipped and reported as unavailable.  The RQ2
scenario enumeration needs no annotations and runs by default.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.runner import load_session_records
from rq import rq1_initial_delegation, rq2_evidence_reuse, rq3_control_adjustment, rq4_overall
from rq.report import ensure_dir


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sessions", required=True)
    parser.add_argument("--out", default="results")
    parser.add_argument("--rq", default="1,2,3,4")
    parser.add_argument("--signals", default=None, help="RQ2 signal annotations JSONL")
    parser.add_argument("--links", default=None, help="RQ2 link annotations JSONL")
    parser.add_argument("--records", default=None, help="RQ2 sampled-record annotations JSONL")
    parser.add_argument("--process", default=None, help="RQ2 process annotations JSONL")
    parser.add_argument("--handbacks", default=None, help="RQ3 handback annotations JSONL")
    parser.add_argument("--record-checks", default=None, help="RQ4 timed record-check observations JSONL")
    parser.add_argument("--check-minutes", type=float, default=None)
    parser.add_argument("--n-boot", type=int, default=20000)
    parser.add_argument("--max-depth", type=int, default=5)
    parser.add_argument("--no-scenarios", action="store_true")
    args = parser.parse_args(argv)

    rows = [record.to_dict() for record in load_session_records(args.sessions)]
    out = ensure_dir(args.out)
    wanted = {part.strip() for part in args.rq.split(",") if part.strip()}
    summary: Dict[str, object] = {"sessions": len(rows), "analyses": {}}

    if "1" in wanted:
        summary["analyses"]["rq1"] = rq1_initial_delegation.analyze(rows, out_dir=out / "rq1")
    if "2" in wanted:
        from rq.stats import load_rows

        summary["analyses"]["rq2"] = rq2_evidence_reuse.analyze(
            rows,
            signal_rows=load_rows(args.signals) if args.signals else (),
            link_rows=load_rows(args.links) if args.links else (),
            record_rows=load_rows(args.records) if args.records else (),
            process_rows=load_rows(args.process) if args.process else (),
            check_minutes=args.check_minutes,
            run_scenarios=not args.no_scenarios,
            max_depth=args.max_depth,
            out_dir=out / "rq2",
        )
    if "3" in wanted:
        from rq.stats import load_rows

        summary["analyses"]["rq3"] = rq3_control_adjustment.analyze(
            rows,
            handback_rows=load_rows(args.handbacks) if args.handbacks else (),
            out_dir=out / "rq3",
        )
    if "4" in wanted:
        from rq.stats import load_rows

        summary["analyses"]["rq4"] = rq4_overall.analyze(
            rows,
            check_rows=load_rows(args.record_checks) if args.record_checks else (),
            n_boot=args.n_boot,
            out_dir=out / "rq4",
        )

    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"sessions": len(rows), "analyses": sorted(summary["analyses"])}, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

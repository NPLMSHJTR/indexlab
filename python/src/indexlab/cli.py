"""Command-line interface for indexlab."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__
from .harness import run

EXIT_OK = 0
EXIT_ERROR = 2
ROOT = Path(__file__).resolve().parents[3]


def cmd_run(args: argparse.Namespace) -> int:
    workdir = Path(args.workdir)
    result = run(workdir, orders=args.orders, threshold=args.threshold, repeats=args.repeats)
    result_path = workdir / "results.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    report = workdir / "reports" / "report.html"
    report.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            str(ROOT / "src" / "report.ts"),
            "--result",
            str(result_path),
            "--out",
            str(report),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    print(
        f"indexlab {__version__}  {result['queries']} queries  "
        f"{result['baseline_total_ms']:.0f} ms -> {result['final_total_ms']:.0f} ms "
        f"({result['speedup']:.2f}x)"
    )
    print(
        f"accepted {len(result['accepted'])}  rejected {len(result['candidates']) - len(result['accepted'])}  "  # noqa: E501
        f"storage +{(result['size_after'] - result['size_before']) / 1e6:.1f} MB"
    )
    for item in result["accepted"]:
        print(f"  keep {item['table']}.{item['column']}  (+{item['gain_ms']:.0f} ms)")
    print(
        f"independent re-measure: {result['verified_before_ms']:.0f} -> "
        f"{result['verified_after_ms']:.0f} ms ({result['verified_speedup']:.2f}x)"
    )
    print(f"report: {report}")
    return EXIT_OK if all(result["checks"].values()) else EXIT_ERROR


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="indexlab", description="Measure index candidates on a real SQLite workload."
    )
    parser.add_argument("--version", action="version", version=f"indexlab {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_cmd = subparsers.add_parser("run", help="build a database, test candidates, and report")
    run_cmd.add_argument("--orders", type=int, default=600_000)
    run_cmd.add_argument("--threshold", type=float, default=0.06)
    run_cmd.add_argument("--repeats", type=int, default=5)
    run_cmd.add_argument("--workdir", default="indexlab-run")
    run_cmd.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, OSError) as error:
        print(f"indexlab: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())

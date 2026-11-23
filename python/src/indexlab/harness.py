"""Independent check of indexlab's claims.

The analyzer decides which indexes to keep; this module re-measures the workload
on a fresh copy before and after applying those indexes, without reusing the
analyzer's numbers. If the two disagree, the report says so.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

from .analyze import analyze
from .dataset import build, queries


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _total(connection: sqlite3.Connection, workload: list[dict[str, str]], repeats: int = 5) -> float:
    total = 0.0
    for query in workload:
        connection.execute(query["sql"]).fetchall()
        best = float("inf")
        for _ in range(repeats):
            started = time.perf_counter()
            connection.execute(query["sql"]).fetchall()
            best = min(best, (time.perf_counter() - started) * 1000)
        total += best
    return total


def run(
    workdir: Path, orders: int = 600_000, threshold: float = 0.10, repeats: int = 3, seed: int = 5
) -> dict[str, Any]:
    workdir.mkdir(parents=True, exist_ok=True)
    db = workdir / "workload.db"
    sizes = build(db, orders=orders, seed=seed)
    workload = queries()
    before_hash = _hash(db)

    result = analyze(db, workload, workdir / "analyze", threshold=threshold, repeats=repeats)

    scratch = workdir / "verify.db"
    shutil.copy2(db, scratch)
    connection = sqlite3.connect(scratch)
    connection.execute("PRAGMA cache_size = -64000")
    measured_before = _total(connection, workload, repeats)
    for item in result["accepted"]:
        connection.execute(
            f'CREATE INDEX "idx_{item["table"]}_{item["column"]}" ON "{item["table"]}" ("{item["column"]}")'
        )
    connection.execute("ANALYZE")
    measured_after = _total(connection, workload, repeats)
    connection.close()
    scratch.unlink(missing_ok=True)

    verified_speedup = measured_before / max(0.001, measured_after)
    return {
        **result,
        "sizes": sizes,
        "original_unchanged": _hash(db) == before_hash,
        "verified_before_ms": round(measured_before, 2),
        "verified_after_ms": round(measured_after, 2),
        "verified_speedup": round(verified_speedup, 2),
        "checks": {
            "original_untouched": _hash(db) == before_hash,
            "analyzer_speedup_confirmed": verified_speedup >= 1.15,
            "at_least_one_index": len(result["accepted"]) >= 1,
        },
    }

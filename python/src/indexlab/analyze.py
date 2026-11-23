"""Measure index candidates instead of guessing them.

For every candidate the tool copies the database, creates the index in the copy,
re-runs the whole workload, and keeps the candidate only if the total time drops
enough to justify it. The original database is never modified; its hash is checked
in the report.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import sqlite3
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ALIAS_PATTERN = re.compile(
    r"\b(?:FROM|JOIN)\s+([A-Za-z_]\w*)(?:\s+(?:AS\s+)?([A-Za-z_]\w*))?",
    re.IGNORECASE,
)
KEYWORDS = {"where", "join", "on", "group", "order", "limit", "left", "inner", "outer"}


@dataclass
class Candidate:
    table: str
    column: str
    reason: str
    total_ms: float = 0.0
    per_query: dict[str, float] = field(default_factory=dict)
    gain_ms: float = 0.0
    accepted: bool = False
    rejection: str = ""


def _aliases(sql: str) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for match in ALIAS_PATTERN.finditer(sql):
        table = match.group(1)
        alias = match.group(2) or table
        if alias.lower() in KEYWORDS:
            alias = table
        aliases[alias] = table
        aliases[table] = table
    return aliases


def _columns(sql: str, aliases: dict[str, str]) -> list[tuple[str, str, str]]:
    """Return (table, column, reason) triples mentioned in predicates."""
    found: list[tuple[str, str, str]] = []
    tables = sorted(set(aliases.values()))

    def resolve(qualifier: str | None, column: str) -> str | None:
        if qualifier and qualifier in aliases:
            return aliases[qualifier]
        if len(tables) == 1:
            return tables[0]
        return None

    for match in re.finditer(
        r"(?:(?P<qual>[A-Za-z_]\w*)\.)?(?P<col>[A-Za-z_]\w*)\s*(?:=|>=|<=|>|<|LIKE|IN|BETWEEN)",
        sql,
        re.IGNORECASE,
    ):
        column = match.group("col")
        if column.lower() in ("select", "from", "where", "and", "or", "by"):
            continue
        table = resolve(match.group("qual"), column)
        if table:
            found.append((table, column, "predicate"))

    for match in re.finditer(
        r"ON\s+([A-Za-z_]\w*)\.([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\.([A-Za-z_]\w*)",
        sql,
        re.IGNORECASE,
    ):
        left_table = aliases.get(match.group(1))
        right_table = aliases.get(match.group(3))
        if left_table:
            found.append((left_table, match.group(2), "join"))
        if right_table:
            found.append((right_table, match.group(4), "join"))

    for match in re.finditer(
        r"ORDER\s+BY\s+(?:([A-Za-z_]\w*)\.)?([A-Za-z_]\w*)(?:\s+(?:ASC|DESC))?",
        sql,
        re.IGNORECASE,
    ):
        table = resolve(match.group(1), match.group(2))
        if table:
            found.append((table, match.group(2), "order"))
    return found


def candidate_columns(workload: list[dict[str, str]]) -> list[Candidate]:
    seen: dict[tuple[str, str], Candidate] = {}
    for query in workload:
        aliases = _aliases(query["sql"])
        for table, column, reason in _columns(query["sql"], aliases):
            key = (table, column)
            if key not in seen:
                seen[key] = Candidate(table, column, reason)
            if reason == "join":
                seen[key].reason = "join"
    return sorted(seen.values(), key=lambda item: (item.table, item.column))


def _primary_keys(connection: sqlite3.Connection) -> dict[str, set[str]]:
    keys: dict[str, set[str]] = {}
    for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        keys[table] = {row[1] for row in connection.execute(f"PRAGMA table_info({table})") if row[5]}
    return keys


def _time_query(connection: sqlite3.Connection, sql: str, repeats: int = 3) -> float:
    # Best-of-N rather than the median: the machine's scheduler can only make a
    # query slower, never faster than its true cost, so the minimum is the least
    # noisy estimator of the work the query actually does.
    connection.execute(sql).fetchall()
    best = float("inf")
    for _ in range(repeats):
        started = time.perf_counter()
        connection.execute(sql).fetchall()
        best = min(best, (time.perf_counter() - started) * 1000)
    return best


def _plan(connection: sqlite3.Connection, sql: str) -> list[str]:
    return [row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + sql)]


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def analyze(
    db: Path, workload: list[dict[str, str]], workdir: Path, threshold: float = 0.15, repeats: int = 3
) -> dict[str, Any]:
    workdir.mkdir(parents=True, exist_ok=True)
    scratch = workdir / "scratch.db"
    shutil.copy2(db, scratch)
    original_hash = _hash(db)
    size_before = db.stat().st_size

    connection = sqlite3.connect(scratch)
    connection.execute("PRAGMA cache_size = -64000")
    baseline: dict[str, float] = {}
    plans: dict[str, list[str]] = {}
    for query in workload:
        baseline[query["id"]] = _time_query(connection, query["sql"], repeats)
        plans[query["id"]] = _plan(connection, query["sql"])
    baseline_total = sum(baseline.values())

    primary = _primary_keys(connection)
    candidates = [
        candidate
        for candidate in candidate_columns(workload)
        if candidate.column not in primary.get(candidate.table, set())
    ]

    measured: list[Candidate] = []
    for candidate in candidates[:14]:
        name = f"idx_{candidate.table}_{candidate.column}"
        try:
            connection.execute(f'CREATE INDEX "{name}" ON "{candidate.table}" ("{candidate.column}")')
            connection.execute("ANALYZE")
            timings = {query["id"]: _time_query(connection, query["sql"], repeats) for query in workload}
        finally:
            connection.execute(f'DROP INDEX IF EXISTS "{name}"')
        candidate.per_query = timings
        candidate.total_ms = sum(timings.values())
        candidate.gain_ms = baseline_total - candidate.total_ms
        measured.append(candidate)

    # Re-measure the baseline after the candidate sweep. SQLite's page cache and
    # the machine's clock both drift; without this second reading, a candidate can
    # look 40 ms faster simply because it ran later.
    baseline_again = {query["id"]: _time_query(connection, query["sql"], repeats) for query in workload}
    baseline = {key: statistics.median([baseline[key], baseline_again[key]]) for key in baseline}
    baseline_total = sum(baseline.values())
    for candidate in measured:
        candidate.total_ms = sum(candidate.per_query.values())
        candidate.gain_ms = baseline_total - candidate.total_ms

    accepted: list[Candidate] = []
    pool = sorted(measured, key=lambda item: item.gain_ms, reverse=True)
    for candidate in pool:
        if candidate.gain_ms <= 0:
            candidate.rejection = "no measurable gain"
            continue
        # A single query that becomes ten times faster is worth keeping even when
        # its share of the total workload is small; otherwise a broad but noisy
        # gain decides everything and the threshold flaps between runs.
        query_wins = [
            query_id for query_id, before in baseline.items()
            if candidate.per_query.get(query_id, before) > 0
            and before / candidate.per_query[query_id] >= 2.0
            and before - candidate.per_query[query_id] >= 5.0
        ]
        meets_total = candidate.gain_ms >= baseline_total * threshold
        if not meets_total and not (query_wins and candidate.gain_ms >= baseline_total * 0.03):
            candidate.rejection = (
                f"gain below {threshold:.0%} of workload time and no query doubled"
            )
            continue
        if candidate.gain_ms < 15:
            candidate.rejection = "gain below the 15 ms floor"
            continue
        candidate.accepted = True
        accepted.append(candidate)
        if len(accepted) >= 3:
            break

    for candidate in measured:
        if not candidate.accepted and not candidate.rejection:
            candidate.rejection = "superseded by a better candidate"

    if accepted:
        for candidate in accepted:
            name = f"idx_{candidate.table}_{candidate.column}"
            connection.execute(f'CREATE INDEX "{name}" ON "{candidate.table}" ("{candidate.column}")')
        connection.execute("ANALYZE")
        final = {query["id"]: _time_query(connection, query["sql"], repeats) for query in workload}
        final_plans = {query["id"]: _plan(connection, query["sql"]) for query in workload}
    else:
        final = dict(baseline)
        final_plans = dict(plans)

    size_after = scratch.stat().st_size
    connection.close()
    scratch.unlink(missing_ok=True)

    return {
        "db": str(db),
        "queries": len(workload),
        "baseline_total_ms": round(baseline_total, 2),
        "final_total_ms": round(sum(final.values()), 2),
        "speedup": round(baseline_total / max(0.001, sum(final.values())), 2),
        "original_unchanged": _hash(db) == original_hash,
        "size_before": size_before,
        "size_after": size_after,
        "baseline": {key: round(value, 2) for key, value in baseline.items()},
        "final": {key: round(value, 2) for key, value in final.items()},
        "plans": plans,
        "final_plans": final_plans,
        "candidates": [
            {
                "table": candidate.table,
                "column": candidate.column,
                "reason": candidate.reason,
                "gain_ms": round(candidate.gain_ms, 2),
                "accepted": candidate.accepted,
                "rejection": candidate.rejection,
                "per_query": {key: round(value, 2) for key, value in candidate.per_query.items()},
            }
            for candidate in measured
        ],
        "accepted": [
            {"table": candidate.table, "column": candidate.column, "gain_ms": round(candidate.gain_ms, 2)}
            for candidate in accepted
        ],
    }

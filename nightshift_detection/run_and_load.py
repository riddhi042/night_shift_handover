"""Run the pipeline, time it, and load its results into SQLite for the dashboard.

    python run_and_load.py ../data --workers 4

pipeline.py and the detectors are NOT modified. Steps:
  1. Run pipeline.py as a subprocess -> wall-clock time, output CSVs, summary numbers.
  2. Rebuild the cleaned per-interval series by calling the pipeline's own
     partition() / deduplicate() and nightshift.traffic.traffic_by_slot().
  3. Load everything into night_shift.db and cross-check it against the
     numbers the pipeline itself printed.
"""
import argparse
import csv
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import astuple
from datetime import datetime, timezone
from pathlib import Path

import pipeline
from nightshift.models import SLOT
from nightshift.traffic import traffic_by_slot

HERE = Path(__file__).resolve().parent
OUT_FMT = "%Y-%m-%d %H:%M:%S"

SCHEMA = """
CREATE TABLE kpi_clean (
    cell_id TEXT NOT NULL, site_id TEXT NOT NULL, interval_start TEXT NOT NULL,
    avail_sec REAL, traffic_bytes REAL, prb_util_pct REAL, is_down INTEGER NOT NULL,
    PRIMARY KEY (cell_id, interval_start));
CREATE TABLE incidents (
    incident_id INTEGER PRIMARY KEY, site_id TEXT NOT NULL, start_ts TEXT NOT NULL,
    end_ts TEXT NOT NULL, duration_min REAL NOT NULL, is_planned INTEGER NOT NULL,
    cells_affected INTEGER, cell_ids TEXT);
CREATE TABLE sleeping_cell_suspects (
    cell_id TEXT NOT NULL, site_id TEXT NOT NULL,
    expected_traffic_bytes REAL NOT NULL, actual_traffic_bytes REAL NOT NULL,
    evidence TEXT NOT NULL, window_start TEXT, window_end TEXT, severity TEXT);
CREATE TABLE pipeline_runs (
    run_id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, rows_input INTEGER NOT NULL,
    duration_sec REAL NOT NULL, workers INTEGER NOT NULL, rows_per_sec REAL,
    rows_late_dropped INTEGER, rows_dedup_or_decommissioned INTEGER,
    unique_readings INTEGER);
"""
INDEXES = "CREATE INDEX idx_kpi_ts ON kpi_clean(interval_start);"


def ts(value: str) -> str:
    """2026-12-07T01:50:00Z -> 2026-12-07 01:50:00"""
    return value.replace("T", " ").rstrip("Z")


def num(value):
    return None if value in ("", None) else float(value)


def fields(reading):
    """Reading -> plain tuple, whether it is a NamedTuple or a dataclass."""
    if isinstance(reading, tuple):
        return tuple(reading)
    try:
        return astuple(reading)
    except TypeError:
        sys.exit("Reading is neither a NamedTuple nor a dataclass - "
                 "paste nightshift/models.py so the loader can be adapted.")


# --------------------------------------------------------------------------- #
# 1. Run and time the real pipeline
# --------------------------------------------------------------------------- #
def run_pipeline(data: Path, out: Path, workers: int):
    cmd = [sys.executable, str(HERE / "pipeline.py"), str(data),
           "--out", str(out), "--workers", str(workers)]
    started = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE)
    seconds = time.perf_counter() - t0
    if proc.returncode != 0:
        sys.exit(f"pipeline.py failed:\n{proc.stderr}")
    print(proc.stdout)
    try:
        rows, late, unique = map(int, re.search(
            r"rows (\d+) late (\d+) unique (\d+)", proc.stdout).groups())
        n_inc, n_planned = map(int, re.search(
            r"site incidents (\d+) planned (\d+)", proc.stdout).groups())
        tb, prb = map(float, re.search(
            r"total traffic TB ([\d.]+) mean PRB % ([\d.]+)", proc.stdout).groups())
    except AttributeError:
        sys.exit("Could not parse the pipeline's summary lines - did its print format change?")
    return started, seconds, dict(rows=rows, late=late, unique=unique, incidents=n_inc,
                                  planned=n_planned, tb=tb, prb=prb)


# --------------------------------------------------------------------------- #
# 2. Rebuild the cleaned per-interval table with the pipeline's own functions
# --------------------------------------------------------------------------- #
def kpi_rows(data: Path, cells: dict):
    with tempfile.TemporaryDirectory() as folder:
        paths, origin, _, _ = pipeline.partition(data / "kpi_5min.csv", cells, folder)
        stamps = {}
        for path in paths:
            with open(path, newline="") as f:
                series = pipeline.deduplicate(csv.reader(f), cells, origin)
            for cell, by_slot in series.items():
                site = cells[cell]["site_id"]
                traffic = traffic_by_slot(by_slot)
                for slot in sorted(by_slot):
                    avail, _total, prb, _rrc, _calls = fields(by_slot[slot])[:5]
                    if slot not in stamps:
                        stamps[slot] = (origin + slot * SLOT).strftime(OUT_FMT)
                    t = traffic.get(slot)
                    yield (cell, site, stamps[slot], avail,
                           t[0] if t else 0, prb, int(avail == 0))


def load_kpi(con, rows):
    n, total, prb_sum, prb_n, batch = 0, 0, 0.0, 0, []
    sql = "INSERT INTO kpi_clean VALUES (?,?,?,?,?,?,?)"
    for row in rows:
        batch.append(row)
        n += 1
        total += row[4]
        if row[5] is not None:
            prb_sum += row[5]
            prb_n += 1
        if len(batch) >= 20_000:
            con.executemany(sql, batch)
            batch.clear()
    if batch:
        con.executemany(sql, batch)
    return n, total, (prb_sum / prb_n if prb_n else None)


# --------------------------------------------------------------------------- #
# 3. Load the detector outputs
# --------------------------------------------------------------------------- #
def load_incidents(con, path: Path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    con.executemany(
        "INSERT INTO incidents VALUES (?,?,?,?,?,?,?,?)",
        [(i, r["site_id"], ts(r["start_utc"]), ts(r["end_utc"]), float(r["minutes"]),
          int(r["planned"] == "True"), len(r["cells"].split()), ", ".join(r["cells"].split()))
         for i, r in enumerate(rows, 1)])
    return len(rows), sum(r["planned"] == "True" for r in rows)


def load_suspects(con, path: Path, cells: dict):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        evidence = {  # every value comes straight from the pipeline's CSV columns
            "Low intervals in window": int(r["low_intervals"]),
            "Zero intervals in window": int(r["zero_intervals"]),
            "PRB utilisation, window mean (%)": num(r["prb_pct"]),
            "PRB utilisation, baseline (%)": num(r["prb_baseline_pct"]),
            "RRC connections, mean": num(r["rrc_mean"]),
            "Call attempts, mean": num(r["calls_mean"]),
            "Peer ratio": num(r["peer_ratio"]),
            "Detector confidence": r["confidence"],
        }
        out.append((r["cell_id"], cells[r["cell_id"]]["site_id"],
                    float(r["expected_mb"]) * 1e6, float(r["observed_mb"]) * 1e6,
                    json.dumps(evidence), ts(r["start_utc"]), ts(r["end_utc"]),
                    r["confidence"]))
    con.executemany("INSERT INTO sleeping_cell_suspects VALUES (?,?,?,?,?,?,?,?)", out)
    return len(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("--out", type=Path, default=Path("output"))
    ap.add_argument("--db", type=Path, default=Path("night_shift.db"))
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    data, out, db = args.data.resolve(), HERE / args.out, HERE / args.db

    started, seconds, stats = run_pipeline(data, out, args.workers)

    with open(data / "cells.csv", newline="") as f:
        cells = {r["cell_id"]: r for r in csv.DictReader(f)}

    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=OFF")   # no journal files next to the DB (OneDrive)
    con.execute("PRAGMA synchronous=OFF")
    con.executescript(SCHEMA)

    n, total, prb_mean = load_kpi(con, kpi_rows(data, cells))
    n_inc, n_planned = load_incidents(con, out / "incidents.csv")
    n_sus = load_suspects(con, out / "sleeping_suspects.csv", cells)
    con.execute(
        "INSERT INTO pipeline_runs (started_at, rows_input, duration_sec, workers, rows_per_sec,"
        " rows_late_dropped, rows_dedup_or_decommissioned, unique_readings)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (started.strftime(OUT_FMT), stats["rows"], round(seconds, 3), args.workers,
         round(stats["rows"] / seconds, 1), stats["late"],
         stats["rows"] - stats["late"] - stats["unique"], stats["unique"]))
    con.executescript(INDEXES)
    con.commit()
    con.close()

    print(f"\nWrote {db}")
    print(f"  kpi_clean {n:,} rows | incidents {n_inc} | suspects {n_sus}")
    print(f"  pipeline: {stats['rows']:,} rows in {seconds:.2f}s "
          f"({stats['rows'] / seconds:,.0f} rows/s, {args.workers} workers)")
    print("\nCross-check against the pipeline's own printed numbers:")
    checks = [
        ("unique readings", n, stats["unique"], 0),
        ("total traffic (TB)", total / 1e12, stats["tb"], 0.0011),
        ("mean PRB (%)", prb_mean, stats["prb"], 0.011),
        ("site incidents", n_inc, stats["incidents"], 0),
        ("planned incidents", n_planned, stats["planned"], 0),
    ]
    for name, mine, theirs, tol in checks:
        ok = mine is not None and abs(mine - theirs) <= tol + 1e-9
        print(f"  {'OK      ' if ok else 'MISMATCH'} {name}: db={mine} pipeline={theirs}")


if __name__ == "__main__":
    main()
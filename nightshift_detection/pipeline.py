"""Streaming, multi-process pipeline.

    python pipeline.py DATA_DIR [--out output] [--workers 4]

Stage 1 (one process): stream the CSV, apply the 2 h lateness rule against one
global watermark, and write each row to a partition file chosen by site.
Stage 2 (worker processes): each worker streams one partition, resolves
duplicates and runs the detectors. A site is never split across partitions.
"""
import argparse
import csv
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from multiprocessing import Pool
from pathlib import Path

from nightshift.incidents import detect_incidents
from nightshift.models import SLOT, Reading, Window
from nightshift.normalise import ist_to_utc, prb_percent
from nightshift.sleeping import detect_sleeping
from nightshift.traffic import traffic_by_slot

FMT = "%Y-%m-%dT%H:%M:%SZ"
MAX_LATE = timedelta(hours=2)
PARTITIONS = 16  # more partitions than workers keeps each worker's memory small
COLUMNS = ["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util",
           "rrc_conn", "call_attempts", "avail_sec"]


def partition(kpi_path, cells, folder):
    """Stream the raw file once. Nothing but counters is kept in memory."""
    sites = sorted({c["site_id"] for c in cells.values()})
    part_of = {s: i % PARTITIONS for i, s in enumerate(sites)}
    paths = [Path(folder) / f"part{i}.csv" for i in range(PARTITIONS)]
    files = [open(p, "w", newline="") for p in paths]
    writers = [csv.writer(f) for f in files]
    watermark = origin = None
    rows = late = 0
    try:
        with open(kpi_path, newline="") as f:
            for r in csv.DictReader(f):
                ts = datetime.strptime(r["ts"], FMT)
                origin = origin or ts.replace(hour=0, minute=0)
                watermark = max(watermark or ts, ts)
                rows += 1
                if watermark - ts > MAX_LATE:
                    late += 1
                    continue
                writers[part_of[cells[r["cell_id"]]["site_id"]]].writerow(
                    [r[c] for c in COLUMNS])
    finally:
        for f in files:
            f.close()
    return paths, origin, rows, late


def deduplicate(rows, cells, origin):
    """One reading per cell per interval; highest ingest_seq wins.
    Rows sent at or after decommissioning are ignored."""
    best = {}
    stopped = {c: datetime.strptime(v["decommissioned_at"], FMT)
               for c, v in cells.items() if v.get("decommissioned_at")}
    for seq, ts, cell, total, prb, rrc, calls, avail in rows:
        when = datetime.strptime(ts, FMT)
        if cell in stopped and when >= stopped[cell]:
            continue
        key, seq = (cell, int((when - origin) / SLOT)), int(seq)
        if key not in best or seq > best[key][0]:
            best[key] = (seq, Reading(int(avail), int(total),
                                      prb_percent(prb, cells[cell]["vendor"]),
                                      int(rrc), int(calls)))
    series = defaultdict(dict)
    for (cell, slot), (_, reading) in best.items():
        series[cell][slot] = reading
    return series


def work(job):
    path, cells, windows, origin = job
    with open(path, newline="") as f:
        series = deduplicate(csv.reader(f), cells, origin)
    site = {c: v["site_id"] for c, v in cells.items()}
    prbs = [r.prb_util for v in series.values() for r in v.values() if r.prb_util is not None]
    return {
        "incidents": detect_incidents(series, site, windows),
        "suspects": detect_sleeping(series, site, windows),
        "unique": sum(map(len, series.values())),
        "bytes": sum(b for v in series.values() for b, _ in traffic_by_slot(v).values()),
        "prb_sum": sum(prbs),
        "prb_count": len(prbs),
    }


def rounded(value, digits=2):
    return "" if value is None else round(value, digits)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("--out", type=Path, default=Path("output"))
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    with open(args.data / "cells.csv", newline="") as f:
        cells = {r["cell_id"]: r for r in csv.DictReader(f)}

    with tempfile.TemporaryDirectory() as folder:
        paths, origin, rows, late = partition(args.data / "kpi_5min.csv", cells, folder)
        windows = defaultdict(list)
        with open(args.data / "maintenance.csv", newline="") as f:
            for m in csv.DictReader(f):
                windows[m["site_id"]].append(Window.from_datetimes(
                    ist_to_utc(m["start_ist"]), ist_to_utc(m["end_ist"]), origin))
        jobs = [(p, cells, dict(windows), origin) for p in paths]
        with Pool(args.workers) as pool:
            parts = pool.map(work, jobs, chunksize=1)

    incidents = sorted((i for p in parts for i in p["incidents"]),
                       key=lambda i: (i.start, i.site_id))
    suspects = sorted((s for p in parts for s in p["suspects"]),
                      key=lambda s: (s.confidence != "high", s.ratio, -s.low_slots, s.cell_id))

    args.out.mkdir(exist_ok=True)
    stamp = lambda slot: (origin + slot * SLOT).strftime(FMT)
    with open(args.out / "incidents.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["site_id", "start_utc", "end_utc", "minutes", "cells", "planned"])
        for i in incidents:
            w.writerow([i.site_id, stamp(i.start), stamp(i.end), (i.end - i.start) * 5,
                        " ".join(i.cells), i.planned])
    with open(args.out / "sleeping_suspects.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "start_utc", "end_utc", "low_intervals", "zero_intervals",
                    "expected_mb", "observed_mb", "prb_pct", "prb_baseline_pct",
                    "rrc_mean", "calls_mean", "peer_ratio", "confidence"])
        for s in suspects:
            w.writerow([s.cell_id, stamp(s.start), stamp(s.end), s.low_slots, s.zero_slots,
                        round(s.expected_bytes / 1e6), round(s.observed_bytes / 1e6),
                        rounded(s.prb_mean), rounded(s.prb_baseline),
                        s.rrc_mean, s.calls_mean, rounded(s.peer_ratio), s.confidence])

    total = lambda key: sum(p[key] for p in parts)
    print("rows", rows, "late", late, "unique", total("unique"))
    print("site incidents", len(incidents), "planned", sum(i.planned for i in incidents))
    print("sleeping", [s.cell_id for s in suspects])
    print("total traffic TB", round(total("bytes") / 1e12, 3),
          "mean PRB %", round(total("prb_sum") / total("prb_count"), 2))


if __name__ == "__main__":
    main()

"""Reproduce findings: python -m analysis.verify DATA_DIR [OUT_DIR] [LATE_CSV]
If DATA_DIR/kpi_late.csv exists, it is ingested automatically as an authorised
backfill. A supplied LATE_CSV overrides that default. Single-process checker,
not the production pipeline."""
import csv
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from nightshift.incidents import detect_incidents
from nightshift.models import SLOT, Reading, Window
from nightshift.normalise import ist_to_utc, prb_percent
from nightshift.sleeping import detect_sleeping
from nightshift.traffic import traffic_by_slot

FMT = "%Y-%m-%dT%H:%M:%SZ"


def main(data, out="results", late_file=None):
    data, out = Path(data), Path(out)
    out.mkdir(exist_ok=True)
    with open(data / "cells.csv") as f:
        cells = {r["cell_id"]: r for r in csv.DictReader(f)}
    best, watermark, origin = {}, None, None
    stats = defaultdict(int)

    def ingest(path, enforce_lateness):
        nonlocal watermark, origin
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                ts = datetime.strptime(r["ts"], FMT)
                origin = origin or ts.replace(hour=0, minute=0)
                watermark = max(watermark or ts, ts)
                stats["rows"] += 1
                # The normal feed obeys the two-hour lateness limit. The
                # explicitly supplied late feed is an authorised backfill.
                if enforce_lateness and watermark - ts > timedelta(hours=2):
                    stats["late_dropped"] += 1
                    continue
                key = (r["cell_id"], int((ts - origin) / SLOT))
                seq = int(r["ingest_seq"])
                stats["duplicate_rows"] += key in best
                if key not in best or seq > best[key][0]:
                    prb = prb_percent(r["prb_util"], cells[key[0]]["vendor"])
                    best[key] = (seq, Reading(int(r["avail_sec"]), int(r["dl_bytes_total"]), prb,
                                              int(r["rrc_conn"]), int(r["call_attempts"])))

    ingest(data / "kpi_5min.csv", enforce_lateness=True)
    # Default to data/kpi_late.csv when present; an explicit path can be
    # supplied as the third CLI argument. Backfill rows bypass only the
    # lateness filter, not duplicate resolution: highest ingest_seq wins.
    late_path = Path(late_file) if late_file else data / "kpi_late.csv"
    if late_path.is_file():
        ingest(late_path, enforce_lateness=False)
    series = defaultdict(dict)
    for (cell, slot), (_, reading) in best.items():
        series[cell][slot] = reading
    site = {c: r["site_id"] for c, r in cells.items()}
    windows = defaultdict(list)
    with open(data / "maintenance.csv") as f:
        for m in csv.DictReader(f):
            windows[m["site_id"]].append(Window.from_datetimes(
                ist_to_utc(m["start_ist"]), ist_to_utc(m["end_ist"]), origin))

    stamp = lambda slot: (origin + slot * SLOT).strftime(FMT)
    incidents = detect_incidents(series, site, windows)
    with open(out / "incidents.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["site_id", "start_utc", "end_utc", "minutes", "cells", "planned"])
        for i in incidents:
            w.writerow([i.site_id, stamp(i.start), stamp(i.end), (i.end - i.start) * 5,
                        " ".join(i.cells), i.planned])
    suspects = detect_sleeping(series, site, windows)
    with open(out / "sleeping_suspects.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "start_utc", "end_utc", "low_intervals", "zero_intervals",
                    "expected_mb", "observed_mb", "prb_pct", "prb_baseline_pct",
                    "rrc_mean", "calls_mean", "peer_ratio", "confidence"])
        for s in suspects:
            w.writerow([s.cell_id, stamp(s.start), stamp(s.end), s.low_slots, s.zero_slots,
                        round(s.expected_bytes / 1e6), round(s.observed_bytes / 1e6),
                        round(s.prb_mean, 2), round(s.prb_baseline, 2),
                        s.rrc_mean, s.calls_mean, round(s.peer_ratio, 2), s.confidence])
    prbs = [r.prb_util for v in series.values() for r in v.values() if r.prb_util is not None]
    total = sum(b for v in series.values() for b, _ in traffic_by_slot(v).values())
    print(dict(stats), "unique", len(best))
    print("site incidents", len(incidents), "planned", sum(i.planned for i in incidents))
    print("sleeping", [s.cell_id for s in suspects])
    print("total traffic TB", round(total / 1e12, 3), "mean PRB %", round(sum(prbs) / len(prbs), 2))


if __name__ == "__main__":
    main(*sys.argv[1:])

"""Independent check of rule 1 (highest ingest_seq wins) and rule 2 (lateness) on the raw CSV."""
import csv
import sqlite3
import sys
from datetime import datetime, timedelta

from nightshift.normalise import prb_percent

data = sys.argv[1] if len(sys.argv) > 1 else "../data"
FMT = "%Y-%m-%dT%H:%M:%SZ"
TWO_H = timedelta(hours=2)

with open(f"{data}/cells.csv", newline="") as f:
    vendor = {r["cell_id"]: r["vendor"] for r in csv.DictReader(f)}

# One pass over the raw file, in file order (this is a verifier, so it keeps one small tuple per key).
seen, pairs = {}, []
watermark, max_late = None, timedelta(0)
late = {"behind watermark": 0, "over 30 min": 0, "over 1 h": 0, "exactly 2 h or more": 0, "over 2 h": 0}
with open(f"{data}/kpi_5min.csv", newline="") as f:
    for r in csv.DictReader(f):
        ts = datetime.strptime(r["ts"], FMT)
        watermark = ts if watermark is None else max(watermark, ts)
        behind = watermark - ts
        max_late = max(max_late, behind)
        late["behind watermark"] += behind > timedelta(0)
        late["over 30 min"] += behind > timedelta(minutes=30)
        late["over 1 h"] += behind > timedelta(hours=1)
        late["exactly 2 h or more"] += behind >= TWO_H
        late["over 2 h"] += behind > TWO_H
        key = (r["cell_id"], r["ts"])
        row = (int(r["ingest_seq"]), int(r["avail_sec"]), r["prb_util"])
        if key in seen:
            pairs.append((key, seen[key], row))      # (first in file, second in file)
            if row[0] > seen[key][0]:
                seen[key] = row
        else:
            seen[key] = row

con = sqlite3.connect("file:night_shift.db?mode=ro", uri=True)


def stored(key):
    cell, ts = key
    return con.execute(
        "SELECT avail_sec, prb_util_pct FROM kpi_clean WHERE cell_id=? AND interval_start=?",
        (cell, ts.replace("T", " ").rstrip("Z"))).fetchone()


def same(db_row, reading, cell):
    want = prb_percent(reading[2], vendor[cell])
    prb_ok = (db_row[1] is None and want is None) or (
        db_row[1] is not None and want is not None and abs(db_row[1] - want) < 1e-6)
    return db_row[0] == reading[1] and prb_ok


identical = differing = ties = first_wins = kept_winner = kept_loser = absent = 0
for key, first, second in pairs:
    if first[1:] == second[1:]:
        identical += 1
        continue
    differing += 1
    ties += first[0] == second[0]
    winner, loser = (first, second) if first[0] > second[0] else (second, first)
    first_wins += winner is first
    row = stored(key)
    if row is None:
        absent += 1
    elif same(row, winner, key[0]):
        kept_winner += 1
    elif same(row, loser, key[0]):
        kept_loser += 1

print(f"duplicate pairs: {len(pairs)}")
print(f"  identical readings in both copies: {identical}")
print(f"  copies that differ:                {differing}")
print(f"    higher ingest_seq came first in the file: {first_wins}")
print(f"    equal ingest_seq (ambiguous):             {ties}")
print(f"    kpi_clean kept the higher-seq copy:       {kept_winner}")
print(f"    kpi_clean kept the lower-seq copy:        {kept_loser}")
print(f"    pair missing from kpi_clean:              {absent}")
print()
print(f"largest lateness vs global watermark: {max_late}")
for name, count in late.items():
    print(f"  rows {name}: {count}")

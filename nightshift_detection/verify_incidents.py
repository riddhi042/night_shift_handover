"""Independent check of incident counts from kpi_clean (rules 4 and 5)."""
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone

con = sqlite3.connect("file:night_shift.db?mode=ro", uri=True)
SLOT = 300  # seconds


def stamp(slot):
    return datetime.fromtimestamp(slot * SLOT, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# Rule 4: down only when avail_sec == 0 (is_down). Missing readings are not "down".
down = defaultdict(list)
for site, cell, slot in con.execute(
        "SELECT site_id, cell_id, CAST(strftime('%s', interval_start) AS INTEGER) / 300 "
        "FROM kpi_clean WHERE is_down = 1 ORDER BY cell_id, 3"):
    down[(site, cell)].append(slot)

# Rule 5: runs of >= 2 consecutive down slots per cell -> [start, end) intervals per site.
per_site = defaultdict(list)
for (site, cell), slots in down.items():
    run = [slots[0]]
    for s in slots[1:] + [None]:
        if s is not None and s == run[-1] + 1:
            run.append(s)
            continue
        if len(run) >= 2:
            per_site[site].append((run[0], run[-1] + 1))
        run = [s] if s is not None else []


def merge(intervals, touching):
    out = []
    for a, b in sorted(intervals):
        if out and (a < out[-1][1] or (touching and a == out[-1][1])):
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


for touching in (False, True):
    merged = {(s, a, b) for s, iv in per_site.items() for a, b in merge(iv, touching)}
    mine = {(s, stamp(a), stamp(b)) for s, a, b in merged}
    theirs = set(con.execute("SELECT site_id, start_ts, end_ts FROM incidents"))
    label = "overlapping or touching" if touching else "strictly overlapping"
    print(f"merge rule: {label}")
    print(f"  independent count: {len(mine)} | pipeline count: {len(theirs)}")
    print(f"  only in independent: {sorted(mine - theirs)[:5]}")
    print(f"  only in pipeline:    {sorted(theirs - mine)[:5]}")

"""Independent check of planned/unplanned (rule 6) from maintenance.csv, IST -> UTC."""
import csv
import sqlite3
import sys
from datetime import datetime, timedelta

data = sys.argv[1] if len(sys.argv) > 1 else "../data"
IST = timedelta(hours=5, minutes=30)


def utc(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M") - IST


windows = {}
with open(f"{data}/maintenance.csv", newline="") as f:
    for m in csv.DictReader(f):
        windows.setdefault(m["site_id"], []).append((utc(m["start_ist"]), utc(m["end_ist"])))

con = sqlite3.connect("file:night_shift.db?mode=ro", uri=True)
rows = con.execute("SELECT site_id, start_ts, end_ts, is_planned FROM incidents").fetchall()
fmt = "%Y-%m-%d %H:%M:%S"


def planned(site, start, end, end_inclusive):
    for ws, we in windows.get(site, []):
        if ws <= start and (end <= we if end_inclusive else end < we):
            return True
    return False


for inclusive in (True, False):
    mine = {(s, a, b) for s, a, b, _ in rows
            if planned(s, datetime.strptime(a, fmt), datetime.strptime(b, fmt), inclusive)}
    theirs = {(s, a, b) for s, a, b, p in rows if p}
    print(f"window end treated as {'inclusive' if inclusive else 'exclusive'}:")
    print(f"  independent planned: {len(mine)} | pipeline planned: {len(theirs)}")
    print(f"  only in independent: {sorted(mine - theirs)[:5]}")
    print(f"  only in pipeline:    {sorted(theirs - mine)[:5]}")

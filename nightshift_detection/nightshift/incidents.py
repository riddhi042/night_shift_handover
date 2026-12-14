"""Business rules 4-6: down intervals, cell incidents, site incidents."""
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class CellIncident:
    cell_id: str
    site_id: str
    start: int   # first down slot
    end: int     # exclusive


@dataclass(frozen=True)
class SiteIncident:
    site_id: str
    start: int
    end: int
    cells: tuple
    planned: bool


def cell_incidents(cell_id, site_id, readings, min_slots=3):
    """Return down runs of at least three consecutive known zero-availability slots.

    A missing or empty reading ends a run: we do not assume a cell was down
    when we have no evidence. ``min_slots`` remains overridable for focused
    tests, but the assessment default is three consecutive intervals.
    """
    down = sorted(s for s, r in readings.items() if r.avail_sec == 0)
    runs = []
    for slot in down:
        if runs and slot == runs[-1][1]:
            runs[-1][1] = slot + 1
        else:
            runs.append([slot, slot + 1])
    return [CellIncident(cell_id, site_id, a, b) for a, b in runs if b - a >= min_slots]


def merge_site_incidents(incidents, windows_by_site, merge_touching=False):
    """Merge overlapping incidents per site (chains merge too), then classify.

    Planned only if the whole merged incident is inside ONE window of that site.
    """
    by_site = defaultdict(list)
    for inc in incidents:
        by_site[inc.site_id].append(inc)

    result = []
    for site, items in by_site.items():
        groups = []  # [start, end, cells]
        for inc in sorted(items, key=lambda i: (i.start, i.end)):
            g = groups[-1] if groups else None
            if g and (inc.start < g[1] or (merge_touching and inc.start == g[1])):
                g[1] = max(g[1], inc.end)
                g[2].add(inc.cell_id)
            else:
                groups.append([inc.start, inc.end, {inc.cell_id}])
        for start, end, cells in groups:
            planned = any(w.contains(start, end) for w in windows_by_site.get(site, ()))
            result.append(SiteIncident(site, start, end, tuple(sorted(cells)), planned))
    return sorted(result, key=lambda i: (i.start, i.site_id))


def detect_incidents(series, cell_site, windows_by_site, merge_touching=False):
    found = []
    for cell, readings in series.items():
        found += cell_incidents(cell, cell_site[cell], readings)
    return merge_site_incidents(found, windows_by_site, merge_touching)

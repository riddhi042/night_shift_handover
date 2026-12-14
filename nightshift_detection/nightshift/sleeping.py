"""Sleeping cells: reports available, but carries far less traffic than the
same cell did at the same time of day on day 1."""
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean, median
from typing import Optional

from .models import SLOTS_PER_DAY
from .traffic import traffic_by_slot


@dataclass(frozen=True)
class Config:
    day2_start: int = SLOTS_PER_DAY
    half_window: int = 6        # baseline uses +/- 30 min of time of day
    min_samples: int = 4        # fewer baseline points: do not judge
    min_active_bytes: float = 10_000_000  # below this, night-time zeros are noise
    low_ratio: float = 0.10     # "low" = at most 10% of baseline
    min_low_slots: int = 6      # 30 minutes of observed low intervals
    max_unjudged: int = 3       # e.g. 2 missing readings + the one after them
    peer_low_ratio: float = 0.50


@dataclass(frozen=True)
class Suspect:
    cell_id: str
    site_id: str
    start: int
    end: int                       # exclusive
    low_slots: int
    zero_slots: int
    unjudged_slots: int           # missing, or following a missing reading
    observed_bytes: int
    expected_bytes: float
    ratio: float
    min_baseline_samples: int
    prb_mean: Optional[float]
    prb_baseline: Optional[float]
    peer_ratio: Optional[float]    # median of site neighbours, same slots
    confidence: str                # "high" | "review"
    rrc_mean: Optional[float]
    calls_mean: Optional[float]


def _mean(values):
    known = [v for v in values if v is not None]
    return mean(known) if known else None


def _usable(slot, readings, traffic, windows):
    """A single-interval, available, non-maintenance traffic observation."""
    r, t = readings.get(slot), traffic.get(slot)
    return (r is not None and t is not None and t[1] == 1
            and r.avail_sec is not None and r.avail_sec > 0
            and not any(w.touches_slot(slot) for w in windows))


def baseline(readings, traffic, windows, cfg):
    """{time_of_day: (median_bytes, samples, mean_prb)} from day 1 only,
    so a day-2 fault cannot contaminate its own reference."""
    good = {s for s in range(cfg.day2_start) if _usable(s, readings, traffic, windows)}
    out = {}
    for tod in range(SLOTS_PER_DAY):
        near = [s for s in good
                if min((s - tod) % SLOTS_PER_DAY, (tod - s) % SLOTS_PER_DAY) <= cfg.half_window]
        if len(near) >= cfg.min_samples:
            prb = [readings[s].prb_util for s in near if readings[s].prb_util is not None]
            out[tod] = (median(traffic[s][0] for s in near), len(near),
                        mean(prb) if prb else None)
    return out


def _ratios(readings, traffic, base, windows, cfg):
    """{day2_slot: traffic / baseline} for every slot that can be judged."""
    out = {}
    for slot in readings:
        b = base.get(slot % SLOTS_PER_DAY)
        if (slot >= cfg.day2_start and b and b[0] >= cfg.min_active_bytes
                and _usable(slot, readings, traffic, windows)):
            out[slot] = traffic[slot][0] / b[0]
    return out


def _no_evidence(slot, readings, traffic, base, windows, cfg):
    """True if the slot neither shows nor disproves low traffic: missing, or a
    multi-interval delta whose per-interval average is still low."""
    r, t = readings.get(slot), traffic.get(slot)
    if r is None:
        return True
    b = base.get(slot % SLOTS_PER_DAY)
    return (t is not None and t[1] is not None and t[1] > 1 and b is not None
            and t[0] / t[1] <= cfg.low_ratio * b[0]
            and r.avail_sec is not None and r.avail_sec > 0
            and not any(w.touches_slot(slot) for w in windows))


def _episodes(ratios, bridgeable, cfg):
    """Group low slots. Only no-evidence slots may be bridged; a healthy,
    down, maintenance or quiet-hour reading ends the episode."""
    episodes, cur = [], []
    for slot in sorted(s for s, v in ratios.items() if v <= cfg.low_ratio):
        if cur:
            gap = range(cur[-1] + 1, slot)
            if len(gap) > cfg.max_unjudged or not all(map(bridgeable, gap)):
                episodes.append(cur)
                cur = []
        cur.append(slot)
    if cur:
        episodes.append(cur)
    return [e for e in episodes if len(e) >= cfg.min_low_slots]


def detect_sleeping(series, cell_site, windows_by_site, cfg=Config()):
    traffic, bases, ratios = {}, {}, {}
    site_cells = defaultdict(list)
    for cell, readings in series.items():
        site = cell_site[cell]
        windows = windows_by_site.get(site, ())
        site_cells[site].append(cell)
        traffic[cell] = traffic_by_slot(readings)
        bases[cell] = baseline(readings, traffic[cell], windows, cfg)
        ratios[cell] = _ratios(readings, traffic[cell], bases[cell], windows, cfg)

    suspects = []
    for cell, readings in series.items():
        site, base, t = cell_site[cell], bases[cell], traffic[cell]
        windows = windows_by_site.get(site, ())
        def bridgeable(slot):
            return _no_evidence(slot, readings, t, base, windows, cfg)
        for ep in _episodes(ratios[cell], bridgeable, cfg):
            tods = [s % SLOTS_PER_DAY for s in ep]
            observed = sum(t[s][0] for s in ep)
            expected = sum(base[d][0] for d in tods)
            peers = []
            for other in site_cells[site]:
                values = [ratios[other][s] for s in ep if s in ratios[other]]
                if other != cell and values:
                    peers.append(median(values))
            peer = median(peers) if peers else None
            prb = [readings[s].prb_util for s in ep if readings[s].prb_util is not None]
            prb_base = [base[d][2] for d in tods if base[d][2] is not None]
            suspects.append(Suspect(
                cell, site, ep[0], ep[-1] + 1, len(ep),
                sum(t[s][0] == 0 for s in ep), ep[-1] + 1 - ep[0] - len(ep),
                observed, expected, observed / expected,
                min(base[d][1] for d in tods),
                mean(prb) if prb else None, mean(prb_base) if prb_base else None,
                peer,
                "high" if peer is not None and peer > cfg.peer_low_ratio else "review",
                _mean(readings[s].rrc_conn for s in ep),
                _mean(readings[s].call_attempts for s in ep)))
    return sorted(suspects, key=lambda s: (s.confidence != "high", s.ratio, -s.low_slots))

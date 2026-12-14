"""Shared types. Time is a slot index: 0 = first 5-minute interval of the dataset.

Input contract (your ingestion must guarantee this):
  * duplicates already resolved (highest ingest_seq wins) and lateness rule applied
  * series: {cell_id: {slot: Reading}}; a missing slot is an absent key
  * a timestamp marks the START of its interval (verify against the real data)
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

SLOT = timedelta(minutes=5)
SLOTS_PER_DAY = 288


@dataclass(frozen=True)
class Reading:
    avail_sec: Optional[float]
    dl_bytes_total: Optional[int]
    prb_util: Optional[float] = None
    rrc_conn: Optional[int] = None
    call_attempts: Optional[int] = None


@dataclass(frozen=True)
class Window:
    """Maintenance window in slot units, [start, end). May be fractional."""
    start: float
    end: float

    @classmethod
    def from_datetimes(cls, start: datetime, end: datetime, origin: datetime):
        return cls((start - origin) / SLOT, (end - origin) / SLOT)

    def contains(self, start, end):
        return self.start <= start and end <= self.end

    def touches_slot(self, slot):
        return slot < self.end and slot + 1 > self.start

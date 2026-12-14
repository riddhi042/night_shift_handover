"""Fixes for things observed in the supplied data."""
from datetime import datetime, timedelta

IST = timedelta(hours=5, minutes=30)


def ist_to_utc(text):
    """maintenance.csv 'YYYY-MM-DD HH:MM' (IST) -> naive UTC, like KPI ts."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M") - IST


def prb_percent(raw, vendor):
    """CHARLIE reports a 0-1 fraction; others already report 0-100.
    Decided by vendor, not by value: 0.5 is a valid percentage for others."""
    if raw == "":
        return None
    return float(raw) * (100 if vendor == "CHARLIE" else 1)

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from pipeline import COLUMNS, deduplicate, partition

CELLS = {"A-1": {"site_id": "A", "vendor": "ALPHA", "decommissioned_at": ""}}
ORIGIN = datetime(2026, 12, 7)


def row(seq, ts, total):
    return [str(seq), ts, "A-1", str(total), "10", "1", "1", "300"]


class Pipeline(unittest.TestCase):
    def test_highest_ingest_seq_wins_in_any_order(self):
        ts = "2026-12-07T00:00:00Z"
        series = deduplicate([row(5, ts, 500), row(3, ts, 300)], CELLS, ORIGIN)
        self.assertEqual(series["A-1"][0].dl_bytes_total, 500)

    def test_decommissioned_rows_are_ignored(self):
        cells = {"A-1": dict(CELLS["A-1"], decommissioned_at="2026-12-07T00:05:00Z")}
        rows = [row(1, "2026-12-07T00:00:00Z", 1), row(2, "2026-12-07T00:05:00Z", 2)]
        self.assertEqual(list(deduplicate(rows, cells, ORIGIN)["A-1"]), [0])

    def test_exactly_two_hours_late_is_kept_and_later_is_dropped(self):
        times = ["2026-12-07T03:00:00Z", "2026-12-07T01:00:00Z", "2026-12-07T00:55:00Z"]
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "kpi.csv"
            lines = [",".join(COLUMNS)] + [",".join(row(i, t, i)) for i, t in enumerate(times)]
            src.write_text("\n".join(lines) + "\n")
            _, _, rows, late = partition(src, CELLS, folder)
        self.assertEqual((rows, late), (3, 1))

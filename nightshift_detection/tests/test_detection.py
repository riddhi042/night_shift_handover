import unittest

from nightshift.dictionary_audit import profile
from nightshift.incidents import CellIncident, cell_incidents, merge_site_incidents
from nightshift.models import Reading, Window
from nightshift.sleeping import detect_sleeping
from nightshift.traffic import traffic_by_slot

STEP = 50_000_000


def down(*slots):
    return {s: Reading(0, 0) for s in slots}


def cell(rates=lambda s: STEP, missing=(), avail=lambda s: 300):
    total, out = 0, {}
    for s in range(576):
        total += rates(s)
        if s not in missing:
            out[s] = Reading(avail(s), total, 30.0)
    return out


def run(a, windows=(), b=None):
    series = {"A": a, "B": b or cell()}
    return detect_sleeping(series, {"A": "S", "B": "S"}, {"S": windows})


asleep = lambda s: 0 if 400 <= s < 420 else STEP


class Traffic(unittest.TestCase):
    def test_first_restart_and_gap(self):
        r = {0: Reading(300, 100), 1: Reading(300, 150), 3: Reading(300, 20)}
        self.assertEqual(traffic_by_slot(r), {0: (0, None), 1: (50, 1), 3: (20, 2)})


class Incidents(unittest.TestCase):
    def test_requires_three_consecutive_known_zeros(self):
        # Isolated pairs are no longer incidents under the change request.
        r = down(1, 2, 5, 6, 8, 9, 10)
        r[11] = Reading(None, 0)  # unknown availability ends the run
        self.assertEqual(cell_incidents("A", "S", r), [CellIncident("A", "S", 8, 11)])

    def test_exactly_three_consecutive_zeros_qualifies(self):
        self.assertEqual(cell_incidents("A", "S", down(4, 5, 6)),
                         [CellIncident("A", "S", 4, 7)])

    def test_chain_overlap_merges_and_touching_does_not(self):
        incs = [CellIncident(c, "S", a, b) for c, a, b in
                [("A", 0, 5), ("B", 4, 9), ("C", 8, 12), ("D", 12, 14)]]
        out = merge_site_incidents(incs, {})
        self.assertEqual([(i.start, i.end) for i in out], [(0, 12), (12, 14)])
        self.assertEqual(out[0].cells, ("A", "B", "C"))

    def test_sites_stay_separate(self):
        incs = [CellIncident("A", "S", 0, 3), CellIncident("B", "T", 0, 3)]
        self.assertEqual(len(merge_site_incidents(incs, {})), 2)

    def test_planned_requires_full_containment(self):
        inc = [CellIncident("A", "S", 10, 14)]
        for window, planned in [(Window(10, 14), True), (Window(10, 13.8), False),
                                (Window(11, 20), False)]:
            out = merge_site_incidents(inc, {"S": [window]})
            self.assertEqual(out[0].planned, planned, window)


class Sleeping(unittest.TestCase):
    def test_detects_with_evidence(self):
        (s,) = run(cell(asleep))
        self.assertEqual((s.cell_id, s.start, s.end, s.zero_slots, s.confidence),
                         ("A", 400, 420, 20, "high"))

    def test_zero_that_matches_history_is_ignored(self):
        quiet = lambda s: 0 if s % 288 < 60 else STEP
        self.assertEqual(run(cell(quiet)), [])

    def test_maintenance_and_down_are_excluded(self):
        self.assertEqual(run(cell(asleep), windows=[Window(400, 420)]), [])
        off = lambda s: 0 if 400 <= s < 420 else 300
        self.assertEqual(run(cell(asleep, avail=off)), [])

    def test_missing_slot_is_bridged_but_not_counted(self):
        (s,) = run(cell(asleep, missing={410}))
        # 410 is missing and 411 spans two intervals, so neither is evidence
        self.assertEqual((s.low_slots, s.unjudged_slots), (18, 2))

    def test_traffic_hidden_in_a_gap_ends_the_episode(self):
        busy = lambda s: 0 if 400 <= s < 420 and s != 410 else STEP
        out = run(cell(busy, missing={410}))
        self.assertEqual([(s.start, s.end) for s in out], [(400, 410), (412, 420)])

    def test_site_wide_drop_needs_review(self):
        out = run(cell(asleep), b=cell(asleep))
        self.assertEqual({s.confidence for s in out}, {"review"})


class Audit(unittest.TestCase):
    def test_profile(self):
        s = profile(iter([{"prb": "10.5"}, {"prb": ""}, {"prb": "99"}]))["prb"]
        self.assertEqual((s["empty"], s["min"], s["max"], s["non_integer"]), (1, 10.5, 99, 1))


if __name__ == "__main__":
    unittest.main()

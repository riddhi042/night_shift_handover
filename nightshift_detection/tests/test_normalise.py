import unittest
from datetime import datetime

from nightshift.normalise import ist_to_utc, prb_percent


class Normalise(unittest.TestCase):
    def test_ist_crosses_midnight(self):
        self.assertEqual(ist_to_utc("2026-12-08 01:00"), datetime(2026, 12, 7, 19, 30))

    def test_prb_scale_is_per_vendor(self):
        self.assertAlmostEqual(prb_percent("0.1079", "CHARLIE"), 10.79)
        self.assertEqual(prb_percent("0.5", "ALPHA"), 0.5)
        self.assertIsNone(prb_percent("", "BRAVO"))

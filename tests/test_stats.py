import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from solar_v2_stats import Stats, TZ

class StatsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'stats.db'
        self.t = datetime(2026,11,28,12,tzinfo=TZ).timestamp()
        self.p = dict(energy_counter_raw=2584,battery_current=10,battery_power_w=140,battery_voltage=14)
        self.s = Stats(self.path)
    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()
    def test_persistence_and_reset(self):
        self.s.update(self.p,self.t)
        self.p['energy_counter_raw'] += 1
        self.s.update(self.p,self.t+10)
        self.s.close()
        self.s = Stats(self.path)
        self.assertEqual(self.s.values(self.t+11)['daily_energy_kwh'],.1)
        self.assertAlmostEqual(self.s.values(self.t+11)['daily_charge_wh'],.39,places=2)
        self.p['energy_counter_raw'] = 0
        self.s.update(self.p,self.t+20)
        self.assertEqual(self.s.values(self.t+21)['daily_energy_kwh'],.1)
    def test_rollover(self):
        self.p['energy_counter_raw'] = 65535
        self.s.update(self.p,self.t)
        self.p['energy_counter_raw'] = 0
        self.s.update(self.p,self.t+10)
        self.assertEqual(self.s.values(self.t+10)['daily_energy_kwh'],.1)
    def test_midnight(self):
        t = datetime(2026,11,28,23,59,55,tzinfo=TZ).timestamp()
        self.s.update(self.p,t)
        self.s.update(self.p,t+10)
        self.assertEqual(self.s.values(t+10)['daily_energy_kwh'],0)
        self.assertEqual(self.s.values(t+10)['daily_stats_partial'],0)
        self.assertEqual(self.s.values(t+10)['yesterday_stats_partial'],1)
if __name__ == '__main__':
    unittest.main()

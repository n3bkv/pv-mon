#!/usr/bin/env python3
import unittest, tempfile, zipfile, time
from pathlib import Path
from datetime import datetime
from solar_rs485_mqtt import Parser, decode, Stats, TZ, replay
CAP=Path(__file__).with_name('replay_capture.zip')
class Tests(unittest.TestCase):
 def test_replay(self): replay(CAP)
 def frame(self):
  with zipfile.ZipFile(CAP) as z:
   raw=z.read(next(x for x in z.namelist() if x.endswith('/raw.bin')))
  return next(Parser().feed(raw))
 def test_resync(self):
  f=self.frame(); bad=bytearray(f);bad[11]^=1
  p=Parser(); self.assertEqual(list(p.feed(b'junk'+bad+f[:9])),[]);self.assertEqual(list(p.feed(f[9:])),[f]);self.assertGreater(p.c['checksum_errors'],0)
 def test_stats(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'test.db'; t=datetime(2026,11,28,12,tzinfo=TZ).timestamp(); p=decode(self.frame()); p.update(energy_counter_raw=2584,battery_current=10,battery_power_w=140)
   s=Stats(path);s.update(p,t);p['energy_counter_raw']+=1;s.update(p,t+10);s.close()
   s=Stats(path);self.assertEqual(s.values(t+11)['daily_energy_kwh'],.1);self.assertEqual(s.values(t+11)['daily_stats_partial'],1);self.assertAlmostEqual(s.values(t+11)['daily_charge_wh'],.39,places=2)
   p['energy_counter_raw']+=1;s.update(p,t+20);self.assertEqual(s.values(t+21)['daily_energy_kwh'],.2)
   p['energy_counter_raw']=0;s.update(p,t+30);self.assertEqual(s.values(t+31)['daily_energy_kwh'],.2)
   s.close()
 def test_rollover(self):
  with tempfile.TemporaryDirectory() as tmp:
   s=Stats(Path(tmp)/'test.db');t=datetime(2026,11,28,12,tzinfo=TZ).timestamp();p=decode(self.frame());p['energy_counter_raw']=65535;s.update(p,t);p['energy_counter_raw']=0;s.update(p,t+10);self.assertEqual(s.values(t+10)['daily_energy_kwh'],.1);s.close()
 def test_midnight(self):
  with tempfile.TemporaryDirectory() as tmp:
   s=Stats(Path(tmp)/'test.db');t=datetime(2026,11,28,23,59,55,tzinfo=TZ).timestamp();p=decode(self.frame());s.update(p,t);s.update(p,t+10);r=s.values(t+10);self.assertEqual(r['daily_energy_kwh'],0);self.assertEqual(r['daily_stats_partial'],0);self.assertEqual(r['yesterday_stats_partial'],1);s.close()
if __name__=='__main__': unittest.main(verbosity=2)

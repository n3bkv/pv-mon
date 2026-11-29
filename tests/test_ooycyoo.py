import unittest
from drivers.ooycyoo import Parser, decode

EMPTY = bytes.fromhex('550092006b007e00180000000000000000000000000000000000000000000093')
IDLE = bytes.fromhex('550092006b007e01180000000700000084006e00010000000001c201000a1874')
CHARGING = bytes.fromhex('550092006b007e01180000012400340085005000000000000001c200000a18a7')

class DecoderTests(unittest.TestCase):
    def test_idle(self):
        p = decode(IDLE)
        self.assertEqual((p['pv_voltage'], p['battery_current'], p['battery_voltage']), (0.7, 0, 13.2))
        self.assertEqual(p['charging_stage'], 'idle')
        self.assertEqual(p['charging_active'], 0)
        self.assertEqual(p['controller_night_flag'], 1)

    def test_charging(self):
        p = decode(CHARGING)
        self.assertEqual((p['pv_voltage'], p['battery_current'], p['battery_voltage']), (29.2, 5.2, 13.3))
        self.assertEqual(p['charging_active'], 1)
        self.assertEqual(p['controller_night_flag'], 0)
        self.assertEqual(p['cumulative_energy_kwh'], 258.4)
        self.assertEqual(p['energy_total_kwh'], 45.0)
        self.assertEqual(p['pv_estimates_valid'], 0)

    def test_empty_and_repeated(self):
        p = Parser()
        self.assertEqual(list(p.feed(EMPTY + IDLE + IDLE)), [IDLE, IDLE])
        self.assertEqual(p.c['frames_valid'], 3)
        self.assertEqual(p.c['empty_frames'], 1)
        self.assertIsNone(decode(EMPTY))

    def test_resync(self):
        p = Parser()
        bad = bytearray(CHARGING)
        bad[11] ^= 1
        self.assertIsNone(decode(bad))
        self.assertEqual(list(p.feed(b'junk' + bad + IDLE[:9])), [])
        self.assertEqual(list(p.feed(IDLE[9:])), [IDLE])
        self.assertGreater(p.c['checksum_errors'], 0)

    def test_sunset(self):
        p = Parser()
        decoded = [decode(f) for f in p.feed(CHARGING + IDLE)]
        self.assertGreater(decoded[0]['battery_power_w'], 0)
        self.assertEqual(decoded[1]['battery_power_w'], 0)
        self.assertEqual(decoded[1]['pv_voltage'], 0.7)

if __name__ == '__main__':
    unittest.main()

"""Passive 32-byte OOYCYOO decoder, based on the deployed SC2 v2 parser."""
from collections import Counter

def word(f, i):
    return int.from_bytes(f[i:i+2], 'big')

class Parser:
    def __init__(self):
        self.buf = bytearray()
        self.c = Counter()

    def feed(self, b):
        self.buf.extend(b)
        while len(self.buf) >= 32:
            f = bytes(self.buf[:32])
            if f[0] != 0x55 or f[8] != 0x18:
                self.c['discarded_bytes'] += 1
                del self.buf[0]
                continue
            if sum(f[1:31]) & 255 != f[31]:
                self.c['checksum_errors'] += 1
                self.c['discarded_bytes'] += 1
                del self.buf[0]
                continue
            del self.buf[:32]
            self.c['frames_valid'] += 1
            if f[7] == 0 and not any(f[9:31]):
                self.c['empty_frames'] += 1
                continue
            if f[7] != 1 or not any(f[9:31]):
                self.c['unknown_frames'] += 1
                continue
            self.c['live_frames'] += 1
            yield f

def decode(f):
    # Validate even when called outside Parser.feed().
    if (len(f) != 32 or f[0] != 0x55 or f[8] != 0x18 or
            f[7] != 1 or not any(f[9:31]) or
            sum(f[1:31]) & 255 != f[31]):
        return None
    pv, amps, bat = [word(f, i)/10 for i in (11, 13, 15)]
    temp = int.from_bytes(f[17:19], 'big', signed=True)/10
    if not (0 <= pv <= 150 and 0 <= amps <= 100 and 8 <= bat <= 18 and -40 <= temp <= 100):
        return None
    t = f[8:]
    p = dict(system_voltage=12, battery_type='lifepo4', pv_voltage=pv,
             battery_current=amps, battery_voltage=bat, temperature_c=temp,
             battery_power_w=round(bat*amps, 2), temperature_f=round(temp*1.8+32, 2),
             energy_counter_raw=word(f, 29), fixed_parameter=word(f, 25),
             config_voltage_1=word(f, 1)/10, config_voltage_2=word(f, 3)/10,
             config_voltage_3=word(f, 5)/10, day_night_flag_1=f[20],
             day_night_flag_2=f[27], operating_state=f[22],
             frame_raw_hex=t.hex(), frame_full_hex=f.hex())
    for i in (1, 2, 11, 12, 13, 14, 15, 16, 19, 20, 21, 22, 23):
        p[f'raw_b{i}'] = t[i]
        p[f'raw_b{i}_hex'] = f'{t[i]:02x}'
    p['cumulative_energy_kwh'] = p['candidate_energy_kwh'] = p['energy_counter_raw']/10
    p['energy_total_kwh'] = p['legacy_energy_total_kwh'] = p['fixed_parameter']/10
    p['solar_active'] = int(pv > 1)
    p['controller_night_flag'] = f[20] if f[20] == f[27] and f[20] in (0, 1) else None
    p['controller_status_flag_2'] = f[27]
    p['charging_active'] = int(amps >= .1)
    p['charging_stage'] = 'idle' if amps < .1 else ('bulk' if bat < 14.2 else ('absorption' if amps > 1 else 'float'))
    p['charging_stage_inferred'] = 1
    # Legacy estimates only, not measurements of PV input or efficiency.
    p['pv_power_est_w'] = round(pv*amps, 2)
    p['solar_efficiency_pct'] = round(bat/pv*100, 1) if pv > 0 and amps > 0 else 0
    p['pv_estimates_valid'] = 0
    return p

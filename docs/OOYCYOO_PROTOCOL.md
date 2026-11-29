# OOYCYOO protocol observations

Passive 9600 baud, 8N1, observed on a 12 V LiFePO4 installation with LCD attached.
32-byte frame; zero-based offsets; multibyte words big-endian.

| Offset | Interpretation |
|---|---|
| 0 | 0x55 frame marker |
| 1–6 | Three provisional configuration voltage words /10 |
| 7 | Selector: 0 empty, 1 live candidate |
| 8 | 0x18 internal marker (old 24-byte parser started here) |
| 11–12 | PV voltage /10 V |
| 13–14 | Battery-side charging current /10 A |
| 15–16 | Battery voltage /10 V |
| 17–18 | Temperature, signed /10 °C; negative values unverified |
| 20, 27 | Correlated flags; 1/1 idle and 0/0 charging in captures |
| 22 | Unresolved operating state |
| 25–26 | Unknown fixed parameter, 450 observed; legacy energy field |
| 29–30 | Counter, inferred 0.1 kWh per tick |
| 31 | Checksum: sum(frame[1:31]) & 0xff |

An empty frame has selector 0 and zero payload bytes 9–30. It is not a
zero-valued telemetry sample. Valid nighttime telemetry must be published.
Other controller versions are not verified. The battery SOC and charging stage
are estimates. PV input power and efficiency cannot be established without PV
input current. Do not send commands to the bus.

The included anonymized fixture archive preserves the raw bytes of 17 captures
without filenames, timestamps or discovery metadata. Original replay: 2,020
valid frames, 1,011 empty and 1,009 live; zero checksum failures or trailing bytes.

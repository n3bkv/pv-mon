# OOYCYOO LCD RS485 protocol (v2)

This is an independently reverse-engineered, passive read-only decoder for the observed 12 V LiFePO4 installation. Other controller models and firmware revisions are not yet verified.

## Framing

Serial: 9600 baud, 8N1. The observed complete frame is 32 bytes, beginning with 0x55 and containing 0x18 at zero-based offset 8. The legacy 24-byte decoder began at that internal marker. The final byte is the additive checksum: `sum(frame[1:31]) & 0xff == frame[31]`. Do not use a fixed checksum seed unless deriving it from the actual prefix.

Selector at offset 7: 0 with all bytes 9 through 30 zero is an empty frame; 1 with nonzero telemetry is a live candidate. Other combinations are unknown. Consume only complete checksum-valid frames; resynchronize one byte at a time on invalid candidates. An empty frame is not a zero-valued telemetry record.

## Working field map

All words are big-endian, offsets zero-based.

| Offset | Interpretation | Confidence |
| --- | --- | --- |
| 0 | 0x55 frame marker | Observed |
| 1–2, 3–4, 5–6 | Three configuration voltage candidates, /10 | Provisional semantics |
| 7 | Frame selector | Observed |
| 8 | 0x18 internal marker | Observed |
| 11–12 | PV voltage, /10 V | Capture-supported |
| 13–14 | Battery-side charging current, /10 A | Capture-supported |
| 15–16 | Battery voltage, /10 V | Capture-supported |
| 17–18 | Temperature, signed /10 °C | Positive values supported; negative unverified |
| 20, 27 | Correlated day/night flags | Inferred; 1 idle/night, 0 charging/day in sample set |
| 22 | Operating-state candidate | Unknown semantics |
| 25–26 | Fixed parameter (450 observed) | Unknown semantics; legacy energy field |
| 29–30 | Cumulative counter, /10 kWh working interpretation | Inferred from increments, not guaranteed lifetime energy |
| 31 | Additive checksum | Capture-validated |

All other bytes remain unresolved. Do not infer actual controller charging stages or PV input current from these fields.

## Validation evidence

The November 28, 2026 SC2 deployment package was replayed offline: 17 captures, 2,020 valid frames, 1,011 empty and 1,009 live, no discarded/trailing bytes or checksum failures. Counter range 258.4–259.4 kWh under the working scale. Flags (1,1): 198; (0,0): 811. This is evidence for this installation, not a guarantee across hardware variants.

Representative captured frames without timestamps or host metadata:

- Empty: `550092006b007e00180000000000000000000000000000000000000000000093`
- Idle: `550092006b007e01180000000700000084006e00010000000001c201000a1874` (0.7 V PV, 0 A, 13.2 V battery, 11 °C)
- Charging: `550092006b007e01180000012400340085005000000000000001c200000a18a7` (29.2 V PV, 5.2 A, 13.3 V battery, 8 °C)

Both live examples have counter 2584 and fixed parameter 450. Valid idle data must never be replaced by a previous charging sample. Separate serial freshness, MQTT service availability and charging state.

## Limits

SOC and charging stage are estimates. Battery voltage times charging current is battery-side power, not measured PV input power. The old PV power and efficiency estimates are not physically validated. Counter rollover, resets and missing intervals need explicit handling. Never transmit commands to the controller from the monitor.

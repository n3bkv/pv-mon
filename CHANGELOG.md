# Changelog

## 2.0.0

- Decode complete 32-byte OOYCYOO frames using additive checksum validation.
- Distinguish empty frames, genuine zero-current readings and stale data.
- Persist daily energy, Ah, Wh and voltage extrema in SQLite.
- Retain legacy MQTT fields with explicit caveats on inferred measurements.
- Include portable read-only Node-RED demo with day, night, stale and live modes.
- Add integrated Wh, charge Ah, peak power and frame integrity diagnostics.
- Keep simulation and live chart series and sampling clocks separate.
- Include anonymized raw capture fixtures and offline regression tests.

The original deployment and Mac demo were tested on live hardware. The final
ZIP was tested offline after the dashboard enhancements. See TEST_RESULTS.txt.

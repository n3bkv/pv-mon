# PV-Mon v2.0.0 | OOYCYOO RS485 monitoring

Standalone, read-only monitoring and evaluation of the OOYCYOO 32-byte RS485 protocol and a classic Node-RED demo dashboard. No Grafana, InfluxDB or global Node-RED changes. The default source is simulated telemetry. No controller hardware or MQTT broker is required for simulation.

![Mac-tested demo, before the additional energy and diagnostic readouts](docs/dashboard-live.png)

See [protocol documentation](docs/OOYCYOO_PROTOCOL.md) and [changelog](CHANGELOG.md).

## 1. Start on macOS

Install Node.js 22 LTS (with npm) if not already available. Python 3.9+ is needed only for the offline capture tests and optional serial bridge. Extract the archive and run from Terminal:

```sh
cd ~/Downloads/PV-Mon-v2.0.0
bash start-demo.sh
```

The first launch installs Node-RED and the classic Dashboard package locally using npm (internet access required). It listens only on localhost, port 1885 by default. Keep the Terminal open.

- Dashboard: http://127.0.0.1:1885/ui/
- Flow editor: http://127.0.0.1:1885/
- Stop: Ctrl-C

If port 1885 is in use: `PV_MON_PORT=1886 bash start-demo.sh`.

The launcher preserves the isolated `.demo-node-red/flows.json` on subsequent launches. To restore the supplied demo, stop Node-RED, back up that file and copy `node-red-solar.json` over it. Your usual `~/.node-red` is not modified.

## 2. Test the dashboard

The data source selector offers four modes:

- Simulate day: realistic nonzero charging current, voltage and battery-side power.
- Simulate night: 0.7 V PV, 0 A charging current, 13.2 V battery and fresh telemetry.
- Simulate stale: unavailable live text values, stale warning and no new chart points. Classic gauges retain their last valid values, explicitly indicated by the warning.
- Live MQTT: uses aggregate JSON from a v2 bridge. It rejects stale or malformed payloads.

The six gauges, numeric readouts and rolling charts mirror the original dashboard's scope. The final version adds integrated Wh, charge Ah, peak power and frame diagnostics. Simulation and live chart series are named separately. Charts are session-local and are not a historical database. Simulation samples chart approximately every five seconds; live samples chart at most once per minute. Data age is derived from the original bridge timestamp, not from the receipt time of a retained MQTT message.

## 3. Run offline regression tests

```sh
bash test-demo.sh
```

These tests do not install packages or connect to hardware. The capture replay tests exercise 17 original recordings (2,020 valid frames), resynchronization, energy persistence, counter rollover and midnight rollover. The JavaScript tests exercise the flow's function logic and node references.

## 4. Optional: use the live Raspberry Pi bridge

In the isolated Node-RED editor, open the Optional live aggregate MQTT input. Edit its broker configuration to point to your existing MQTT broker, and set the topic to the running v2 bridge's aggregate topic (default in this demo: `solar/controller2`). Enter credentials in Node-RED if required. Deploy, then select Live MQTT on the dashboard. The demo subscribes only and publishes no MQTT messages. It may show a disconnected MQTT node in simulation mode if no local broker is running; this does not affect simulation.

## 5. Optional: direct USB-RS485 on the Mac

Only if a compatible controller/LCD bus is already safely wired for passive reading, stop any other reader and identify the Mac serial adapter with `ls /dev/cu.*`. Do not write to the controller. Install bridge dependencies in a local virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
SOLAR_SERIAL_PORT=/dev/cu.usbserial-REPLACE \
SOLAR_MQTT_HOST=localhost \
SOLAR_TOPIC=solar/controller2 \
SOLAR_STATE_DIR="$PWD/.bridge-state" \
python solar_rs485_mqtt.py
```

A running MQTT broker is required for direct serial mode. The supplied bridge is based on the deployed SC2 implementation with portable environment defaults. It is not identical to the refactored GitHub development branch. It targets the tested 12 V LiFePO4 controller. Do not replace a production installation with this demo. Cumulative energy scale and charging stages remain inferred; SOC is estimated from voltage.

## 6. Import into an existing Node-RED instance (alternative)

Install `node-red-dashboard` 3.6.6 using Manage palette. Import `node-red-solar.json` via Menu > Import, configure the MQTT input as needed and deploy. The file is a JSON array, not a Grafana dashboard. Prefer the isolated launcher for testing so you avoid duplicate flow IDs in existing installations.

## Validation and limitations

Python capture tests and standalone Node.js function tests passed during packaging. The previous demo was successfully launched on macOS and verified against live MQTT. The enhanced final ZIP was tested offline; its browser rendering and Raspberry Pi installation have not been retested. The capture archive contains only raw frame bytes with generic filenames; original timestamps and discovery metadata are excluded. This ZIP is a standalone release asset; creating it does not merge or tag the GitHub repository.

## 7. Raspberry Pi deployment

See [Raspberry Pi installation and rollback](docs/RASPBERRY_PI.md). Set `SOLAR_TIMEZONE` to your local IANA timezone before creating the database (default UTC). Optional MQTT username/password environment variables are supported. Keep credentials outside version control.

MIT license. Original PV monitoring project copyright (c) 2022 ma-ha.

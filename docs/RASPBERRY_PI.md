# Raspberry Pi deployment and rollback

The bridge reads a compatible LCD RS485 bus passively, at 9600 baud. Verify the
controller and cable pinout before attaching a suitable adapter. Do not connect
power pins or transmit to the controller. Use the same unprivileged account as
an existing installation. These instructions do not automatically modify systemd.

## New installation

Install Python 3, venv and an MQTT broker (or use an existing broker). Extract
this ZIP in your home directory, then:

```sh
cd ~/PV-Mon-v2.0.0
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python solar_protocol_test.py
export SOLAR_SERIAL_PORT=/dev/ttyUSB0
export SOLAR_MQTT_HOST=localhost
export SOLAR_TOPIC=solar/controller2
export SOLAR_TIMEZONE=UTC # replace with your local timezone
export SOLAR_STATE_DIR="$HOME/solar_v2_release"
python solar_rs485_mqtt.py
```

The service account must have serial-device access, typically via dialout.
Stop with Ctrl-C. For automatic startup, create a systemd service using the
absolute virtualenv Python and script paths, an unprivileged User, and these
same environment settings. Use an EnvironmentFile with mode 600 for credentials.
See the repository for legacy installation history.

## Existing installation

Back up the old executable, service configuration, environment, and SQLite
state (stop the service before copying the database). Record the output of
`systemctl cat solar-rs485.service`. Disable any scheduled serial discovery or
restart tasks before testing. Never run two readers on the same serial port.
Stop the old service before running the above commands. Use a separate state
folder and test MQTT topic to avoid mixing historical statistics or replacing
production retained messages. Verify live daytime and nighttime readings first.
If adopting the new bridge permanently, update the existing service ExecStart
and environment to the new absolute paths, then daemon-reload and restart.

## Rollback

Stop the new bridge. Restore the backed-up service definition/environment and
old executable and state if changed. Run `sudo systemctl daemon-reload` and
`sudo systemctl start solar-rs485.service`. Confirm fresh MQTT telemetry.
Do not overwrite a running database. The new test directory can remain separate.

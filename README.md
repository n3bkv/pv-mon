# PV-Mon: OOYCYOO RS485 to MQTT bridge

**v2 development preview** | Python 3.9+ | Raspberry Pi/Linux | MIT

Passive monitoring of the LCD/controller RS485 bus. No serial writes. The 32-byte parser replaces the previous 24-byte assumption and validates every frame. Tested original installation: 12 V LiFePO4 only. Other system voltages and battery chemistries are not yet validated.

- Distinguishes empty frames from actual nighttime telemetry.
- Publishes aggregate JSON, legacy leaf topics, availability and freshness.
- Tracks daily counter increments, charge Ah/Wh, peak power and voltage extrema in SQLite.
- Retains raw captures for seven calendar days when enabled.
- Recovers from serial and MQTT disconnections.

See [protocol documentation](docs/OOYCYOO_PROTOCOL.md) for offsets, observed examples and unresolved fields.

## Hardware

The matching OOYCYOO LCD display must be connected to generate the observed traffic. Passively tap the RS485 pair in parallel using an appropriate USB-RS485 adapter. In the tested cable the green wire was A and blue was B; verify the pinout on your particular cable before connecting. Do not connect power pins to the adapter or insert the adapter in series. Use appropriate isolation and avoid adding bus termination unnecessarily. Never transmit commands.

## Installation

```bash
git clone https://github.com/n3bkv/pv-mon.git
cd pv-mon
git switch feature/ooycyoo-v2
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Ensure the service user has permission to read the serial device (typically via dialout). Configure the environment before running:

```bash
export SOLAR_SERIAL_PORT=/dev/ttyUSB0
export SOLAR_MQTT_HOST=localhost
export SOLAR_TOPIC=solar/controller
export SOLAR_TIMEZONE=UTC
export SOLAR_STATE_DIR="$HOME/solar_v2"
python solar_rs485_mqtt.py
```

Optional variables: SOLAR_MQTT_PORT (1883), SOLAR_MQTT_CLIENT_ID (unique per instance), SOLAR_MQTT_USERNAME, SOLAR_MQTT_PASSWORD, SOLAR_AGG_SECONDS (5), SOLAR_LEAF_SECONDS (15), SOLAR_CAPTURE (1; set 0 to disable raw capture). MQTT is plain TCP; use a trusted network. Do not commit credentials. Set a local IANA timezone before starting a new stats database.

## Migration

Back up the existing bridge, service configuration and database. Stop the previous serial reader and any capture/restart jobs before testing. Deploy the whole checkout, not just the root script, because it imports the new driver and statistics module. Preserve the existing MQTT topic by setting SOLAR_TOPIC explicitly. For existing systemd deployments, point ExecStart to the Python interpreter and absolute path of the new checkout. Run as the existing unprivileged service user. Do not run the legacy and v2 bridges against the same serial port or MQTT topic simultaneously. Retain the previous checkout for rollback.

## MQTT compatibility

Aggregate JSON is retained at the configured base topic; individual scalar leaves update only when data is fresh. Check data_fresh and last_valid_frame_ts before consuming retained data. availability indicates MQTT bridge connectivity, not serial health. status active means fresh telemetry even at night; charging_active is the charging indication. Stale aggregates explicitly indicate data_fresh=0; historical leaves can remain retained.

energy_total_kwh preserves the old fixed-field interpretation for compatibility. cumulative_energy_kwh is the inferred hardware counter; daily_energy_kwh is persisted counter increments, not a lifetime meter. Daily and rolling partial flags indicate incomplete coverage. SOC and charging stage are estimates. battery_power_w is battery-side charging power. Legacy PV power and efficiency estimates are explicitly invalid as physical measurements (pv_estimates_valid=0). No PV input current is available.

The existing node-red-solar.json is a legacy dashboard. Updated portable dashboards and the installer are pending review; do not import Grafana JSON into Node-RED.

## Validation status

The original SC2 v2 deployment package passed offline replay of 17 captures (2,020 frames) and five statistics/parser regression tests. This branch ports that implementation and adds representative-frame tests. The refactored branch requires its own live and CI validation before stable release.

## License and credits

MIT. Based on the upstream PV monitoring project and community reverse engineering of OOYCYOO controllers.

---

# Monitor Photovoltaic (PV) System with LiFePO4 Batteries

Measure:
1. LiFePo4 cell and block voltage
2. Current and voltage from solar panel strings
3. 230 V output current 
4. 230 V fallback current

![Setup](https://github.com/ma-ha/pv-mon/blob/main/iot-setup.svg) 


Send data via WiFi to local "IoT Server" and make data accessible in InfluxDB.

_STATUS: WIP, partially tested_

LiFePO4 (aka LFP) batteries are known as safe and the voltages may not be dangerous for humans.

**BUT ... WARNING: LFP batteries contain a lot of Energy! Shorts can cause enormous sparks, melt metal and cause fire.**

Check your circuits twice for shorts (soldering problems)! 
Be careful touching the circuit with metal tools (e.g. multimeter tips).
Put the circuit in a safe enclosure!


# Sensor Device

The device measures up to 16 voltages and sends them to the IoT Server. 

Hardware is cheap and simple, based on:
- an ESP8266 "D1 Mini" controller with WIFI
- a CD74HC4067 as 16 channel (or 74HC4051 as 8 channel) multiplexer board
- Pololu D36V6F3 Step-Down Voltage Regulator for 3.3 V supply

The sensor is designed to connect via a "8s JST XH " y-splitter cable between the
battery and the BMS. 
Alternatively connect Pin1 to "minus", Pin2 to the plus of 1st cell, Pin3 to the plus of 2nd cell and so on.

![Sensor PCB](https://github.com/ma-ha/pv-mon/blob/main/sensor16ADC/Sensor-PCB.png) 

## Sensor Firmware

To upload the [firmware](sensor16ADC/bat-mon-firmware/bat-mon-firmware.ino) 
to the "D1 Mini" via the Arduino IDE, you must 
add `http://arduino.esp8266.com/stable/package_esp8266com_index.json` as 
"Additiona Boards Manager URLs" in the "File" > "Settings" menu. 
Then install the newest version in "Tools" > "Board" > "Board Manager" the "esp8266".
For me the "NodeMCU v0.9" board works fine.

Then just 
- connect the D1 Mini via USB 
- double click the [bat-mon-firmware.ino](sensor16ADC/bat-mon-firmware/bat-mon-firmware.ino) 
  to oben it in the Arduino IDE and 
- click the "Upload" button to compile the code and program the module

The sensor will read out the voltages once per minute and send them to the "IoT API Server".

WARNING: If you use the Arduino IDE for NodeMCU, you will overwrite the LUA SDK. 
If you want back the Lua SDK, use the “flasher” to re-install the firmware. 
You can download the flasher from their Github page https://github.com/nodemcu/nodemcu-flasher.

# Server Set Up

The "server" (a PC is ok) need to run an "[IoT API Server](iot-api-server/app.js)", 
where the sensors post readings data and an InfluxDB to store and analyze the data.

To make things as easy, I recommend to run the server and the DB as Docker containers.

## InfluxDB

The Influx DB stores the sensor data as timelines. 
You can query data and show data as graphs on dashboards using your browser.

Prepare a folders for DB, e.g. 

    mkdir ~/influxdb2
    cd ~/influxdb2
    mkdir db
    mkdir config
    export DB_DIR=$PWD

Start InfluxDB docker server:

    docker run -p 8086:8086 -d --restart=always --name influxdb \
      -v $DB_DIR/db:/var/lib/influxdb2 \
      -v $DB_DIR/config:/etc/influxdb2 \
      -e DOCKER_INFLUXDB_INIT_USERNAME=mysuerpadmin \
      -e DOCKER_INFLUXDB_INIT_PASSWORD=mysuerpadminpassord \
      -e DOCKER_INFLUXDB_INIT_ORG=my-org \
      -e DOCKER_INFLUXDB_INIT_BUCKET=pv \
      influxdb:2.1-alpine

Open http://localhost:8086 in your browser and finalize the set up.

Finally create or copy an API token for the API server, via "Data" manu and "API Tokens" tab.

## IoT API Server 

The "[API Server](iot-api-server/app.js)" is a tiny JS app and listens on 8899.

Devices can post JSON data to the endpoint 
`http:/server-ip:8899/<bucket>/<data-type>?key=<api-key>`

JSON data is e.g.:

    { src: 'Bat1_7', fld: 'U', val: 0.06 }

## Start on Console

Put the InfluxDB API key into the two YAML files in the `iot-api-server/config/` dir.

If you modify the `API_KEY`, don't forget to chage that also in the `bat-mon-firmware.ino`.

To start the server on the console for testing, execute:

    cd iot-api-server
    npm install
    export NODE_ENV=DEV
    node app.js

To send some test data execute: `mocha test/testPostApiSvr.js`

## Run as Docker Server

Build and install the IoT API Server:

    cd iot-api-server
    docker build -t mh/iot-api-server . 
    docker rm iot-api-server
    docker run -d -e NODE_ENV=MAIN --link influxdb:influxdb  -p 8899:8899  --name iot-api-server  mh/iot-api-server

To send some test data execute (require `npm install -g mocha` once): 

    export NODE_ENV=DEV
    mocha test/testPostApiSvr.js

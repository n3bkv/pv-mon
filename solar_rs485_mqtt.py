#!/usr/bin/env python3
"""
Solar controller RS485 -> MQTT bridge for a 12V system.

Drop-in refactor with:
- 24-byte RS485 frame parsing
- MQTT JSON + leaf topic publishing
- Charging stage detection
- Daily energy tracking with midnight reset
- Solar efficiency estimate
- Daily min/max battery voltage tracking
- RS485 idle/night detection when no valid frames arrive for 30 seconds
- MQTT status topic: active / idle
- Raw-byte MQTT publishing for unknown fields
- frame_raw_hex MQTT publishing
- Daily NDJSON capture file for reverse engineering
- Logs ONLY newly discovered frame types to keep capture files small
- Last-good-value hold
- Delta-based bad-frame rejection
- Optional suppression of zero-current idle publishes

Assumed frame layout from captured data:
- bytes 3-4   = PV voltage * 10
- bytes 5-6   = battery current * 10
- bytes 7-8   = battery voltage * 10
- bytes 9-10  = temperature C * 10
- bytes 17-18 = energy total kWh * 10

MQTT topics published under:
  solar/controller2
  solar/controller2/<field>
"""

import json
import os
import signal
import sys
import time
from datetime import datetime
from typing import Optional

import paho.mqtt.client as mqtt
import serial


# ----------------------------
# User settings
# ----------------------------
SERIAL_PORT = "/dev/ttyUSB0"
BAUD = 9600
SERIAL_TIMEOUT = 0.2

MQTT_HOST = "Enter MQTT Host IP"
MQTT_PORT = 1883
MQTT_TOPIC = "solar/controller"
MQTT_RETAIN = True
MQTT_KEEPALIVE = 60

SYSTEM_VOLTAGE = 12
BATTERY_TYPE = "lifepo4"   # lead_acid, flooded, agm, gel, lifepo4
ENABLE_FILE_LOGGING = False
SAMPLES_TO_AVERAGE = 6
MAX_BUFFER = 256
NO_FRAME_TIMEOUT_SECONDS = 30

# Optional: if you know panel nameplate watts, set it here.
PANEL_RATED_WATTS = None

# Reverse engineering capture
LOG_DIR = "/home/pi/solar_logs"
LOG_IDLE_FRAMES = True
LOG_DECODED_PUBLISHES = True
SEEN_FRAME_SIGNATURES = set()

# New protections / behavior
ENABLE_LAST_GOOD_HOLD = True
ENABLE_DELTA_REJECTION = True
SUPPRESS_ZERO_CURRENT_IDLE_PUBLISHES = True

# Delta rejection thresholds between publishes
MAX_BATTERY_VOLTAGE_DELTA = 0.50     # volts
MAX_TEMPERATURE_DELTA_C = 5.0        # deg C
MAX_PV_VOLTAGE_DROP = 15.0           # volts
MAX_PV_VOLTAGE_RISE = 20.0           # volts
MAX_BATTERY_CURRENT_DELTA = 20.0     # amps

# To avoid holding forever after sunset, allow idle replacements after this long
IDLE_HOLD_MAX_SECONDS = 1800  # 30 minutes


# ----------------------------
# Runtime state
# ----------------------------
running = True
mqtt_connected = False


def handle_exit(signum, frame):
    global running
    running = False


signal.signal(signal.SIGINT, handle_exit)
signal.signal(signal.SIGTERM, handle_exit)


# ----------------------------
# Helpers
# ----------------------------
def log(msg: str) -> None:
    print(msg, flush=True)


def u16(msb: int, lsb: int) -> int:
    return (msb << 8) | lsb


def ensure_log_dir() -> None:
    os.makedirs(LOG_DIR, exist_ok=True)


def current_capture_path() -> str:
    ensure_log_dir()
    return os.path.join(
        LOG_DIR,
        f"solar_protocol_capture_{datetime.now().date().isoformat()}.ndjson"
    )


def append_capture_record(record: dict) -> None:
    if not ENABLE_FILE_LOGGING:
        return
    path = current_capture_path()
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, separators=(",", ":")) + "\n")

def frame_to_hex(frame: bytes) -> str:
    return frame.hex()


def byte_hex(value: int) -> str:
    return f"{value:02x}"


def battery_pct_12v(voltage: float, battery_type: str = "lifepo4") -> int:
    bt = battery_type.lower()

    if bt in ("lead_acid", "flooded"):
        if voltage >= 12.73:
            return 100
        elif voltage >= 12.62:
            return 90
        elif voltage >= 12.50:
            return 80
        elif voltage >= 12.37:
            return 70
        elif voltage >= 12.24:
            return 60
        elif voltage >= 12.10:
            return 50
        elif voltage >= 11.96:
            return 40
        elif voltage >= 11.81:
            return 30
        elif voltage >= 11.66:
            return 20
        elif voltage >= 11.51:
            return 10
        return 0

    if bt == "agm":
        if voltage >= 12.80:
            return 100
        elif voltage >= 12.70:
            return 90
        elif voltage >= 12.60:
            return 80
        elif voltage >= 12.50:
            return 70
        elif voltage >= 12.40:
            return 60
        elif voltage >= 12.30:
            return 50
        elif voltage >= 12.20:
            return 40
        elif voltage >= 12.10:
            return 30
        elif voltage >= 12.00:
            return 20
        elif voltage >= 11.90:
            return 10
        return 0

    if bt == "gel":
        if voltage >= 12.85:
            return 100
        elif voltage >= 12.75:
            return 90
        elif voltage >= 12.65:
            return 80
        elif voltage >= 12.55:
            return 70
        elif voltage >= 12.45:
            return 60
        elif voltage >= 12.35:
            return 50
        elif voltage >= 12.25:
            return 40
        elif voltage >= 12.15:
            return 30
        elif voltage >= 12.05:
            return 20
        elif voltage >= 11.95:
            return 10
        return 0

    if bt == "lifepo4":
        if voltage >= 13.40:
            return 100
        elif voltage >= 13.30:
            return 95
        elif voltage >= 13.20:
            return 90
        elif voltage >= 13.10:
            return 80
        elif voltage >= 13.00:
            return 70
        elif voltage >= 12.95:
            return 60
        elif voltage >= 12.90:
            return 50
        elif voltage >= 12.85:
            return 40
        elif voltage >= 12.80:
            return 30
        elif voltage >= 12.50:
            return 20
        elif voltage >= 12.00:
            return 10
        return 0

    return battery_pct_12v(voltage, "lifepo4")


def detect_charging_stage(
    battery_voltage: float,
    battery_current: float,
    pv_voltage: float,
    battery_type: str
) -> str:
    bt = battery_type.lower()

    if pv_voltage < 1.0 or battery_current < 0.1:
        return "idle"

    if bt == "lifepo4":
        if battery_voltage >= 14.2:
            if battery_current > 1.0:
                return "absorption"
            return "float"
        return "bulk"

    if battery_voltage >= 14.2:
        if battery_current > 1.0:
            return "absorption"
        return "float"

    return "bulk"


def is_idle_frame(frame: bytes) -> bool:
    return frame[0] == 0x18 and all(b == 0x00 for b in frame[1:23])


def extract_unknown_fields(frame: bytes) -> dict:
    return {
        "raw_b1": frame[1],
        "raw_b2": frame[2],
        "raw_b11": frame[11],
        "raw_b12": frame[12],
        "raw_b13": frame[13],
        "raw_b14": frame[14],
        "raw_b15": frame[15],
        "raw_b16": frame[16],
        "raw_b19": frame[19],
        "raw_b20": frame[20],
        "raw_b21": frame[21],
        "raw_b22": frame[22],
        "raw_b23": frame[23],

        "raw_b1_hex": byte_hex(frame[1]),
        "raw_b2_hex": byte_hex(frame[2]),
        "raw_b11_hex": byte_hex(frame[11]),
        "raw_b12_hex": byte_hex(frame[12]),
        "raw_b13_hex": byte_hex(frame[13]),
        "raw_b14_hex": byte_hex(frame[14]),
        "raw_b15_hex": byte_hex(frame[15]),
        "raw_b16_hex": byte_hex(frame[16]),
        "raw_b19_hex": byte_hex(frame[19]),
        "raw_b20_hex": byte_hex(frame[20]),
        "raw_b21_hex": byte_hex(frame[21]),
        "raw_b22_hex": byte_hex(frame[22]),
        "raw_b23_hex": byte_hex(frame[23]),
    }


def frame_signature(frame: bytes) -> str:
    idle_flag = "idle" if is_idle_frame(frame) else "data"
    sig_bytes = [
        frame[1], frame[2],
        frame[11], frame[12], frame[13], frame[14], frame[15], frame[16],
        frame[19], frame[20], frame[21], frame[22], frame[23],
    ]
    return idle_flag + ":" + "".join(f"{b:02x}" for b in sig_bytes)


def maybe_log_new_frame_type(frame: bytes) -> None:
    if is_idle_frame(frame) and not LOG_IDLE_FRAMES:
        return

    sig = frame_signature(frame)
    if sig in SEEN_FRAME_SIGNATURES:
        return

    SEEN_FRAME_SIGNATURES.add(sig)

    record = {
        "ts": int(time.time()),
        "iso_time": datetime.now().isoformat(),
        "frame_type": "idle" if is_idle_frame(frame) else "candidate",
        "frame_signature": sig,
        "frame_raw_hex": frame_to_hex(frame),
        "bytes": list(frame),
    }

    if not is_idle_frame(frame):
        record["unknown_fields"] = extract_unknown_fields(frame)

    append_capture_record(record)
    log(f"New frame type discovered: {sig}")


def is_plausible(decoded: dict) -> bool:
    return (
        0.0 <= decoded["pv_voltage"] <= 100.0 and
        0.0 <= decoded["battery_current"] <= 120.0 and
        0.0 <= decoded["battery_voltage"] <= 20.0 and
        -20.0 <= decoded["temperature_c"] <= 100.0 and
        0.0 <= decoded["energy_total_kwh"] <= 100000.0
    )


def decode_frame(frame: bytes) -> Optional[dict]:
    if len(frame) != 24:
        return None

    if frame[0] != 0x18:
        return None

    if is_idle_frame(frame):
        return None

    decoded = {
        "pv_voltage": u16(frame[3], frame[4]) / 10.0,
        "battery_current": u16(frame[5], frame[6]) / 10.0,
        "battery_voltage": u16(frame[7], frame[8]) / 10.0,
        "temperature_c": u16(frame[9], frame[10]) / 10.0,
        "energy_total_kwh": u16(frame[17], frame[18]) / 10.0,
    }

    if not is_plausible(decoded):
        return None

    if (
        decoded["pv_voltage"] == 0.0 and
        decoded["battery_current"] == 0.0 and
        decoded["battery_voltage"] == 0.0
    ):
        return None

    decoded.update(extract_unknown_fields(frame))
    decoded["frame_raw_hex"] = frame_to_hex(frame)

    return decoded


def payload_is_idle(payload: dict) -> bool:
    return (
        payload.get("charging_stage") == "idle"
        and float(payload.get("battery_current", 0.0)) == 0.0
    )


def payload_is_reasonable(new_payload: dict, last_payload: Optional[dict]) -> tuple[bool, str]:
    if last_payload is None or not ENABLE_DELTA_REJECTION:
        return True, "no_baseline"

    try:
        dv = abs(float(new_payload["battery_voltage"]) - float(last_payload["battery_voltage"]))
        dt = abs(float(new_payload["temperature_c"]) - float(last_payload["temperature_c"]))
        di = abs(float(new_payload["battery_current"]) - float(last_payload["battery_current"]))
        dpv = float(new_payload["pv_voltage"]) - float(last_payload["pv_voltage"])
        de = float(new_payload["energy_total_kwh"]) - float(last_payload["energy_total_kwh"])

        if dv > MAX_BATTERY_VOLTAGE_DELTA:
            return False, f"battery_voltage_delta={dv:.2f}"
        if dt > MAX_TEMPERATURE_DELTA_C:
            return False, f"temperature_delta={dt:.2f}"
        if abs(di) > MAX_BATTERY_CURRENT_DELTA:
            return False, f"battery_current_delta={di:.2f}"
        if dpv < -MAX_PV_VOLTAGE_DROP:
            return False, f"pv_voltage_drop={dpv:.2f}"
        if dpv > MAX_PV_VOLTAGE_RISE:
            return False, f"pv_voltage_rise={dpv:.2f}"
        if de < 0:
            return False, f"energy_total_backwards={de:.2f}"

        return True, "ok"
    except Exception as e:
        return False, f"comparison_error={e}"


def merge_with_last_good(new_payload: dict, last_good_payload: Optional[dict], last_good_ts: Optional[float]) -> dict:
    """
    Hold last-known-good live values when suppressing idle zero-current publishes.
    Keep status/solar state/charging stage honest.
    """
    if not ENABLE_LAST_GOOD_HOLD or last_good_payload is None:
        return new_payload

    merged = dict(new_payload)

    # Only hold if new payload is idle/zero-current and not too old
    now = time.time()
    if (
        SUPPRESS_ZERO_CURRENT_IDLE_PUBLISHES
        and payload_is_idle(new_payload)
        and last_good_ts is not None
        and (now - last_good_ts) <= IDLE_HOLD_MAX_SECONDS
    ):
        # Hold only the fast-moving telemetry fields likely to "drop to zero" annoyingly
        for key in [
            "pv_voltage",
            "battery_current",
            "battery_power_w",
            "pv_power_est_w",
            "solar_efficiency_pct",
        ]:
            if key in last_good_payload:
                merged[key] = last_good_payload[key]

        # Keep battery voltage/temp/energy from the new frame, since those are useful at idle
        # Keep status / solar_active / charging_stage from the new frame
        merged["held_from_last_good"] = 1
    else:
        merged["held_from_last_good"] = 0

    return merged


# ----------------------------
# MQTT
# ----------------------------
def on_connect(client, userdata, flags, reason_code, properties=None):
    global mqtt_connected
    mqtt_connected = True
    log(f"MQTT connected to {MQTT_HOST}:{MQTT_PORT} rc={reason_code}")


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties=None):
    global mqtt_connected
    mqtt_connected = False
    log(f"MQTT disconnected rc={reason_code}")


def make_mqtt_client() -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.connect(MQTT_HOST, MQTT_PORT, MQTT_KEEPALIVE)
    client.loop_start()
    return client


def ensure_mqtt(client: Optional[mqtt.Client]) -> mqtt.Client:
    global mqtt_connected

    if client is None:
        client = make_mqtt_client()
        time.sleep(1)
        return client

    if mqtt_connected:
        return client

    try:
        client.reconnect()
        time.sleep(1)
        return client
    except Exception:
        try:
            client.loop_stop()
        except Exception:
            pass
        try:
            client.disconnect()
        except Exception:
            pass
        client = make_mqtt_client()
        time.sleep(1)
        return client


def publish_leaf(client: mqtt.Client, topic: str, value) -> None:
    result = client.publish(topic, str(value), retain=MQTT_RETAIN)
    result.wait_for_publish(timeout=2.0)


def publish_payload(client: Optional[mqtt.Client], payload: dict) -> mqtt.Client:
    client = ensure_mqtt(client)

    result = client.publish(MQTT_TOPIC, json.dumps(payload), retain=MQTT_RETAIN)
    result.wait_for_publish(timeout=2.0)

    for key, value in payload.items():
        if key == "ts":
            continue
        publish_leaf(client, f"{MQTT_TOPIC}/{key}", value)

    return client


# ----------------------------
# Serial
# ----------------------------
def open_serial() -> serial.Serial:
    return serial.Serial(SERIAL_PORT, BAUD, timeout=SERIAL_TIMEOUT)


# ----------------------------
# Main
# ----------------------------
def main() -> int:
    log(f"Opening serial port {SERIAL_PORT} at {BAUD} baud...")
    ser = open_serial()

    log(f"Connecting to MQTT broker {MQTT_HOST}:{MQTT_PORT}...")
    client: Optional[mqtt.Client] = make_mqtt_client()
    time.sleep(1)

    buf = bytearray()
    last_good_frame = None
    last_frame_time = time.time() - NO_FRAME_TIMEOUT_SECONDS
    rs485_active = True

    agg = {
        "pv_voltage": 0.0,
        "battery_current": 0.0,
        "battery_voltage": 0.0,
        "temperature_c": 0.0,
        "energy_total_kwh": 0.0,
    }
    sample_count = 0
    latest_unknowns = {}

    current_day = datetime.now().date()
    day_energy_start_total = None
    day_energy_kwh = 0.0
    battery_voltage_min_day = None
    battery_voltage_max_day = None

    # New baseline-hold state
    last_good_payload = None
    last_good_payload_ts = None

    log("Listening for RS485 frames...")
    log("RS485 timeout monitor started")

    try:
        while running:
            try:
                chunk = ser.read(64)
            except serial.SerialException as e:
                log(f"Serial error: {e}. Reopening in 3 seconds...")
                try:
                    ser.close()
                except Exception:
                    pass
                time.sleep(3)
                ser = open_serial()
                continue

            now_ts = time.time()

            if now_ts - last_frame_time > NO_FRAME_TIMEOUT_SECONDS:
                if rs485_active:
                    log("No RS485 data (likely night or idle)")
                    rs485_active = False
                    client = ensure_mqtt(client)
                    publish_leaf(client, f"{MQTT_TOPIC}/status", "idle")
            else:
                if not rs485_active:
                    log("RS485 data resumed")
                    rs485_active = True
                    client = ensure_mqtt(client)
                    publish_leaf(client, f"{MQTT_TOPIC}/status", "active")

            if chunk:
                buf.extend(chunk)

            if len(buf) > MAX_BUFFER:
                buf = buf[-MAX_BUFFER:]

            i = 0
            while i <= len(buf) - 24:
                if buf[i] != 0x18:
                    i += 1
                    continue

                candidate = bytes(buf[i:i + 24])

                #maybe_log_new_frame_type(candidate)

                decoded = decode_frame(candidate)

                if decoded is None:
                    i += 1
                    continue

                last_frame_time = time.time()

                if candidate == last_good_frame:
                    i += 24
                    continue

                latest_unknowns = {
                    key: value
                    for key, value in decoded.items()
                    if key.startswith("raw_b") or key == "frame_raw_hex"
                }

                for key in agg:
                    agg[key] += decoded[key]
                sample_count += 1
                last_good_frame = candidate

                if sample_count >= SAMPLES_TO_AVERAGE:
                    avg_pv_voltage = round(agg["pv_voltage"] / sample_count, 2)
                    avg_battery_current = round(agg["battery_current"] / sample_count, 2)
                    avg_battery_voltage = round(agg["battery_voltage"] / sample_count, 2)
                    avg_temperature_c = round(agg["temperature_c"] / sample_count, 2)
                    avg_energy_total_kwh = round(agg["energy_total_kwh"] / sample_count, 2)

                    now = datetime.now()
                    today = now.date()

                    if today != current_day:
                        current_day = today
                        day_energy_start_total = avg_energy_total_kwh
                        day_energy_kwh = 0.0
                        battery_voltage_min_day = avg_battery_voltage
                        battery_voltage_max_day = avg_battery_voltage

                    if day_energy_start_total is None:
                        day_energy_start_total = avg_energy_total_kwh

                    if battery_voltage_min_day is None or avg_battery_voltage < battery_voltage_min_day:
                        battery_voltage_min_day = avg_battery_voltage

                    if battery_voltage_max_day is None or avg_battery_voltage > battery_voltage_max_day:
                        battery_voltage_max_day = avg_battery_voltage

                    day_energy_kwh = max(
                        0.0,
                        round(avg_energy_total_kwh - day_energy_start_total, 3)
                    )

                    battery_power_w = round(avg_battery_voltage * avg_battery_current, 2)
                    pv_power_est_w = round(avg_pv_voltage * avg_battery_current, 2)

                    solar_efficiency_pct = 0.0
                    if pv_power_est_w > 0:
                        solar_efficiency_pct = round((battery_power_w / pv_power_est_w) * 100.0, 1)

                    panel_utilization_pct = None
                    if PANEL_RATED_WATTS and PANEL_RATED_WATTS > 0:
                        panel_utilization_pct = round((battery_power_w / PANEL_RATED_WATTS) * 100.0, 1)

                    charging_stage = detect_charging_stage(
                        avg_battery_voltage,
                        avg_battery_current,
                        avg_pv_voltage,
                        BATTERY_TYPE,
                    )

                    payload = {
                        "ts": int(time.time()),
                        "system_voltage": SYSTEM_VOLTAGE,
                        "battery_type": BATTERY_TYPE,
                        "status": "active" if rs485_active else "idle",
                        "pv_voltage": avg_pv_voltage,
                        "battery_current": avg_battery_current,
                        "battery_voltage": avg_battery_voltage,
                        "temperature_c": avg_temperature_c,
                        "energy_total_kwh": avg_energy_total_kwh,
                        "daily_energy_kwh": day_energy_kwh,
                        "battery_power_w": battery_power_w,
                        "pv_power_est_w": pv_power_est_w,
                        "solar_efficiency_pct": solar_efficiency_pct,
                        "battery_pct": battery_pct_12v(avg_battery_voltage, BATTERY_TYPE),
                        "solar_active": 1 if avg_pv_voltage > 1.0 else 0,
                        "charging_stage": charging_stage,
                        "battery_voltage_min_day": round(battery_voltage_min_day, 2),
                        "battery_voltage_max_day": round(battery_voltage_max_day, 2),
                    }

                    if panel_utilization_pct is not None:
                        payload["panel_utilization_pct"] = panel_utilization_pct

                    payload.update(latest_unknowns)

                    # Delta-based rejection
                    ok, reason = payload_is_reasonable(payload, last_good_payload)

                    if not ok:
                        log(f"Rejected suspicious payload: {reason}")
                        if ENABLE_LAST_GOOD_HOLD and last_good_payload is not None:
                            held_payload = dict(last_good_payload)
                            held_payload["ts"] = int(time.time())
                            held_payload["status"] = payload["status"]
                            held_payload["charging_stage"] = payload["charging_stage"]
                            held_payload["solar_active"] = payload["solar_active"]
                            held_payload["raw_reject_reason"] = reason
                            held_payload["held_from_last_good"] = 1
                            client = publish_payload(client, held_payload)
                        sample_count = 0
                        for key in agg:
                            agg[key] = 0.0
                        i += 24
                        continue

                    # Optional idle zero-current suppression / hold
                    final_payload = merge_with_last_good(payload, last_good_payload, last_good_payload_ts)

                    client = publish_payload(client, final_payload)

                    if LOG_DECODED_PUBLISHES:
                        append_capture_record({
                            "ts": int(time.time()),
                            "iso_time": datetime.now().isoformat(),
                            "frame_type": "decoded_publish",
                            "payload": final_payload,
                        })

                    # Update last-good baseline only from unheld, reasonable payloads
                    if final_payload.get("held_from_last_good", 0) == 0:
                        last_good_payload = dict(final_payload)
                        last_good_payload_ts = time.time()

                    log(
                        f"Published: "
                        f"Vbat={final_payload['battery_voltage']}V "
                        f"Ibat={final_payload['battery_current']}A "
                        f"PV={final_payload['pv_voltage']}V "
                        f"Stage={final_payload['charging_stage']} "
                        f"Daily={final_payload['daily_energy_kwh']}kWh "
                        f"Held={final_payload.get('held_from_last_good', 0)}"
                    )

                    sample_count = 0
                    for key in agg:
                        agg[key] = 0.0

                i += 24

            if len(buf) > 23:
                buf = buf[-23:]

    finally:
        log("Shutting down...")
        try:
            ser.close()
        except Exception:
            pass

        if client is not None:
            try:
                client.loop_stop()
            except Exception:
                pass
            try:
                client.disconnect()
            except Exception:
                pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env python3
"""Passive SC2 RS485 MQTT bridge, based on the November 2026 v2 deployment."""
import argparse, json, os, time, signal, logging, zipfile
from pathlib import Path
from datetime import datetime, timedelta
from collections import Counter, deque
from statistics import median
from drivers.ooycyoo import Parser, decode
from solar_v2_stats import Stats, TZ, STALE, day

BASE = Path(os.getenv('SOLAR_STATE_DIR', str(Path.home() / 'solar_v2')))
TOPIC = os.getenv('SOLAR_TOPIC', 'solar/controller')
HOST = os.getenv('SOLAR_MQTT_HOST', 'localhost')
PORT = int(os.getenv('SOLAR_MQTT_PORT', '1883'))
AGG = float(os.getenv('SOLAR_AGG_SECONDS', '5'))
LEAF = float(os.getenv('SOLAR_LEAF_SECONDS', '15'))
LOG = logging.getLogger('solar')

def soc(v):
    return next((s for x,s in [(13.4,100),(13.3,95),(13.2,90),(13.1,80),(13,70),(12.95,60),(12.9,50),(12.85,40),(12.8,30),(12.5,20),(12,10)] if v>=x),0)

class RawLog:
    def __init__(self, folder):
        self.folder=folder
        folder.mkdir(parents=True,exist_ok=True)
        self.d=None
        self.f=None
        self.timing=None
    def write(self,b,ts):
        d=day(ts)
        if self.d!=d:
            if self.f:
                self.f.close()
                self.timing.close()
            self.f=(self.folder/f'rs485-{d}.bin').open('ab')
            self.timing=(self.folder/f'rs485-{d}.ndjson').open('a')
            self.d=d
            cutoff=str(datetime.fromtimestamp(ts,TZ).date()-timedelta(days=6))
            for pattern in ('rs485-????-??-??.bin','rs485-????-??-??.ndjson'):
                for f in self.folder.glob(pattern):
                    if f.stem[6:]<cutoff:
                        f.unlink()
        offset=self.f.tell()
        self.f.write(b)
        self.f.flush()
        self.timing.write(json.dumps(dict(ts=ts,offset=offset,length=len(b)))+'\n')
        self.timing.flush()
    def close(self):
        if self.f:
            self.f.close()
            self.timing.close()

def replay(path):
    total=Counter()
    lo=65536
    hi=0
    rejected=0
    flags=Counter()
    files=0
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            if not name.endswith('/raw.bin'):
                continue
            files+=1
            parser=Parser()
            raw=z.read(name)
            for i in range(0,len(raw),47):
                for f in parser.feed(raw[i:i+47]):
                    p=decode(f)
                    if p is None:
                        rejected+=1
                        continue
                    lo=min(lo,p['energy_counter_raw'])
                    hi=max(hi,p['energy_counter_raw'])
                    flags[(p['day_night_flag_1'],p['day_night_flag_2'])]+=1
            total.update(parser.c)
            total['trailing_bytes']+=len(parser.buf)
    assert files and total['live_frames'] and not rejected
    assert not total['checksum_errors'] and not total['discarded_bytes'] and not total['trailing_bytes']
    print(json.dumps(dict(captures=files,**total,energy_min=lo/10,energy_max=hi/10,flags={str(k):v for k,v in flags.items()}),indent=2))

def run():
    import serial
    import paho.mqtt.client as mqtt
    BASE.mkdir(parents=True,exist_ok=True)
    stats=Stats(BASE/'statistics.sqlite3')
    raw=RawLog(BASE/'raw')
    parser=Parser()
    running=True
    connected=False
    def stop(*_):
        nonlocal running
        running=False
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    client_id=os.getenv('SOLAR_MQTT_CLIENT_ID','')
    try:
        client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id=client_id)
    except AttributeError:
        client=mqtt.Client(client_id=client_id)
    def on_connect(c,u,flags,rc,*_):
        nonlocal connected
        connected=(rc==0)
        LOG.info('MQTT connection %s',rc)
    def on_disconnect(*_):
        nonlocal connected
        connected=False
    client.on_connect=on_connect
    client.on_disconnect=on_disconnect
    client.reconnect_delay_set(1,30)
    if os.getenv('SOLAR_MQTT_USERNAME'):
        client.username_pw_set(os.environ['SOLAR_MQTT_USERNAME'],os.getenv('SOLAR_MQTT_PASSWORD'))
    client.will_set(TOPIC+'/availability','offline',retain=True)
    client.connect_async(HOST,PORT,60)
    client.loop_start()
    ser=None
    sample=None
    stamp=0
    seen=deque(maxlen=6)
    start=time.monotonic()
    last_agg=last_leaf=last_diag=0
    next_open=opened=last_mono=0
    prev_connected=False
    try:
        while running:
            now=time.time()
            mono=time.monotonic()
            if ser is None and mono>=next_open:
                try:
                    ser=serial.Serial(os.getenv('SOLAR_SERIAL_PORT','/dev/ttyUSB0'),9600,timeout=.2,exclusive=True)
                    parser.buf.clear()
                    opened=mono
                    last_mono=0
                    LOG.info('Serial connected')
                except (OSError,serial.SerialException):
                    next_open=mono+5
                    LOG.warning('Serial unavailable; retrying')
            if ser is not None:
                try:
                    b=ser.read(256)
                    if b:
                        if os.getenv('SOLAR_CAPTURE','1')=='1':
                            try:
                                raw.write(b,time.time())
                            except OSError:
                                LOG.exception('Raw logging failed')
                        for f in parser.feed(b):
                            p=decode(f)
                            if p is None:
                                parser.c['rejected_frames']+=1
                                continue
                            stamp=time.time()
                            last_mono=time.monotonic()
                            stats.update(p,stamp)
                            seen.append(p)
                            sample=p
                    if mono-(last_mono or opened)>30:
                        raise serial.SerialException('No usable frames for 30 seconds')
                except (OSError,serial.SerialException):
                    LOG.warning('Serial reconnect')
                    ser.close()
                    ser=None
                    next_open=mono+3
                    seen.clear()
            else:
                time.sleep(.2)
            stats.flush()
            mono=time.monotonic()
            now=time.time()
            fresh=sample is not None and 0<=now-stamp<=STALE and ser is not None
            if connected and not prev_connected:
                last_agg=last_leaf=last_diag=0
            prev_connected=connected
            if not connected:
                continue
            if mono-last_agg>=AGG:
                last_agg=mono
                client.publish(TOPIC+'/availability','online',retain=True)
                p=dict(sample or {})
                p.update(ts=int(stamp) if sample else None,bridge_version='2.0.0-dev',data_quality='fresh' if fresh else 'stale',data_fresh=int(fresh),held_from_last_good=int(not fresh),status='active' if fresh else 'idle',last_valid_frame_ts=stamp or None,last_valid_frame_age_s=round(now-stamp,2) if sample else None,data_age_seconds=round(now-stamp,2) if sample else None,service_uptime_seconds=int(mono-start),protocol_status='32-byte additive checksum',**{k:parser.c[k] for k in ['frames_valid','checksum_errors','discarded_bytes','live_frames','empty_frames','rejected_frames','unknown_frames']})
                denom=p['frames_valid']+p['checksum_errors']
                p['rs485_checksum_success_pct']=round(100*p['frames_valid']/denom,3) if denom else None
                if sample:
                    v=median(x['battery_voltage'] for x in seen) if seen else sample['battery_voltage']
                    s=soc(v)
                    p.update(battery_pct=s,battery_pct_raw=soc(sample['battery_voltage']),battery_pct_filtered=s,battery_pct_source='voltage_filtered',battery_pct_reject_reason='ok')
                    p.update(stats.values(now))
                client.publish(TOPIC,json.dumps(p,allow_nan=False),retain=True)
                client.publish(TOPIC+'/data_fresh',str(int(fresh)),retain=True)
                client.publish(TOPIC+'/status',p['status'],retain=True)
                client.publish(TOPIC+'/status/detail',json.dumps(dict(last_update_iso=datetime.fromtimestamp(stamp,TZ).isoformat() if stamp else None,last_update_ms=int(stamp*1000) if stamp else None,last_value=p.get('pv_voltage'),source_topic=TOPIC+'/pv_voltage',data_fresh=int(fresh))),retain=True)
                if fresh:
                    LOG.info('Published Vbat=%s Ibat=%s PV=%s counter=%s',p['battery_voltage'],p['battery_current'],p['pv_voltage'],p['energy_counter_raw'])
                if fresh and mono-last_leaf>=LEAF:
                    last_leaf=mono
                    for k,v in p.items():
                        if v is not None and isinstance(v,(str,int,float)):
                            client.publish(TOPIC+'/'+k,str(v),retain=True)
                    iso=datetime.fromtimestamp(stamp,TZ).isoformat()
                    client.publish(TOPIC+'/status/last_update',iso,retain=True)
                if mono-last_diag>=60:
                    last_diag=mono
                    for k in ('data_fresh','data_age_seconds','service_uptime_seconds','frames_valid','checksum_errors','discarded_bytes','rs485_checksum_success_pct'):
                        if p[k] is not None:
                            client.publish(TOPIC+'/'+k,str(p[k]),retain=True)
    finally:
        if ser:
            ser.close()
        raw.close()
        stats.close()
        if connected:
            try:
                client.publish(TOPIC+'/availability','offline',retain=True).wait_for_publish(timeout=2)
            except Exception:
                pass
        client.disconnect()
        client.loop_stop()

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--replay')
    args=ap.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    if args.replay:
        replay(args.replay)
    else:
        run()

#!/usr/bin/env python3
"""SC2 passive bridge. No serial writes. Python 3.9+; pyserial, paho-mqtt."""
import argparse, json, os, time, signal, sqlite3, logging, zipfile
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from collections import Counter, deque
from statistics import median
TZ=ZoneInfo(os.getenv('SOLAR_TIMEZONE','UTC'))
BASE=Path(os.getenv('SOLAR_STATE_DIR',str(Path.home() / 'solar_v2')))
TOPIC=os.getenv('SOLAR_TOPIC','solar/controller2')
HOST=os.getenv('SOLAR_MQTT_HOST','localhost')
PORT=int(os.getenv('SOLAR_MQTT_PORT','1883'))
AGG=float(os.getenv('SOLAR_AGG_SECONDS','5'))
LEAF=float(os.getenv('SOLAR_LEAF_SECONDS','15'))
STALE=15
LOG=logging.getLogger('solar')
def day(ts): return datetime.fromtimestamp(ts,TZ).date().isoformat()
def word(f,i): return int.from_bytes(f[i:i+2],'big')
class Parser:
    def __init__(self): self.buf=bytearray(); self.c=Counter()
    def feed(self,b):
        self.buf.extend(b)
        while len(self.buf)>=32:
            f=bytes(self.buf[:32])
            if f[0]!=0x55 or f[8]!=0x18:
                self.c['discarded_bytes']+=1; del self.buf[0]; continue
            if sum(f[1:31])&255 != f[31]:
                self.c['checksum_errors']+=1; self.c['discarded_bytes']+=1; del self.buf[0]; continue
            del self.buf[:32]; self.c['frames_valid']+=1
            if f[7]==0 and not any(f[9:31]): self.c['empty_frames']+=1; continue
            if f[7]!=1 or not any(f[9:31]): self.c['unknown_frames']+=1; continue
            self.c['live_frames']+=1
            yield f

def decode(f):
    pv,amps,bat=[word(f,i)/10 for i in (11,13,15)]
    temp=int.from_bytes(f[17:19],'big',signed=True)/10
    if not (0<=pv<=150 and 0<=amps<=100 and 8<=bat<=18 and -40<=temp<=100): return None
    t=f[8:]; p=dict(system_voltage=12,battery_type='lifepo4',pv_voltage=pv,battery_current=amps,battery_voltage=bat,temperature_c=temp,battery_power_w=round(bat*amps,2),temperature_f=round(temp*1.8+32,2),energy_counter_raw=word(f,29),fixed_parameter=word(f,25),config_voltage_1=word(f,1)/10,config_voltage_2=word(f,3)/10,config_voltage_3=word(f,5)/10,day_night_flag_1=f[20],day_night_flag_2=f[27],operating_state=f[22],frame_raw_hex=t.hex(),frame_full_hex=f.hex())
    for i in (1,2,11,12,13,14,15,16,19,20,21,22,23): p[f'raw_b{i}']=t[i]; p[f'raw_b{i}_hex']=f'{t[i]:02x}'
    p['cumulative_energy_kwh']=p['candidate_energy_kwh']=p['energy_counter_raw']/10
    p['energy_total_kwh']=p['legacy_energy_total_kwh']=p['fixed_parameter']/10
    p['solar_active']=int(pv>1) # original semantics
    p['controller_night_flag']=f[20] if f[20]==f[27] and f[20] in (0,1) else None
    p['controller_status_flag_2']=f[27]
    p['charging_active']=int(amps>=.1)
    p['charging_stage']='idle' if amps<.1 else ('bulk' if bat<14.2 else ('absorption' if amps>1 else 'float'))
    p['charging_stage_inferred']=1
    # Legacy estimates preserved for consumers, explicitly marked invalid as PV measurements.
    p['pv_power_est_w']=round(pv*amps,2); p['solar_efficiency_pct']=round(bat/pv*100,1) if pv>0 and amps>0 else 0
    p['pv_estimates_valid']=0
    return p

def soc(v):
    return next((s for x,s in [(13.4,100),(13.3,95),(13.2,90),(13.1,80),(13,70),(12.95,60),(12.9,50),(12.85,40),(12.8,30),(12.5,20),(12,10)] if v>=x),0)
class Stats:
    def __init__(self,path):
        self.db=sqlite3.connect(path); self.db.execute('PRAGMA journal_mode=WAL'); self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS days(day TEXT PRIMARY KEY, ticks INTEGER NOT NULL, ah REAL NOT NULL, wh REAL NOT NULL, peak REAL NOT NULL, lo REAL NOT NULL, hi REAL NOT NULL, partial INTEGER NOT NULL, covered REAL NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS last(id INTEGER PRIMARY KEY CHECK(id=1), ts REAL, counter INTEGER, amps REAL, watts REAL)'); self.db.commit(); self.last_flush=time.monotonic()
    def flush(self,force=False):
        if force or time.monotonic()-self.last_flush>=30:
            self.db.commit(); self.last_flush=time.monotonic()
    def close(self): self.flush(True); self.db.close()
    def update(self,p,ts):
        d=day(ts); c=p['energy_counter_raw']; a=p['battery_current']; w=p['battery_power_w']; v=p['battery_voltage']
        prev=self.db.execute('SELECT ts,counter,amps,watts FROM last WHERE id=1').fetchone()
        if prev and ts<=prev[0]: return
        row=self.db.execute('SELECT * FROM days WHERE day=?',(d,)).fetchone()
        ticks,ah,wh,peak,lo,hi,partial,covered=(row[1:] if row else (0,0.,0.,w,v,v,1,0.))
        if prev:
            dt=ts-prev[0]; delta=c-prev[1]; same=day(prev[0])==d
            if delta<0 and prev[1]>=65500 and c<=35: delta+=65536
            # Reject counter resets and implausible jumps (up to 2 kW plus quantization).
            plausible=0<=delta<=max(2,dt*2000/360000+1)
            if same and plausible: ticks+=delta
            elif not same and dt<=STALE and plausible:
                # A boundary tick cannot be assigned exactly; attribute to arrival day.
                ticks+=delta; partial=int(delta>0 or day(prev[0])!=str(datetime.fromtimestamp(ts,TZ).date()-timedelta(days=1)))
            else:
                partial=1
                if not same:self.db.execute('UPDATE days SET partial=1 WHERE day=?',(day(prev[0]),))
            if same and dt<=STALE:
                ah+=(a+prev[2])*dt/7200; wh+=(w+prev[3])*dt/7200; covered+=dt
            elif same: partial=1
        self.db.execute('INSERT OR REPLACE INTO days VALUES(?,?,?,?,?,?,?,?,?)',(d,ticks,ah,wh,max(peak,w),min(lo,v),max(hi,v),partial,covered))
        self.db.execute('INSERT OR REPLACE INTO last VALUES(1,?,?,?,?)',(ts,c,a,w))
        self.flush(force=bool(prev and day(prev[0])!=d))
    def values(self,ts):
        d=day(ts); date=datetime.fromtimestamp(ts,TZ).date(); r=self.db.execute('SELECT * FROM days WHERE day=?',(d,)).fetchone()
        if not r:return {}
        y=self.db.execute('SELECT ticks,partial FROM days WHERE day=?',(str(date-timedelta(days=1)),)).fetchone()
        p=dict(daily_energy_kwh=r[1]/10,energy_today_kwh=r[1]/10,daily_charge_ah=round(r[2],3),daily_charge_wh=round(r[3],2),daily_peak_power_w=r[4],battery_voltage_min_day=r[5],battery_voltage_max_day=r[6],daily_stats_partial=r[7],daily_coverage_seconds=round(r[8]),stats_date=d,yesterday_energy_kwh=y[0]/10 if y else None,yesterday_stats_partial=y[1] if y else None)
        for n in (7,30):
            total,count,partial=self.db.execute('SELECT SUM(ticks),COUNT(*),SUM(partial) FROM days WHERE day BETWEEN ? AND ?',(str(date-timedelta(days=n-1)),d)).fetchone()
            p[f'energy_{n}d_kwh']=total/10 if count else None; p[f'energy_{n}d_days']=count; p[f'energy_{n}d_partial']=int(count<n or bool(partial))
        return p

class RawLog:
    def __init__(self,folder): self.folder=folder; folder.mkdir(parents=True,exist_ok=True); self.d=None; self.f=None; self.timing=None
    def write(self,b,ts):
        d=day(ts)
        if self.d!=d:
            if self.f:self.f.close(); self.timing.close()
            self.f=(self.folder/f'rs485-{d}.bin').open('ab'); self.timing=(self.folder/f'rs485-{d}.ndjson').open('a'); self.d=d
            cutoff=str(datetime.fromtimestamp(ts,TZ).date()-timedelta(days=6))
            for pattern in ('rs485-????-??-??.bin','rs485-????-??-??.ndjson'):
                for f in self.folder.glob(pattern):
                    if f.stem[6:]<cutoff:f.unlink()
        offset=self.f.tell(); self.f.write(b); self.f.flush()
        self.timing.write(json.dumps(dict(ts=ts,offset=offset,length=len(b)))+'\n'); self.timing.flush()
    def close(self):
        if self.f:self.f.close(); self.timing.close()

def replay(path):
    total=Counter(); lo=65536; hi=0; rejected=0; flags=Counter(); files=0
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            if not name.endswith('/raw.bin'):continue
            files+=1; parser=Parser(); raw=z.read(name)
            for i in range(0,len(raw),47):
                for f in parser.feed(raw[i:i+47]):
                    p=decode(f)
                    if p is None: rejected+=1; continue
                    lo=min(lo,p['energy_counter_raw']); hi=max(hi,p['energy_counter_raw']); flags[(p['day_night_flag_1'],p['day_night_flag_2'])]+=1
            total.update(parser.c); total['trailing_bytes']+=len(parser.buf)
    assert files and total['live_frames'] and not rejected
    assert not total['checksum_errors'] and not total['discarded_bytes'] and not total['trailing_bytes']
    print(json.dumps(dict(captures=files,**total,energy_min=lo/10,energy_max=hi/10,flags={str(k):v for k,v in flags.items()}),indent=2))

def run():
    import serial
    import paho.mqtt.client as mqtt
    BASE.mkdir(parents=True,exist_ok=True); stats=Stats(BASE/'statistics.sqlite3'); raw=RawLog(BASE/'raw'); parser=Parser(); running=True; connected=False
    def stop(*_):
        nonlocal running; running=False
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    try: client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id=os.getenv('SOLAR_MQTT_CLIENT_ID',''))
    except AttributeError: client=mqtt.Client(client_id=os.getenv('SOLAR_MQTT_CLIENT_ID',''))
    def on_connect(c,u,flags,rc,*_):
        nonlocal connected; connected=(rc==0); LOG.info('MQTT connection %s',rc)
    def on_disconnect(*_):
        nonlocal connected; connected=False
    client.on_connect=on_connect; client.on_disconnect=on_disconnect; client.reconnect_delay_set(1,30)
    if os.getenv('SOLAR_MQTT_USERNAME'): client.username_pw_set(os.environ['SOLAR_MQTT_USERNAME'],os.getenv('SOLAR_MQTT_PASSWORD'))
    client.will_set(TOPIC+'/availability','offline',retain=True); client.connect_async(HOST,PORT,60); client.loop_start()
    ser=None; sample=None; stamp=0; seen=deque(maxlen=6); start=time.monotonic(); last_agg=last_leaf=last_diag=0; next_open=0; opened=0; last_mono=0; prev_connected=False
    try:
        while running:
            now=time.time(); mono=time.monotonic()
            if ser is None and mono>=next_open:
                try: ser=serial.Serial(os.getenv('SOLAR_SERIAL_PORT','/dev/ttyUSB0'),9600,timeout=.2,exclusive=True); parser.buf.clear(); opened=mono; last_mono=0; LOG.info('Serial connected')
                except (OSError,serial.SerialException): next_open=mono+5; LOG.warning('Serial unavailable; retrying')
            if ser is not None:
                try:
                    b=ser.read(256)
                    if b:
                        try: raw.write(b,time.time())
                        except OSError: LOG.exception('Raw logging failed')
                        for f in parser.feed(b):
                            p=decode(f)
                            if p is None: parser.c['rejected_frames']+=1; continue
                            stamp=time.time(); last_mono=time.monotonic(); stats.update(p,stamp); seen.append(p); sample=p
                    if mono-(last_mono or opened)>30: raise serial.SerialException('No usable frames for 30 seconds')
                except (OSError,serial.SerialException):
                    LOG.warning('Serial reconnect'); ser.close(); ser=None; next_open=mono+3; seen.clear()
            else: time.sleep(.2)
            stats.flush(); mono=time.monotonic(); now=time.time(); fresh=sample is not None and 0<=now-stamp<=STALE and ser is not None
            if connected and not prev_connected: last_agg=last_leaf=last_diag=0
            prev_connected=connected
            if not connected: continue
            if mono-last_agg>=AGG:
                last_agg=mono; client.publish(TOPIC+'/availability','online',retain=True)
                p=dict(sample or {}); p.update(ts=int(stamp) if sample else None,bridge_version='2.0.0',data_quality='fresh' if fresh else 'stale',data_fresh=int(fresh),held_from_last_good=int(not fresh),status='active' if fresh else 'idle',last_valid_frame_ts=stamp or None,last_valid_frame_age_s=round(now-stamp,2) if sample else None,data_age_seconds=round(now-stamp,2) if sample else None,service_uptime_seconds=int(mono-start),protocol_status='32-byte additive checksum',**{k:parser.c[k] for k in ['frames_valid','checksum_errors','discarded_bytes','live_frames','empty_frames','rejected_frames','unknown_frames']})
                denom=p['frames_valid']+p['checksum_errors']; p['rs485_checksum_success_pct']=round(100*p['frames_valid']/denom,3) if denom else None
                if sample:
                    v=median(x['battery_voltage'] for x in seen) if seen else sample['battery_voltage']; s=soc(v); p.update(battery_pct=s,battery_pct_raw=soc(sample['battery_voltage']),battery_pct_filtered=s,battery_pct_source='voltage_filtered',battery_pct_reject_reason='ok'); p.update(stats.values(now))
                client.publish(TOPIC,json.dumps(p,allow_nan=False),retain=True)
                client.publish(TOPIC+'/data_fresh',str(int(fresh)),retain=True)
                client.publish(TOPIC+'/status',p['status'],retain=True)
                client.publish(TOPIC+'/status/detail',json.dumps(dict(last_update_iso=datetime.fromtimestamp(stamp,TZ).isoformat() if stamp else None,last_update_ms=int(stamp*1000) if stamp else None,last_value=p.get('pv_voltage'),source_topic=TOPIC+'/pv_voltage',data_fresh=int(fresh))),retain=True)
                if fresh: LOG.info('Published Vbat=%s Ibat=%s PV=%s counter=%s',p['battery_voltage'],p['battery_current'],p['pv_voltage'],p['energy_counter_raw'])
                if fresh and mono-last_leaf>=LEAF:
                    last_leaf=mono
                    for k,v in p.items():
                        if v is not None and isinstance(v,(str,int,float)): client.publish(TOPIC+'/'+k,str(v),retain=True)
                    iso=datetime.fromtimestamp(stamp,TZ).isoformat(); client.publish(TOPIC+'/status/last_update',iso,retain=True)
                if mono-last_diag>=60:
                    last_diag=mono
                    for k in ('data_fresh','data_age_seconds','service_uptime_seconds','frames_valid','checksum_errors','discarded_bytes','rs485_checksum_success_pct'):
                        if p[k] is not None:client.publish(TOPIC+'/'+k,str(p[k]),retain=True)
    finally:
        if ser:ser.close()
        raw.close(); stats.close()
        if connected:
            try:client.publish(TOPIC+'/availability','offline',retain=True).wait_for_publish(timeout=2)
            except Exception:pass
        client.disconnect(); client.loop_stop()

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--replay'); args=ap.parse_args(); logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    if args.replay:replay(args.replay)
    else:run()

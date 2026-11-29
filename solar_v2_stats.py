"""Persistent daily SC2 statistics, ported from the deployed v2 bridge."""
import sqlite3
import time
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.getenv('SOLAR_TIMEZONE', 'UTC'))
STALE = 15

def day(ts):
    return datetime.fromtimestamp(ts, TZ).date().isoformat()

class Stats:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS days(day TEXT PRIMARY KEY, ticks INTEGER NOT NULL, ah REAL NOT NULL, wh REAL NOT NULL, peak REAL NOT NULL, lo REAL NOT NULL, hi REAL NOT NULL, partial INTEGER NOT NULL, covered REAL NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS last(id INTEGER PRIMARY KEY CHECK(id=1), ts REAL, counter INTEGER, amps REAL, watts REAL)')
        self.db.commit()
        self.last_flush = time.monotonic()

    def flush(self, force=False):
        if force or time.monotonic()-self.last_flush >= 30:
            self.db.commit()
            self.last_flush = time.monotonic()

    def close(self):
        self.flush(True)
        self.db.close()

    def update(self, p, ts):
        d = day(ts)
        c, a, w, v = (p[k] for k in ('energy_counter_raw', 'battery_current', 'battery_power_w', 'battery_voltage'))
        prev = self.db.execute('SELECT ts,counter,amps,watts FROM last WHERE id=1').fetchone()
        if prev and ts <= prev[0]:
            return
        row = self.db.execute('SELECT * FROM days WHERE day=?', (d,)).fetchone()
        ticks, ah, wh, peak, lo, hi, partial, covered = row[1:] if row else (0, 0., 0., w, v, v, 1, 0.)
        if prev:
            dt = ts-prev[0]
            delta = c-prev[1]
            same = day(prev[0]) == d
            if delta < 0 and prev[1] >= 65500 and c <= 35:
                delta += 65536
            plausible = 0 <= delta <= max(2, dt*2000/360000+1)
            if same and plausible:
                ticks += delta
            elif not same and dt <= STALE and plausible:
                ticks += delta
                partial = int(delta > 0 or day(prev[0]) != str(datetime.fromtimestamp(ts,TZ).date()-timedelta(days=1)))
            else:
                partial = 1
                if not same:
                    self.db.execute('UPDATE days SET partial=1 WHERE day=?', (day(prev[0]),))
            if same and dt <= STALE:
                ah += (a+prev[2])*dt/7200
                wh += (w+prev[3])*dt/7200
                covered += dt
            elif same:
                partial = 1
        self.db.execute('INSERT OR REPLACE INTO days VALUES(?,?,?,?,?,?,?,?,?)', (d,ticks,ah,wh,max(peak,w),min(lo,v),max(hi,v),partial,covered))
        self.db.execute('INSERT OR REPLACE INTO last VALUES(1,?,?,?,?)', (ts,c,a,w))
        self.flush(force=bool(prev and day(prev[0]) != d))

    def values(self, ts):
        d = day(ts)
        date = datetime.fromtimestamp(ts,TZ).date()
        r = self.db.execute('SELECT * FROM days WHERE day=?',(d,)).fetchone()
        if not r:
            return {}
        y = self.db.execute('SELECT ticks,partial FROM days WHERE day=?',(str(date-timedelta(days=1)),)).fetchone()
        p = dict(daily_energy_kwh=r[1]/10,energy_today_kwh=r[1]/10,daily_charge_ah=round(r[2],3),daily_charge_wh=round(r[3],2),daily_peak_power_w=r[4],battery_voltage_min_day=r[5],battery_voltage_max_day=r[6],daily_stats_partial=r[7],daily_coverage_seconds=round(r[8]),stats_date=d,yesterday_energy_kwh=y[0]/10 if y else None,yesterday_stats_partial=y[1] if y else None)
        for n in (7,30):
            total,count,partial = self.db.execute('SELECT SUM(ticks),COUNT(*),SUM(partial) FROM days WHERE day BETWEEN ? AND ?', (str(date-timedelta(days=n-1)),d)).fetchone()
            p[f'energy_{n}d_kwh'] = total/10 if count else None
            p[f'energy_{n}d_days'] = count
            p[f'energy_{n}d_partial'] = int(count<n or bool(partial))
        return p

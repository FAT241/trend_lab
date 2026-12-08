import json
import traceback
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import config as c

def connect():
    return psycopg.connect(c.DB, row_factory=dict_row, connect_timeout=8)

def event(name, level='INFO', job_id=None, **details):
    details.setdefault('node_id',c.NODE_ID)
    record = dict(at=datetime.now(timezone.utc).isoformat(), level=level,
                  worker_id=c.WORKER, event=name, job_id=job_id, details=details)
    print(json.dumps(record, ensure_ascii=False, default=str), flush=True)
    try:
        with connect() as db:
            db.execute('INSERT INTO events(level,worker_id,event,job_id,details) VALUES(%s,%s,%s,%s,%s)',
                       (level, c.WORKER, name, job_id, Jsonb(details)))
    except psycopg.Error:
        # Keep stdout/journald available during a database outage.
        traceback.print_exc()

def enqueue(db, kind, key, payload,priority=0):
    row = db.execute('INSERT INTO jobs(kind,dedup_key,payload,priority) VALUES(%s,%s,%s,%s) ON CONFLICT(dedup_key) DO NOTHING RETURNING id',
                     (kind, key, Jsonb(payload),priority)).fetchone()
    return row['id'] if row else None

def enqueue_refresh(db,url,rank,bucket,fast=False):
    ident=url.rstrip('/').rsplit('/',1)[-1]
    entity_id='v:'+ident
    db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",('refresh:'+entity_id,))
    existing=db.execute("""SELECT id FROM jobs WHERE kind='refresh_video' AND status IN ('pending','running')
        AND (payload->>'entity_id'=%s OR payload->>'url'=%s) ORDER BY id LIMIT 1""",(entity_id,url)).fetchone()
    if existing:
        if fast:db.execute('UPDATE jobs SET priority=greatest(priority,10) WHERE id=%s',(existing['id'],))
        return None
    return enqueue(db,'refresh_video',f"{'fast' if fast else 'refresh'}:{entity_id}:{bucket}",
        dict(entity_id=entity_id,kind='video',country=c.COUNTRY,period=0,url=url,rank=rank,fast=fast),priority=10 if fast else 0)

def enqueue_collect(db,key,payload):
    signature=json.dumps(payload,sort_keys=True)
    db.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',('collect:'+signature,))
    if db.execute("SELECT id FROM jobs WHERE kind='collect' AND payload=%s AND status IN ('pending','running') LIMIT 1",(Jsonb(payload),)).fetchone():
        return None
    return enqueue(db,'collect',key,payload,priority=2)

def runtime(db, key, value):
    db.execute('INSERT INTO runtime(key,value) VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()',
               (key, Jsonb(value)))

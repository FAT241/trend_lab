import signal
import os
import threading
import time
import traceback
import httpx

from psycopg.types.json import Jsonb

from . import config as c
from .db import connect,event
from . import queue,scheduler,workers

stop=threading.Event()
ollama_ready=threading.Event()
current=None

def task_kinds(role,crawler_mode='all'):
    if role=='crawler':
        modes={'all':['collect','refresh_video'],'discovery':['collect'],'video':['refresh_video']}
        if crawler_mode not in modes:raise ValueError('CRAWLER_MODE must be all, discovery or video')
        return modes[crawler_mode]
    return {'writer':['write'],'notifier':['notify'],'media':['cache_cover']}[role]

def heartbeat():
    while not stop.is_set():
        try:
            job=current
            meta=dict(process='running',node_id=c.NODE_ID,crawler_mode=os.getenv('CRAWLER_MODE','all'))
            if c.ROLE=='writer':
                try:
                    response=httpx.get(c.OLLAMA_URL+'/api/version',timeout=3,trust_env=False)
                    meta['ollama_reachable']=response.status_code==200
                except httpx.HTTPError:
                    meta['ollama_reachable']=False
                if meta['ollama_reachable']:
                    ollama_ready.set()
                else:
                    ollama_ready.clear()
            with connect() as db:
                db.execute('''INSERT INTO workers(id,role,current_job,meta) VALUES(%s,%s,%s,%s)
                    ON CONFLICT(id) DO UPDATE SET heartbeat_at=now(),role=excluded.role,
                    current_job=excluded.current_job,meta=excluded.meta''',
                    (c.WORKER,c.ROLE,job['id'] if job else None,Jsonb(meta)))
                if job:
                    db.execute("UPDATE jobs SET lease_until=now()+CASE WHEN kind='write' THEN interval '5 minutes' ELSE interval '90 seconds' END WHERE id=%s AND lease_token=%s AND status='running'",
                              (job['id'],job['lease_token']))
        except Exception as exc:
            print(f'Heartbeat error: {type(exc).__name__}',flush=True)
        stop.wait(15)

def safe_error(exc):
    text=f'{type(exc).__name__}: {exc}'
    # httpx exceptions can include authenticated URLs; never log credentials.
    for secret in [c.TELEGRAM_TOKEN,c.NTFY_TOKEN,c.ADMIN_TOKEN]:
        if secret:
            text=text.replace(secret,'[redacted]')
    return text

def run():
    global current
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    threading.Thread(target=heartbeat,daemon=True).start()
    event('service.started',role=c.ROLE)
    kinds=task_kinds(c.ROLE,os.getenv('CRAWLER_MODE','all')) if c.ROLE!='scheduler' else []
    while not stop.is_set():
        try:
            if c.ROLE=='scheduler':
                scheduler.tick();stop.wait(15);continue
            if c.ROLE=='writer' and not ollama_ready.wait(timeout=3):
                continue
            current=queue.claim(kinds)
            if not current:
                stop.wait(3);continue
            started=time.monotonic()
            event('job.started',job_id=current['id'],kind=current['kind'],attempt=current['attempts'])
            try:
                handler={'collect':workers.crawl,'refresh_video':workers.crawl,'write':workers.write,'notify':workers.notify,'cache_cover':workers.cache_cover}[current['kind']]
                handler(current)
                event('job.completed',job_id=current['id'],kind=current['kind'],duration_ms=round((time.monotonic()-started)*1000))
            except queue.LeaseLost as exc:
                event('job.lease_lost',level='WARNING',job_id=current['id'],error=safe_error(exc))
            except Exception as exc:
                error=safe_error(exc)
                if c.ROLE=='writer' and isinstance(exc,(httpx.ConnectError,httpx.ConnectTimeout)):
                    ollama_ready.clear()
                    queue.defer_writer_connection(current,error)
                    event('publication.waiting_for_ai',level='WARNING',job_id=current['id'],error=error)
                    continue
                queue.fail(current,error)
                trace=''.join(traceback.format_exception(type(exc),exc,exc.__traceback__))[-3500:]
                for secret in [c.TELEGRAM_TOKEN,c.NTFY_TOKEN,c.ADMIN_TOKEN,c.DB]:
                    if secret:
                        trace=trace.replace(secret,'[redacted]')
                event('job.failed',level='ERROR',job_id=current['id'],kind=current['kind'],attempt=current['attempts'],
                      error=error,trace=trace)
            finally:
                current=None
        except Exception as exc:
            event('service.loop_error',level='ERROR',error=safe_error(exc))
            stop.wait(10)
    event('service.stopping',role=c.ROLE)

if __name__=='__main__':
    run()

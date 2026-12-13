import os
import shutil
import time
import hashlib
from datetime import datetime,timezone
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from . import config as c
from .db import connect,enqueue,enqueue_refresh,enqueue_collect,event,runtime
from .alerts import maybe_alert
from .trends import load_candidates,eligible,content_fingerprint,hashtags,evidence_for,editorial_sources,editorial_fingerprint,sponsored_caption
from .trends import overlapping_sources,publication_item
from .youtube import VIDEO_CATEGORIES
from .detection import classify,THRESHOLDS

from .youtube import TOPICS

def schedule_collection(db,bucket):
    # Manual requests share the automatic slot and its global deduplication key.
    slot=int(time.time()//1200)
    query=TOPICS[(slot-slot//3)%len(TOPICS)]
    if slot%3==2:
        topic=db.execute("""SELECT topic FROM trends WHERE basis='topic_spread'
            AND updated_at>now()-interval '30 minutes'
            AND NOT EXISTS (SELECT 1 FROM jobs WHERE trim(both chr(34) from payload->>'query')=trends.topic
                            AND created_at>now()-interval '2 hours')
            ORDER BY score DESC,id LIMIT 1""").fetchone()
        if topic:
            query='"'+topic['topic']+'"'
    payload=dict(kind='video', country=c.COUNTRY, period=0, query=query,search_order='viewCount' if slot%2 else 'date')
    job=enqueue_collect(db,f'youtube:search:{slot}',payload)
    chart_slot = int(time.time() // 300)
    chart = enqueue_collect(db, f'youtube:chart:{chart_slot}',
                            dict(kind='video', country=c.COUNTRY, period=0, chart=True))
    return [job_id for job_id in (job, chart) if job_id]

def schedule_fast(db,bucket):
    rows=db.execute("""WITH pool AS (
        SELECT e.id,e.url,e.title,e.created_at,e.last_seen,o.views FROM entities e
        JOIN LATERAL (SELECT views FROM observations WHERE entity_id=e.id AND provider='youtube_api'
             ORDER BY observed_at DESC,id DESC LIMIT 1) o ON true
        WHERE e.kind='video' AND e.created_at>now()-(%s*interval '1 hour')
        ), priority AS (SELECT * FROM pool WHERE views>=%s ORDER BY last_seen,id LIMIT 20)
        SELECT * FROM priority UNION ALL (SELECT * FROM pool WHERE id NOT IN (SELECT id FROM priority)
        ORDER BY last_seen,id LIMIT (SELECT 50-count(*) FROM priority))""",
        (THRESHOLDS['max_age_hours'],THRESHOLDS['single_views'])).fetchall()
    manual=db.execute("SELECT url FROM watchlist WHERE active ORDER BY id LIMIT 20").fetchall()
    ids=list(dict.fromkeys([row['url'].split('v=')[-1] for row in manual]+[r['id'][2:] for r in rows]))
    jobs=[]
    for offset in range(0,len(ids),15):
        payload=dict(kind='video',country=c.COUNTRY,period=0,ids=ids[offset:offset+15])
        job=enqueue_collect(db,f'youtube:measure:{bucket}:{offset}',payload)
        if job:jobs.append(job)
    runtime(db,'fast_watch',dict(interval_seconds=c.FAST_POLL,targets=[
        dict(id=r['id'],url=r['url'],title=r['title'],created_at=r['created_at'].isoformat()) for r in rows]))
    return jobs

def analyze(db):
    items=load_candidates(db)
    seen=db.execute("""SELECT evidence FROM posts
        UNION ALL SELECT payload->'trend'->'evidence' AS evidence FROM jobs
        WHERE kind='write' AND status IN ('pending','running')""").fetchall()
    seen_signatures={editorial_fingerprint(row['evidence']) for row in seen}
    reasons={}
    context=db.execute('''SELECT DISTINCT ON(e.id) e.*,o.views,o.lifetime_views,o.likes,o.comments,o.shares,
        o.rank,o.provider,o.posts,o.observed_at,o.source_updated_at,o.period,o.country
        FROM entities e JOIN observations o ON e.id=o.entity_id
        WHERE e.kind='video' AND o.provider='youtube_api' AND o.observed_at>now()-interval '2 hours'
        ORDER BY e.id,o.observed_at DESC LIMIT 300''').fetchall()
    # Evaluate collective stories before their member videos in this scan.
    for item in sorted(items,key=lambda i:i['basis']=='single_video'):
        # Include only captions from the tracked dataset whose hashtags match;
        # never invent context from the topic name or from unrelated videos.
        tag=item['topic'].lstrip('#').casefold()
        matched=[row for row in context if tag in hashtags(row['title'])][:8]
        existing={row['entity_id'] for row in item['evidence']['sources']}
        item['evidence']['sources'].extend(evidence_for(row) for row in matched if row['id'] not in existing)
        previous=db.execute('SELECT evidence FROM trends WHERE id=%s',(item['id'],)).fetchone()
        db.execute('''INSERT INTO trends(id,topic,score,basis,evidence) VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT(id) DO UPDATE SET topic=excluded.topic,score=excluded.score,
            basis=excluded.basis,evidence=excluded.evidence,updated_at=now()''',
            (item['id'],item['topic'],item['score'],item['basis'],Jsonb(item['evidence'])))
        maybe_alert(db,item,previous)
        candidate=publication_item(item)
        if not candidate or not eligible(candidate):
            reason='insufficient_context_or_sponsored' if not editorial_sources(item['evidence']) else 'trend_not_confirmed'
            reasons[reason]=reasons.get(reason,0)+1
            continue
        item=candidate
        signature=editorial_fingerprint(item['evidence'])
        if signature in seen_signatures or any(overlapping_sources(item['evidence'], row['evidence']) for row in seen):
            reasons['already_covered']=reasons.get('already_covered',0)+1
            continue
        # Give the writer only usable captions; sponsored material remains in raw data.
        item['evidence']['sources']=editorial_sources(item['evidence'])
        publication_key=item['id']+':'+signature[:20]
        prior=db.execute('SELECT status FROM jobs WHERE dedup_key=%s',('write:'+publication_key,)).fetchone()
        if prior:continue
        queued=enqueue(db,'write','write:'+publication_key,dict(trend=item,publication_key=publication_key))
        if queued:
            seen_signatures.add(signature)
            seen.append(dict(evidence=item['evidence']))
    pending=db.execute("SELECT count(*) AS n FROM jobs WHERE kind='write' AND status IN ('pending','running')").fetchone()['n']
    runtime(db,'analysis',dict(candidates=len(items),blocked=reasons,writer_pending=pending,write_interval_seconds=0,daily_limit=None,at=datetime.now(timezone.utc).isoformat()))
    return len(items)

def maintenance(db):
    # Delete observations before their parent jobs. Published evidence is retained
    # inside posts so an old article never loses its original source snapshot.
    db.execute("DELETE FROM observations WHERE observed_at<now()-(%s*interval '1 day')",(c.RETENTION,))
    db.execute("DELETE FROM events WHERE at<now()-(%s*interval '1 day')",(c.RETENTION,))
    db.execute("DELETE FROM jobs WHERE status IN ('done','dead') AND created_at<now()-(%s*interval '1 day') AND NOT EXISTS(SELECT 1 FROM observations o WHERE o.job_id=jobs.id)",(c.RETENTION,))
    db.execute("DELETE FROM trends WHERE updated_at<now()-interval '7 days'")
    expired=db.execute("UPDATE jobs SET status='dead',last_error='Lease expired after final attempt' WHERE status='running' AND lease_until<now() AND attempts>=max_attempts RETURNING id").fetchall()
    return len(expired)

def host_status():
    total,used,free=shutil.disk_usage('/data')
    memory={}
    try:
        with open('/proc/meminfo') as f:
            memory={line.split(':')[0]:int(line.split()[1])*1024 for line in f if line.startswith(('MemTotal:','MemAvailable:'))}
        with open('/proc/uptime') as f:
            uptime=float(f.read().split()[0])
    except (OSError,ValueError):
        uptime=None
    try:
        backups=[entry for entry in os.scandir('/backups') if entry.name.endswith('.dump')]
        newest=max(backups,key=lambda entry:entry.stat().st_mtime) if backups else None
        backup=dict(count=len(backups),latest=newest.name if newest else None,
                    at=datetime.fromtimestamp(newest.stat().st_mtime,timezone.utc).isoformat() if newest else None)
    except OSError:
        backup=dict(count=0,latest=None,at=None)
    return dict(disk_total=total,disk_used=used,disk_free=free,memory=memory,vm_uptime_seconds=uptime,
                load=os.getloadavg(),backup=backup,measured_at=datetime.now(timezone.utc).isoformat())

def tick():
    now=time.time()
    with connect() as db:
        # Only one scheduler may perform a tick, even after adding more nodes.
        if not db.execute('SELECT pg_try_advisory_xact_lock(712303) AS ok').fetchone()['ok']:
            return
        old=db.execute("SELECT value FROM runtime WHERE key='scheduler_last_tick'").fetchone()
        previous=old['value'] if old else {}
        newjobs=[]
        if int(now//c.POLL)!=previous.get('bucket'):
            newjobs=schedule_collection(db,int(now//c.POLL))
        if int(now//c.FAST_POLL)!=previous.get('fast_bucket'):
            newjobs.extend(schedule_fast(db,int(now//c.FAST_POLL)))
            previous['fast_bucket']=int(now//c.FAST_POLL)
        if now-previous.get('analysis',0)>=60:
            count=analyze(db)
            previous['analysis']=now
            runtime(db,'trend_count',count)
        if now-previous.get('maintenance',0)>=3600:
            maintenance(db)
            previous['maintenance']=now
        previous['bucket']=int(now//c.POLL)
        runtime(db,'scheduler_last_tick',previous)
        runtime(db,'host',host_status())
        if now-previous.get('health_sample',0)>=300:
            host=host_status()
            offline=db.execute("SELECT id FROM workers WHERE heartbeat_at<now()-interval '60 seconds'").fetchall()
            db.execute('INSERT INTO health_samples(details) VALUES(%s)',(Jsonb(dict(host=host,offline=[r['id'] for r in offline])),))
            problems=[]
            if host['disk_free']<2*1073741824:
                problems.append('Ổ dữ liệu còn dưới 2 GB')
            if offline:
                problems.append('Mất heartbeat: '+', '.join(r['id'] for r in offline))
            latest=db.execute("SELECT max(observed_at) AS at FROM observations WHERE provider='youtube_api'").fetchone()['at']
            if latest and time.time()-latest.timestamp()>c.POLL*3:
                problems.append('Chưa lấy được mẫu video trong hơn ba chu kỳ')
            backup_at=host['backup'].get('at')
            if backup_at and time.time()-datetime.fromisoformat(backup_at).timestamp()>30*3600:
                problems.append('Backup gần nhất đã quá 30 giờ')
            runtime(db,'health',dict(problems=problems,at=datetime.now(timezone.utc).isoformat()))
            if problems and c.NTFY_TOPIC:
                message='; '.join(problems)
                signature=hashlib.sha256(message.encode()).hexdigest()[:16]
                enqueue(db,'notify',f'health:{signature}:{int(now//7200)}',dict(channel='ntfy',incident=message))
            db.execute("DELETE FROM health_samples WHERE at<now()-(%s*interval '1 day')",(c.RETENTION,))
            previous['health_sample']=now
            runtime(db,'scheduler_last_tick',previous)
        runtime(db,'config',dict(country=c.COUNTRY,poll_seconds=c.POLL,fast_poll_seconds=c.FAST_POLL,fast_video_limit=c.FAST_LIMIT,background_video_limit=c.BACKGROUND_LIMIT,retention_days=c.RETENTION,
            max_posts_per_day=None,write_interval_seconds=0,model=c.MODEL,ntfy_configured=bool(c.NTFY_TOPIC),
            telegram_configured=bool(c.TELEGRAM_TOKEN and c.TELEGRAM_CHAT),
            scope='YouTube Data API + public video pages; not all of YouTube'))
    if newjobs:
        event('scheduler.enqueued',count=len(newjobs),bucket=int(now//c.POLL))

import json
import time
import re
from datetime import datetime,timezone

import httpx
from psycopg.types.json import Jsonb

from . import config as c
from . import ai,source,trends,media,youtube
from .db import connect,enqueue,enqueue_refresh,event,runtime
from .queue import guard,complete

def public_url():
    with connect() as db:
        row=db.execute("SELECT value FROM runtime WHERE key='public_url'").fetchone()
    url=(row['value'].get('url','') if row else '')
    return url if re.fullmatch(r'https://[a-z0-9-]+\.trycloudflare\.com',url) else c.PUBLIC_URL

def store_observation(db,job,item,payload):
    db.execute('''INSERT INTO entities(id,kind,title,url,author,created_at) VALUES(%s,%s,%s,%s,%s,%s)
        ON CONFLICT(id) DO UPDATE SET title=excluded.title,url=excluded.url,author=excluded.author,last_seen=now()''',
        tuple(item[k] for k in ('id','kind','title','url','author','created_at')))
    db.execute('''INSERT INTO observations(entity_id,job_id,country,period,rank,views,lifetime_views,posts,
        engagement,curve,source_updated_at,worker_id,provider,likes,comments,shares)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(entity_id,job_id) DO NOTHING''',
        (item['id'],job['id'],payload['country'],payload['period'],item['rank'],item['views'],item['lifetime_views'],
         item['posts'],item['engagement'],Jsonb(item['curve']),item['source_updated_at'],c.WORKER,
         item.get('provider','creative_center'),item.get('likes'),item.get('comments'),item.get('shares')))

def crawl(job):
    payload=job['payload']
    items,pagination=youtube.collect(payload)
    with connect() as db:
        guard(db,job)
        for item in items:
            store_observation(db,job,item,payload)
            if item.get('cover_url'):
                prior=db.execute('SELECT data IS NOT NULL AS cached,last_attempt_at>now()-interval \'6 hours\' AS recent FROM video_media WHERE entity_id=%s',(item['id'],)).fetchone()
                if not prior or not(prior['cached'] or prior['recent']):
                    cover={key:item.get(key) for key in ('id','cover_url','url','author')}
                    enqueue(db,'cache_cover',f"cover:{item['id']}:{int(time.time()//21600)}",dict(item=cover),priority=-5)
        if job['kind']=='collect':
            runtime(db,f"source:{payload['kind']}:{payload['period']}:{payload.get('order',1)}:{payload.get('category','all')}",dict(count=len(items),pagination=pagination,
                category=payload.get('category'),category_label=source.VIDEO_CATEGORIES.get(payload.get('category'), 'Tất cả'),
                observed_at=datetime.now(timezone.utc).isoformat(),
                source_updated_at=max((i['source_updated_at'] for i in items if i['source_updated_at']),default=None).isoformat()
                    if any(i['source_updated_at'] for i in items) else None))
        from .scheduler import analyze
        if db.execute('SELECT pg_try_advisory_xact_lock(712303) AS ok').fetchone()['ok']:
            analyze(db)
        db.execute("SELECT pg_notify('trend_updates',%s)",(json.dumps(dict(job_id=job['id'],at=time.time())),))
        complete(db,job)
    event('source.collected',job_id=job['id'],kind=job['kind'],count=len(items),period=payload['period'],country=payload['country'],category=payload.get('category'))

def cache_cover(job):
    media.cache_cover(job['payload']['item'])
    with connect() as db:
        guard(db,job);complete(db,job)
        db.execute("SELECT pg_notify('trend_updates','media')")

def already_published(db,job,item):
    rows=db.execute('''SELECT publication_key,evidence FROM posts WHERE publication_key=%s
        OR evidence->'sources' @> ANY(%s::jsonb[])''',
        (job['payload']['publication_key'],[Jsonb([{'entity_id':s['entity_id']}]) for s in item['evidence']['sources']]))
    return any(r['publication_key']==job['payload']['publication_key'] or
               trends.overlapping_sources(item['evidence'],r['evidence']) for r in rows)

def write(job):
    item=trends.publication_item(job['payload']['trend'])
    if item is None:
        with connect() as db:
            guard(db,job);complete(db,job)
        event('publication.skipped',job_id=job['id'],reason='insufficient_distinct_trending_sources')
        return
    with connect() as db:
        if already_published(db,job,item):
            guard(db,job);complete(db,job);return
    if not trends.eligible(item):
        with connect() as db:
            guard(db,job);complete(db,job)
        event('publication.skipped',job_id=job['id'],reason='source_stale_or_insufficient_evidence')
        return
    article,duration,models=ai.generate(item,job.get('last_error'))
    article['topic']=item['topic']
    if not article['publishable']:
        raise ValueError('AI chưa tạo được bài hợp lệ: '+article['editor_note'])
    with connect() as db:
        guard(db,job)
        db.execute('SELECT pg_advisory_xact_lock(712302)')
        if already_published(db,job,item):
            complete(db,job)
            return
        slug=job['payload']['publication_key'].rsplit(':',1)[-1].replace('-','')+'-'+item['id'][:12]
        row=db.execute('''INSERT INTO posts(slug,trend_id,title,summary,body,evidence,model,generation_ms,publication_key)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(publication_key) DO NOTHING RETURNING id''',
            (slug,item['id'],article['title'],article['summary'],Jsonb(article),Jsonb(item['evidence']),c.MODEL,duration,job['payload']['publication_key'])).fetchone()
        runtime(db,'ai',dict(model=c.MODEL,duration_ms=duration,models=models,local=True))
        if row:
            review=article.get('quality_review')
            if review:
                db.execute('''INSERT INTO article_reviews(post_id,reviewer_kind,reviewer,scores,note,body_snapshot,evidence_snapshot)
                    VALUES(%s,'local_ai',%s,%s,%s,%s,%s)''',
                    (row['id'],c.MODEL,Jsonb(review['scores']),'; '.join(review['issues']) or 'Qua bước tự kiểm tra của mô hình.',Jsonb(article),Jsonb(item['evidence'])))
            if c.NTFY_TOPIC:
                enqueue(db,'notify',f"ntfy:post:{row['id']}",dict(post_id=row['id'],channel='ntfy'))
            if c.TELEGRAM_TOKEN and c.TELEGRAM_CHAT:
                enqueue(db,'notify',f"telegram:post:{row['id']}",dict(post_id=row['id'],channel='telegram'))
            db.execute("SELECT pg_notify('trend_updates','publication')")
        complete(db,job)
    event('publication.created' if row else 'publication.duplicate_skipped',job_id=job['id'],slug=slug,model=c.MODEL,generation_ms=duration,gpu=any((m.get('size_vram') or 0)>0 for m in models))

def notify(job):
    payload=job['payload']
    if payload.get('alert_id'):
        with connect() as db:
            alert=db.execute('SELECT * FROM trend_alerts WHERE id=%s',(payload['alert_id'],)).fetchone()
            if not alert:raise ValueError('Trend alert missing')
            if alert['sent_at']:
                guard(db,job);complete(db,job);return
        url=public_url()+'/trends/'+alert['trend_id']
        label='Chủ đề mới trong mẫu' if alert['kind']=='new_topic' else 'Lượt xem tăng trong mẫu theo dõi'
        sources=[s for s in alert['evidence']['sources'] if s.get('provider')=='youtube_api']
        message=label+': '+alert['topic']+'.\nPhạm vi video công khai đang theo dõi; không phải bảng xếp hạng toàn YouTube.\n'+url
        if sources:message+='\nNguồn: '+sources[0]['url']
        with httpx.Client(timeout=25,trust_env=False) as client:
            headers={'Authorization':'Bearer '+c.NTFY_TOKEN} if c.NTFY_TOKEN else {}
            response=client.post(c.NTFY_URL,json=dict(topic=c.NTFY_TOPIC,title='Trend Lab: '+alert['topic'],message=message,click=url,tags=['chart_with_upwards_trend']),headers=headers)
            response.raise_for_status()
            receipt=str(response.json().get('id',''))
        with connect() as db:
            guard(db,job)
            db.execute('UPDATE trend_alerts SET sent_at=now(),receipt=%s WHERE id=%s',(receipt,alert['id']))
            complete(db,job)
            db.execute("SELECT pg_notify('trend_updates','alert')")
        event('trend.alert_sent',job_id=job['id'],alert_id=alert['id'],receipt=receipt)
        return
    if payload.get('incident'):
        with httpx.Client(timeout=25,trust_env=False) as client:
            headers={'Authorization':'Bearer '+c.NTFY_TOKEN} if c.NTFY_TOKEN else {}
            response=client.post(c.NTFY_URL,json=dict(topic=c.NTFY_TOPIC,title='Trend Lab: cảnh báo vận hành',
                message=payload['incident'],click=public_url(),tags=['warning']),headers=headers)
            response.raise_for_status()
        with connect() as db:
            guard(db,job);complete(db,job)
        event('health.notification_sent',job_id=job['id'])
        return
    with connect() as db:
        prior=db.execute('SELECT id FROM notifications WHERE post_id=%s AND channel=%s',(payload['post_id'],payload['channel'])).fetchone()
        if prior:
            guard(db,job);complete(db,job);return
        post=db.execute('SELECT * FROM posts WHERE id=%s',(payload['post_id'],)).fetchone()
    if not post:
        raise ValueError('Notification post missing')
    url=public_url()+'/blog/'+post['slug']
    with httpx.Client(timeout=25,trust_env=False) as client:
        if payload['channel']=='ntfy':
            if not c.NTFY_TOPIC:
                raise ValueError('ntfy topic not configured')
            headers={'Authorization':'Bearer '+c.NTFY_TOKEN} if c.NTFY_TOKEN else {}
            response=client.post(c.NTFY_URL,json=dict(topic=c.NTFY_TOPIC,title=post['title'],
                message=post['summary']+'\n'+url,click=url,tags=['newspaper']),headers=headers)
            response.raise_for_status()
            receipt=str(response.json().get('id',''))
        elif payload['channel']=='telegram':
            if not c.TELEGRAM_TOKEN or not c.TELEGRAM_CHAT:
                raise ValueError('Telegram not configured')
            response=client.post('https://api.telegram.org/bot'+c.TELEGRAM_TOKEN+'/sendMessage',json=dict(
                chat_id=c.TELEGRAM_CHAT,text=post['title']+'\n\n'+post['summary']+'\n'+url,link_preview_options={'is_disabled':True}))
            response.raise_for_status()
            data=response.json()
            if not data.get('ok'):
                raise ValueError('Telegram refused notification')
            receipt=str(data['result']['message_id'])
        else:
            raise ValueError('Unknown notification channel')
    with connect() as db:
        guard(db,job)
        db.execute('INSERT INTO notifications(post_id,channel,receipt) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
                   (post['id'],payload['channel'],receipt))
        complete(db,job)
    # Remote HTTP delivery is at-least-once: a crash after send but before this
    # transaction can duplicate a notification; blog publication stays unique.
    event('notification.sent',job_id=job['id'],post_id=post['id'],channel=payload['channel'],receipt=receipt)

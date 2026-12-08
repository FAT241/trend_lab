import csv
import hashlib
import hmac
import io
import json
import re
import time
import threading
import psycopg
from contextlib import asynccontextmanager
from datetime import datetime,timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import Depends,FastAPI,HTTPException,Query,Request
from fastapi.responses import HTMLResponse,JSONResponse,Response,StreamingResponse,RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials,HTTPBearer
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel,Field
from starlette.concurrency import run_in_threadpool

from . import config as c
from .db import connect,event
from .scheduler import schedule_collection
from .assessment import report,growth_state
from .analytics import aggregate,compare_topics
from . import media
from .quality import snapshot as quality_snapshot
from .nodes import summarize,work_totals
from .detection import scan,THRESHOLDS
from .article_metrics import latest as latest_article_metrics,cover_metrics
from .trends import hashtags

@asynccontextmanager
async def lifespan(app):
    from . import runner
    runner.stop.clear()
    thread=threading.Thread(target=runner.heartbeat,daemon=True)
    thread.start()
    yield
    runner.stop.set()
    thread.join(timeout=2)

app=FastAPI(title='Trend Lab',version='1.0.0',lifespan=lifespan)
root=Path(__file__).parent
templates=Jinja2Templates(directory=root/'templates')
templates.env.filters['number']=lambda n:f'{n:,.0f}'.replace(',','.') if n is not None else '—'
templates.env.globals['thresholds']=THRESHOLDS
templates.env.filters['localtime']=lambda d:d.astimezone(ZoneInfo('Asia/Ho_Chi_Minh')).strftime('%d/%m/%Y %H:%M') if d else 'Chưa có'
templates.env.filters['jsonpretty']=lambda d:json.dumps(d,ensure_ascii=False,indent=2,default=str)
app.mount('/static',StaticFiles(directory=root/'static'),name='static')
bearer=HTTPBearer(auto_error=False)

@app.middleware('http')
async def security_headers(request,call_next):
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Frame-Options']='DENY'
    response.headers['X-Trend-Node']=c.NODE_ID
    if not request.url.path.startswith(('/static','/media','/healthz','/api/events')):
        await run_in_threadpool(record_web_request)
    if request.url.path not in ['/docs','/redoc']:
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if not request.url.path.startswith(('/static','/media/videos/')):
        response.headers['Cache-Control']='no-store'
    return response

def record_web_request():
    try:
        with connect() as db:
            db.execute('''INSERT INTO node_web_counts(node_id,requests) VALUES(%s,1)
                ON CONFLICT(node_id) DO UPDATE SET requests=node_web_counts.requests+1,updated_at=now()''',(c.NODE_ID,))
    except psycopg.Error:
        # Counting must not make an otherwise successful response fail.
        pass

def admin(credentials:HTTPAuthorizationCredentials|None=Depends(bearer)):
    if not c.ADMIN_TOKEN or not credentials or not hmac.compare_digest(credentials.credentials,c.ADMIN_TOKEN):
        raise HTTPException(401,'Cần mã quản trị hợp lệ',headers={'WWW-Authenticate':'Bearer'})

def status_data():
    with connect() as db:
        counts=db.execute('''SELECT
            (SELECT count(*) FROM entities) AS entities,
            (SELECT count(*) FROM observations) AS observations,
            (SELECT count(*) FROM observations WHERE provider='youtube_api') AS live_observations,
            (SELECT count(*) FROM published_posts) AS posts,
            (SELECT count(*) FROM editorial_drafts d WHERE NOT EXISTS(SELECT 1 FROM posts p WHERE p.publication_key=d.publication_key)) AS editorial_drafts,
            (SELECT count(*) FROM jobs WHERE status='pending') AS pending,
            (SELECT count(*) FROM jobs WHERE status='running') AS running,
            (SELECT count(*) FROM jobs WHERE status='dead') AS dead,
            (SELECT min(observed_at) FROM observations) AS first_observation,
            (SELECT max(observed_at) FROM observations) AS last_observation,
            (SELECT max(observed_at) FROM observations WHERE provider='youtube_api') AS last_live_observation,
            (SELECT max(source_updated_at) FROM observations WHERE provider='creative_center') AS source_updated_at,
            pg_database_size(current_database()) AS database_bytes''').fetchone()
        nodes=db.execute("SELECT *,heartbeat_at>now()-interval '45 seconds' AS online FROM workers ORDER BY role,id").fetchall()
        settings={r['key']:dict(value=r['value'],updated_at=r['updated_at']) for r in db.execute("SELECT * FROM runtime WHERE key NOT IN ('provider_next_request')").fetchall()}
        total_jobs=db.execute('SELECT status,count(*) AS count FROM jobs GROUP BY status').fetchall()
        timeline=db.execute("SELECT date_trunc('hour',observed_at) AS hour,count(*) AS count FROM observations WHERE observed_at>now()-interval '24 hours' GROUP BY 1 ORDER BY 1").fetchall()
        crawl_workers=db.execute("SELECT worker_id,count(*) AS count FROM observations GROUP BY worker_id ORDER BY worker_id").fetchall()
        watch=settings.get('fast_watch',{}).get('value',{}).get('targets',[])
        samples=db.execute("SELECT entity_id,max(observed_at) AS at FROM observations WHERE entity_id=ANY(%s) AND provider='youtube_api' GROUP BY entity_id",([r['id'] for r in watch],)).fetchall()
        latest={r['entity_id']:r['at'] for r in samples}
        for target in watch:
            at=latest.get(target['id'])
            target.update(last_sample=at,age_seconds=(datetime.now(timezone.utc)-at).total_seconds() if at else None)
        recent_alerts=db.execute('SELECT id,trend_id,topic,kind,created_at,sent_at FROM trend_alerts ORDER BY id DESC LIMIT 5').fetchall()
        latest_draft=db.execute("SELECT topic,body->>'editor_note' AS reason,created_at FROM editorial_drafts d WHERE NOT EXISTS(SELECT 1 FROM posts p WHERE p.publication_key=d.publication_key) ORDER BY created_at DESC LIMIT 1").fetchone()
    now=datetime.now(timezone.utc)
    last=counts['last_live_observation']
    return dict(at=now,counts=counts,workers=nodes,runtime=settings,jobs=total_jobs,timeline=timeline,
        worker_counts=crawl_workers,live_fresh=bool(last and (now-last).total_seconds()<c.POLL*2),
        poll_seconds=c.POLL,fast_watch=dict(interval_seconds=c.FAST_POLL,targets=watch),alerts=recent_alerts,model=c.MODEL,retention_days=c.RETENTION,
        latest_draft=latest_draft,scope='Mẫu video công khai được tìm từ YouTube Data API; không đại diện toàn bộ YouTube.',
        source_delay='YouTube không cung cấp thời điểm cập nhật bộ đếm trên trang video. Giờ thu thập không phải giờ cập nhật nguồn.')

def trend_rows():
    with connect() as db:
        return db.execute("SELECT * FROM trends WHERE updated_at>now()-interval '2 hours' ORDER BY score DESC LIMIT 40").fetchall()

@app.get('/api/nodes')
def node_status():
    with connect() as db:
        rows=db.execute('''SELECT w.*,j.kind AS job_kind,j.status AS job_status
            FROM workers w LEFT JOIN jobs j ON j.id=w.current_job ORDER BY w.id''').fetchall()
        totals=work_totals(db)
    return dict(at=datetime.now(timezone.utc),served_by=c.NODE_ID,nodes=summarize(rows,totals=totals),
        scope='Tác vụ, mẫu và log đếm trong dữ liệu còn lưu (30 ngày), gồm phần trước khi chia máy. Bài blog giữ lâu dài; lượt web đếm từ khi bật bộ đếm. Máy thực hiện được ghi nhận, kể cả làm thay; không quy đổi số tác vụ thành công sức của thành viên.')

@app.get('/api/videos')
def videos():
    with connect() as db:
        return db.execute('''SELECT DISTINCT ON(e.id) e.id,e.title,e.url,e.author,o.views,o.likes,o.comments,
            o.shares,o.observed_at,o.worker_id FROM entities e JOIN observations o ON e.id=o.entity_id
            WHERE o.provider='youtube_api' ORDER BY e.id,o.observed_at DESC''').fetchall()

@app.get('/api/detection')
def detection_report():
    with connect() as db:
        rows=scan(db)
        coverage=db.execute("""WITH states AS (
            SELECT 0 AS priority, p.id, 'published' AS state, p.slug, NULL::text AS error, p.evidence
            FROM published_posts p
            UNION ALL
            SELECT CASE WHEN j.status='running' THEN 1 WHEN j.status='pending' THEN 2 ELSE 3 END,
                j.id, CASE WHEN j.status='pending' AND j.last_error IS NOT NULL THEN 'retry' ELSE j.status END,
                NULL, left(j.last_error, 250), j.payload->'trend'->'evidence'
            FROM jobs j WHERE j.kind='write' AND j.status IN ('pending','running','dead')
        )
        SELECT DISTINCT ON (source->>'entity_id') source->>'entity_id' AS entity_id,
            state, slug, error, id
        FROM states CROSS JOIN LATERAL jsonb_array_elements(evidence->'sources') source
        WHERE source->>'entity_id'=ANY(%s)
        ORDER BY source->>'entity_id',priority,id DESC""",([row['id'] for row in rows],)).fetchall()
    publication={row['entity_id']:row for row in coverage}
    for row in rows:
        row['publication']=publication.get(row['id'])
    counts={state:sum(r['detection']['state']==state for r in rows) for state in ('watch','candidate','rising_video')}
    return dict(at=datetime.now(timezone.utc),thresholds=THRESHOLDS,counts=counts,videos=rows,
        explanation='Ngưỡng thực nghiệm của nhóm; cần hiệu chỉnh bằng dữ liệu chạy thật. Không phải chứng nhận xu hướng toàn YouTube.')

@app.get('/api/videos/{entity_id}/history')
def history(entity_id:str,limit:int=Query(3000,ge=1,le=10000)):
    with connect() as db:
        return db.execute('''SELECT * FROM (SELECT observed_at,views,likes,comments,shares,worker_id
            FROM observations WHERE entity_id=%s AND provider='youtube_api'
            ORDER BY observed_at DESC LIMIT %s) samples ORDER BY observed_at''',(entity_id,limit)).fetchall()

@app.get('/data',response_class=HTMLResponse)
def data_page(request:Request,page:int=Query(1,ge=1,le=1000000)):
    with connect() as db:
        rows=db.execute("""SELECT * FROM (SELECT DISTINCT ON(e.id) e.id,e.title,e.url,
            o.views,o.likes,o.observed_at,o.worker_id FROM entities e JOIN observations o ON o.entity_id=e.id
            WHERE o.provider='youtube_api' ORDER BY e.id,o.observed_at DESC,o.id DESC) v
            ORDER BY observed_at DESC,id LIMIT 51 OFFSET %s""",((page-1)*50,)).fetchall()
    return templates.TemplateResponse(request=request,name='data.html',context=dict(page='data',videos=rows[:50],page_no=page,has_next=len(rows)>50))

@app.get('/healthz')
def health():
    with connect() as db:
        db.execute('SELECT 1')
    return dict(status='ok')

@app.get('/api/status')
def status():
    return status_data()

@app.get('/api/events')
async def events_stream(request:Request):
    async def stream():
        async with await psycopg.AsyncConnection.connect(c.DB,autocommit=True) as db:
            await db.execute('LISTEN trend_updates')
            yield 'event: ready\ndata: {}\n\n'
            while not await request.is_disconnected():
                received=False
                async for notification in db.notifies(timeout=20,stop_after=1):
                    received=True
                    yield 'event: update\ndata: '+json.dumps(dict(change=notification.payload))+'\n\n'
                if not received:
                    yield ': keepalive\n\n'
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'X-Accel-Buffering':'no'})

@app.get('/api/trends')
def trends():
    return [dict(row,state=growth_state(row['evidence'])) for row in trend_rows()]

@app.get('/api/topic-comparison')
def topic_comparison(hours:int=Query(6,ge=1,le=168)):
    with connect() as db:
        return compare_topics(db,hours)

@app.get('/api/analytics')
def analytics(hours:int=Query(24,ge=1,le=168)):
    with connect() as db:
        return aggregate(db,hours)

@app.get('/trends/{trend_id}',response_class=HTMLResponse)
def trend_detail(request:Request,trend_id:str):
    with connect() as db:
        trend=db.execute('SELECT * FROM trends WHERE id=%s',(trend_id,)).fetchone()
        if not trend:
            raise HTTPException(404,'Không tìm thấy chủ đề')
        related=db.execute('SELECT id,slug,title,published_at FROM published_posts WHERE trend_id=%s ORDER BY published_at DESC LIMIT 5',(trend_id,)).fetchall()
    return templates.TemplateResponse(request=request,name='trend.html',context=dict(page='dashboard',trend=trend,
        state=growth_state(trend['evidence']),related=related))

def decorate_post(post,covers=None):
    post=dict(post)
    evidence=post.get('evidence',{})
    sources=evidence.get('sources',[])
    topic=sources[0]['title'] if sources else 'YouTube'
    post['topic']=post.get('body',{}).get('topic') or (topic if topic.startswith('#') else 'Tín hiệu video')
    tag=post['topic'][1:].casefold() if post['topic'].startswith('#') else ''
    post['growth_sources']={s['entity_id']:s for s in sources if (s.get('detection') or {}).get('state')=='rising_video'
        and (not tag or tag in hashtags(s['title']))}
    post['growth_channels']=len({s['author'] for s in post['growth_sources'].values() if s.get('author')})
    post['tag_report']=bool(tag)
    post['cover']='/static/images/editorial.jpg'
    post['cover_theme']=int(hashlib.sha256(post.get('trend_id',post['slug']).encode()).hexdigest()[:4],16)%3
    post['cover']='/static/images/editorial-2.jpg' if post['cover_theme']==1 else '/static/images/editorial.jpg'
    post['cover_source']=next(((covers or {})[s['entity_id']] for s in sources if s['entity_id'] in (covers or {})),None)
    if post['cover_source']:
        post['cover']='/media/videos/'+post['cover_source']['entity_id'].removeprefix('v:')
    body=post.get('body',{})
    prose=[p['text'] for p in body.get('paragraphs',[])]+[body.get(k,'') for k in ('topic_explanation','research_notes','caveat')]
    prose.extend(' '.join(idea.values()) for idea in body.get('creator_ideas',[]))
    post['read_minutes']=max(1,round(len(' '.join(prose).split())/180))
    post['legacy']=not bool(body.get('topic_explanation'))
    post['state']=growth_state(evidence) if evidence.get('kind') else 'unmeasured'
    return post

@app.get('/media/videos/{video_id}')
def video_cover(video_id:str,request:Request):
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id):
        raise HTTPException(404,'Không có ảnh bìa')
    with connect() as db:
        row=db.execute('SELECT data,mime,sha256 FROM video_media WHERE entity_id=%s AND data IS NOT NULL',('v:'+video_id,)).fetchone()
    if not row:
        raise HTTPException(404,'Chưa lấy được ảnh bìa từ nguồn')
    headers={'Cache-Control':'public, max-age=86400','ETag':'"'+row['sha256']+'"'}
    if request.headers.get('if-none-match')==headers['ETag']:
        return Response(status_code=304,headers=headers)
    return Response(content=bytes(row['data']),media_type=row['mime'],headers=headers)

@app.get('/api/report')
def operational_report():
    with connect() as db:
        return report(db,c.POLL)

@app.get('/api/quality')
def article_quality():
    with connect() as db:
        return quality_snapshot(db)

class ArticleReview(BaseModel):
    post_id:int=Field(gt=0)
    reviewer:str=Field(min_length=2,max_length=80)
    grounding:int=Field(ge=1,le=5)
    clarity:int=Field(ge=1,le=5)
    usefulness:int=Field(ge=1,le=5)
    note:str=Field(min_length=20,max_length=2500)

@app.post('/api/admin/article-reviews',dependencies=[Depends(admin)])
def rate_article(data:ArticleReview):
    from psycopg.types.json import Jsonb
    with connect() as db:
        post=db.execute('SELECT body,evidence FROM posts WHERE id=%s',(data.post_id,)).fetchone()
        if not post:
            raise HTTPException(404,'Không tìm thấy bài viết')
        row=db.execute('''INSERT INTO article_reviews(post_id,reviewer_kind,reviewer,scores,note,body_snapshot,evidence_snapshot)
            VALUES(%s,'human',%s,%s,%s,%s,%s) RETURNING id''',
            (data.post_id,data.reviewer,Jsonb({k:getattr(data,k) for k in ('grounding','clarity','usefulness')}),
             data.note,Jsonb(post['body']),Jsonb(post['evidence']))).fetchone()
    event('article.human_review_saved',post_id=data.post_id,review_id=row['id'])
    return row

@app.get('/report',response_class=HTMLResponse)
def report_page(request:Request):
    with connect() as db:
        data=report(db,c.POLL)
        quality=quality_snapshot(db)
    return templates.TemplateResponse(request=request,name='report.html',context=dict(page='report',report=data,quality=quality))

class Evaluation(BaseModel):
    trend_id:str=Field(max_length=64)
    label:Literal['rising','falling','flat','uncertain']
    note:str=Field(default='',max_length=2000)

@app.post('/api/admin/evaluations',dependencies=[Depends(admin)])
def evaluate(data:Evaluation):
    from psycopg.types.json import Jsonb
    with connect() as db:
        trend=db.execute('SELECT * FROM trends WHERE id=%s',(data.trend_id,)).fetchone()
        if not trend:
            raise HTTPException(404,'Không có chủ đề')
        row=db.execute('''INSERT INTO evaluations(trend_id,topic,predicted,label,evidence,note)
            VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',
            (trend['id'],trend['topic'],growth_state(trend['evidence']),data.label,Jsonb(trend['evidence']),data.note)).fetchone()
    event('evaluation.saved',evaluation_id=row['id'])
    return row

@app.get('/api/admin/drafts',dependencies=[Depends(admin)])
def editorial_drafts():
    with connect() as db:
        return db.execute('SELECT id,topic,body,model,generation_ms,created_at FROM editorial_drafts ORDER BY created_at DESC LIMIT 20').fetchall()

@app.get('/api/posts')
def posts(page:int=Query(1,ge=1,le=1000000)):
    with connect() as db:
        rows=db.execute('SELECT id,slug,title,summary,model,published_at,generation_ms,evidence FROM published_posts ORDER BY published_at DESC,id DESC LIMIT 50 OFFSET %s',((page-1)*50,)).fetchall()
        metrics=cover_metrics(db,rows)
        for row in rows:
            row.pop('evidence')
            row['metrics']=metrics[row['id']]
        return rows

@app.get('/api/logs')
def logs(level:Literal['','INFO','WARNING','ERROR']='',worker:str=Query('',max_length=80),after:int=Query(0,ge=0),node:int=Query(0,ge=0,le=4),page:int=Query(1,ge=1,le=1000000),limit:int=Query(200,ge=1,le=200)):
    with connect() as db:
        return db.execute('''SELECT * FROM events WHERE id>%s AND (%s='' OR level=%s)
            AND (%s='' OR worker_id=%s) AND (%s=0 OR coalesce(details->>'node_id','1')=%s)
            ORDER BY id DESC LIMIT %s OFFSET %s''',(after,level,level,worker,worker,node,str(node),limit,(page-1)*50)).fetchall()

@app.get('/api/observations.csv')
def export():
    fields=['observed_at','entity_id','job_id','title','provider','country','period','rank','views','lifetime_views','likes','comments','shares','worker_id','url']
    def generate():
        stream=io.StringIO()
        writer=csv.DictWriter(stream,fieldnames=fields)
        writer.writeheader()
        yield '\ufeff'+stream.getvalue()
        stream.seek(0);stream.truncate(0)
        with connect() as db,db.cursor(name='csv_export') as cursor:
            cursor.execute('''SELECT o.observed_at,o.entity_id,o.job_id,e.title,o.provider,o.country,o.period,o.rank,
                o.views,o.lifetime_views,o.likes,o.comments,o.shares,o.worker_id,e.url FROM observations o
                JOIN entities e ON e.id=o.entity_id ORDER BY o.id DESC''')
            for row in cursor:
                # A caption must not turn into an executable spreadsheet formula.
                writer.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in row.items()})
                yield stream.getvalue()
                stream.seek(0);stream.truncate(0)
    return StreamingResponse(generate(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="youtube-observations.csv"'})

@app.get('/',response_class=HTMLResponse)
def dashboard(request:Request):
    return templates.TemplateResponse(request=request,name='dashboard.html',context=dict(page='dashboard',status=status_data(),trends=trend_rows()))

@app.get('/blog',response_class=HTMLResponse)
def blog(request:Request,page:int=Query(1,ge=1,le=1000000)):
    with connect() as db:
        rows=db.execute('SELECT * FROM published_posts ORDER BY published_at DESC,id DESC LIMIT 51 OFFSET %s',((page-1)*50,)).fetchall()
        has_next=len(rows)>50
        rows=rows[:50]
        covers=media.covers_for(db,rows)
        metrics=cover_metrics(db,rows)
        for row in rows:
            row['metrics']=metrics[row['id']]
    return templates.TemplateResponse(request=request,name='blog.html',context=dict(page='blog',page_no=page,has_next=has_next,posts=[decorate_post(row,covers) for row in rows]))

@app.get('/blog/{slug}',response_class=HTMLResponse)
def article(request:Request,slug:str):
    with connect() as db:
        post=db.execute('SELECT * FROM posts WHERE slug=%s',(slug,)).fetchone()
        if post:
            canonical=db.execute('SELECT p.slug FROM post_aliases a JOIN posts p ON p.id=a.canonical_id WHERE a.post_id=%s',(post['id'],)).fetchone()
            if canonical:
                return RedirectResponse('/blog/'+canonical['slug'],status_code=307)
        covers=media.covers_for(db,[post]) if post else {}
        live=latest_article_metrics(db,post['evidence']) if post else {}
    if not post:
        raise HTTPException(404,'Không tìm thấy bài viết')
    return templates.TemplateResponse(request=request,name='article.html',context=dict(page='blog',post=decorate_post(post,covers),live=live))

@app.get('/api/posts/{post_id}/metrics')
def article_counters(post_id:int):
    with connect() as db:
        post=db.execute('SELECT evidence FROM posts WHERE id=%s',(post_id,)).fetchone()
        if not post:raise HTTPException(404,'Không tìm thấy bài viết')
        return latest_article_metrics(db,post['evidence'])

@app.get('/logs',response_class=HTMLResponse)
def log_page(request:Request,level:Literal['','INFO','WARNING','ERROR']='',worker:str=Query('',max_length=80),node:int=Query(0,ge=0,le=4),page:int=Query(1,ge=1,le=1000000)):
    rows=logs(level,worker,0,node,page,51)
    return templates.TemplateResponse(request=request,name='logs.html',context=dict(page='logs',page_no=page,has_next=len(rows)>50,status=status(),events=rows[:50],level=level,worker=worker,node=node))

@app.get('/admin',response_class=HTMLResponse)
def admin_page(request:Request):
    return templates.TemplateResponse(request=request,name='admin.html',context=dict(page='admin'))

@app.get('/technology',response_class=HTMLResponse)
def technology(request:Request):
    return templates.TemplateResponse(request=request,name='technology.html',context=dict(page='technology'))

@app.post('/api/admin/trigger-crawl',dependencies=[Depends(admin)])
def trigger():
    # One manual batch per minute prevents repeated clicks from flooding the queue.
    with connect() as db:
        ids=schedule_collection(db,'manual:'+str(int(time.time()//60)))
    event('admin.trigger_crawl',count=len(ids))
    return dict(queued=len(ids))

class WatchSource(BaseModel):
    url:str=Field(min_length=20,max_length=300)
    label:str=Field(default='',max_length=120)
    active:bool=True

def video_url(url):
    value=url.strip().rstrip('/')
    if not re.fullmatch(r'https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}',value):
        raise HTTPException(422,'Dùng URL video đầy đủ dạng https://www.youtube.com/watch?v=VIDEO_ID')
    return value

@app.get('/api/admin/watchlist',dependencies=[Depends(admin)])
def get_watchlist():
    with connect() as db:
        return db.execute('SELECT * FROM watchlist ORDER BY id').fetchall()

@app.post('/api/admin/watchlist',dependencies=[Depends(admin)])
def add_watchlist(data:WatchSource):
    url=video_url(data.url)
    with connect() as db:
        if db.execute('SELECT count(*) AS n FROM watchlist').fetchone()['n']>=20:
            raise HTTPException(409,'Tối đa 20 video theo dõi thêm để giữ tốc độ truy cập thấp')
        row=db.execute('''INSERT INTO watchlist(url,label,active) VALUES(%s,%s,%s)
            ON CONFLICT(url) DO UPDATE SET label=excluded.label,active=excluded.active RETURNING *''',
            (url,data.label,data.active)).fetchone()
    event('admin.watchlist_saved',source_id=row['id'])
    return row

@app.put('/api/admin/watchlist/{ident}',dependencies=[Depends(admin)])
def edit_watchlist(ident:int,data:WatchSource):
    url=video_url(data.url)
    with connect() as db:
        if db.execute('SELECT id FROM watchlist WHERE url=%s AND id<>%s',(url,ident)).fetchone():
            raise HTTPException(409,'URL đã có trong danh sách')
        row=db.execute('UPDATE watchlist SET url=%s,label=%s,active=%s WHERE id=%s RETURNING *',
                       (url,data.label,data.active,ident)).fetchone()
    if not row:
        raise HTTPException(404,'Không tìm thấy nguồn')
    event('admin.watchlist_saved',source_id=ident)
    return row

@app.delete('/api/admin/watchlist/{ident}',dependencies=[Depends(admin)])
def delete_watchlist(ident:int):
    with connect() as db:
        row=db.execute('DELETE FROM watchlist WHERE id=%s RETURNING id',(ident,)).fetchone()
    if not row:
        raise HTTPException(404,'Không tìm thấy nguồn')
    event('admin.watchlist_removed',source_id=ident)
    return dict(deleted=ident)

@app.get('/api/topic-rankings')
def topic_rankings(period:Literal['hour','day','week','month','year']='day',sort:Literal['channels','videos']='channels'):
    windows={'hour':'1 hour','day':'1 day','week':'7 days','month':'1 month','year':'1 year'}
    from .trends import hashtags
    groups={}
    with connect() as db:
        coverage=db.execute("SELECT min(first_seen) AS first_seen,max(last_seen) AS last_seen FROM entities WHERE kind='video'").fetchone()
        videos=db.execute("""SELECT id,title,author,url FROM entities
            WHERE kind='video' AND created_at BETWEEN now()-(%s::interval) AND now()
            ORDER BY created_at DESC,id""",(windows[period],)).fetchall()
    for video in videos:
        for tag in hashtags(video['title']):
            group=groups.setdefault(tag,dict(channels=set(),videos=0,sources=[]))
            group['videos']+=1
            if video['author']:
                group['channels'].add(video['author'])
            if len(group['sources'])<3:
                group['sources'].append(dict(title=video['title'].splitlines()[0],url=video['url']))
    rankings=[dict(topic='#'+tag,channels=len(group['channels']),videos=group['videos'],sources=group['sources'])
              for tag,group in groups.items()]
    secondary='videos' if sort=='channels' else 'channels'
    rankings.sort(key=lambda row:(-row[sort],-row[secondary],row['topic']))
    return dict(coverage=coverage,rankings=rankings[:20])

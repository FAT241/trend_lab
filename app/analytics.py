"""Dashboard aggregates computed exclusively from stored source observations."""
from datetime import datetime,timezone,timedelta

from .assessment import growth_state
from .trends import sponsored_only
from .trends import hashtags,sponsored_caption
from .detection import classify,THRESHOLDS

def compare_topics(db,hours):
    end=datetime.now(timezone.utc)
    middle=end-timedelta(hours=hours)
    start=middle-timedelta(hours=hours)
    rows=db.execute("""WITH readings AS (
        SELECT o.*,observed_at >= %s AS current_period FROM observations o
        WHERE observed_at >= %s AND observed_at <= %s AND provider='youtube_api' AND period=0
    ), last_rows AS (
        SELECT DISTINCT ON(entity_id,current_period) * FROM readings
        ORDER BY entity_id,current_period,observed_at DESC,id DESC
    ) SELECT l.entity_id,e.title,e.author,e.created_at,l.views,l.likes,l.comments,l.observed_at,l.current_period,p.views AS previous_views,
        (l.views-p.views)*3600.0/nullif(extract(epoch from l.observed_at-p.observed_at),0) AS velocity
        FROM last_rows l JOIN entities e ON e.id=l.entity_id
        JOIN LATERAL (SELECT o.views,o.observed_at FROM observations o WHERE o.entity_id=l.entity_id
           AND o.provider='youtube_api' AND o.period=0 AND o.observed_at>=CASE WHEN l.current_period THEN %s ELSE %s END
           AND o.observed_at BETWEEN l.observed_at-interval '2 hours' AND l.observed_at-(%s*interval '1 minute')
           ORDER BY o.observed_at DESC,o.id DESC LIMIT 1) p ON l.views>=p.views""",
        (middle,start,end,middle,start,THRESHOLDS['min_sample_minutes'])).fetchall()
    topics={}
    periods=set()
    for row in rows:
        period='current' if row['current_period'] else 'previous'
        periods.add(period)
        if sponsored_caption(row['title']) or classify(row,row['observed_at'])['state']!='rising_video':
            continue
        for tag in hashtags(row['title']):
            counts=topics.setdefault(tag,dict(current=0,previous=0))
            counts[period]+=1
    first=db.execute("SELECT min(observed_at) AS at FROM observations WHERE provider='youtube_api'").fetchone()['at']
    return dict(start=start,middle=middle,end=end,first_sample=first,measured=sorted(periods),
        topics=[dict(tag='#'+tag,**counts) for tag,counts in topics.items()])

def aggregate(db,hours):
    end=datetime.now(timezone.utc)
    since=end-timedelta(hours=hours)
    first_sample=db.execute('SELECT min(observed_at) AS at FROM observations').fetchone()['at']
    if first_sample and first_sample>since:
        since=first_sample
    bucket=900 if hours<=24 else 3600
    timeline=db.execute('''SELECT floor(extract(epoch FROM observed_at)/%s)::bigint*%s AS timestamp,
        count(*) FILTER(WHERE provider='youtube_api') AS video,
        count(*) FILTER(WHERE provider='creative_center') AS discovery
        FROM observations WHERE observed_at>=%s GROUP BY 1 ORDER BY 1''',(bucket,bucket,since)).fetchall()
    first=int(since.timestamp()//bucket)*bucket
    last=int(end.timestamp()//bucket)*bucket
    known={row['timestamp']:row for row in timeline}
    timeline=[dict(timestamp=t,video=int(known.get(t,{}).get('video',0)),
                   discovery=int(known.get(t,{}).get('discovery',0))) for t in range(first,last+1,bucket)]
    workers=db.execute('''SELECT worker_id,count(*) AS samples,
        count(*) FILTER(WHERE provider='youtube_api') AS video
        FROM observations WHERE observed_at>=%s GROUP BY 1 ORDER BY 1''',(since,)).fetchall()
    jobs=db.execute('''SELECT status,count(*) AS count FROM jobs WHERE created_at>=%s GROUP BY status''',(since,)).fetchall()
    trend_rows=db.execute("SELECT * FROM trends WHERE updated_at>now()-interval '2 hours' ORDER BY score DESC LIMIT 40").fetchall()
    states={key:0 for key in ('rising','falling','flat','unmeasured')}
    ranking=[]
    for row in trend_rows:
        if sponsored_only(row['evidence']):continue
        state=growth_state(row['evidence']);states[state]+=1
        evidence=row['evidence']
        ranking.append(dict(id=row['id'],topic=row['topic'],score=row['score'],state=state,
            basis=row['basis'],source_count=len(evidence['sources']),kind=evidence['kind'],
            growth=evidence.get('daily_growth_pct') if evidence['kind']=='hashtag' else evidence.get('observed_growth_pct_per_hour'),
            curve=evidence.get('curve',[])))
    changes=db.execute('''WITH samples AS (
        SELECT entity_id,observed_at,views,lag(views) OVER(PARTITION BY entity_id ORDER BY observed_at,id) AS previous
        FROM observations WHERE provider='youtube_api' AND observed_at>=%s)
        SELECT count(*) FILTER(WHERE previous IS NOT NULL) AS comparisons,
        count(*) FILTER(WHERE views<>previous) AS changed,
        coalesce(sum(greatest(0,views-previous)) FILTER(WHERE previous IS NOT NULL),0) AS positive_view_delta
        FROM samples''',(since,)).fetchone()
    return dict(at=end,hours=hours,display_from=since,bucket_seconds=bucket,timeline=timeline,workers=workers,
                jobs=jobs,states=states,ranking=ranking,changes=changes)

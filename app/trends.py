import hashlib
import math
import re
import json
from collections import defaultdict
from datetime import datetime, timezone
from . import config as c
from .detection import classify,topic_state,THRESHOLDS

GENERIC = {'fyp','foryou','foryoupage','viral','xuhuong','tiktok','fy','fypシ','trending','xuhuongyoutube','youtubeshorts','shorts','viralvideo'}

def sponsored_caption(caption):
    text=re.sub(r'[\W_]+','',caption.casefold())
    return any(marker in text for marker in ('taitro','tàitrợ','hoptac','hợptác','sponsored','paidpartnership','quảngcáo','quangcao','tvc'))

def content_fingerprint(evidence):
    sources=[{k:v for k,v in source.items() if k!='observed_at'} for source in evidence['sources']]
    sources.sort(key=lambda s:s['entity_id'])
    content=dict(sources=sources,curve=evidence.get('curve',[]))
    return hashlib.sha256(json.dumps(content,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def editorial_sources(evidence):
    return [s for s in evidence.get('sources',[]) if s.get('provider')=='youtube_api'
        and not s.get('sponsorship_disclosed',False) and not sponsored_caption(s.get('title',''))
        and len(re.sub(r'#\w+','',s.get('title','')).strip())>=28]

def sponsored_only(evidence):
    videos=[s for s in evidence.get('sources',[]) if s.get('provider')=='youtube_api']
    return bool(videos) and all(s.get('sponsorship_disclosed') or sponsored_caption(s.get('title','')) for s in videos)

def editorial_fingerprint(evidence):
    # Counter changes alone do not create another article about the same caption.
    sources=sorted((dict(entity_id=s['entity_id'],title=s['title']) for s in editorial_sources(evidence)),key=lambda s:s['entity_id'])
    return hashlib.sha256(json.dumps(sources,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def overlapping_sources(evidence, previous):
    def covered(data):
        return {s['entity_id'] for s in editorial_sources(data) if data.get('spread')
                or (s.get('detection') or {}).get('state')=='rising_video'}
    current,earlier = covered(evidence),covered(previous)
    # A changing source list for the same story does not warrant another article.
    return bool(current and earlier and (current <= earlier or len(current & earlier) / len(current | earlier) >= 0.65))

def publication_item(item):
    evidence=item['evidence']
    sources=editorial_sources(evidence)
    rising={s['entity_id']:s for s in sources if (s.get('detection') or {}).get('state')=='rising_video'}
    if evidence.get('spread'):
        return dict(item,evidence=dict(evidence,sources=sources)) if len({s['author'] for s in sources if s.get('author')})>=3 else None
    if item['topic'].startswith('#') and item.get('basis')!='single_video':
        rising={key:s for key,s in rising.items() if item['topic'][1:].casefold() in hashtags(s['title'])}
        if len(rising)<THRESHOLDS['min_videos_for_hashtag'] or len({s['author'] for s in rising.values() if s.get('author')})<THRESHOLDS['min_authors_for_topic']:
            return None
    elif len(rising)!=1:
        return None
    chosen=list(rising.values())
    rates=[s['detection'].get('measured_views_per_hour') or 0 for s in chosen]
    views=sum(s.get('views') or 0 for s in chosen)
    evidence=dict(evidence,sources=chosen,authors=len({s['author'] for s in chosen if s.get('author')}),
        video_count=len(chosen),total_period_views=views,observed_velocity_per_hour=sum(rates),
        observed_growth_pct_per_hour=sum(rates)*100/views if views else None)
    if len(chosen)==1:
        s=chosen[0]
        if views<THRESHOLDS['single_views']:
            return None
        title=re.sub(r'#\w+','',s['title'].splitlines()[0]).strip(' |–-')
        evidence['explanation']='Tốc độ tăng lượt xem được đo qua các lần lấy mẫu của riêng video này.'
        return dict(item,id=topic_id(s['entity_id']),topic=title or 'Video đang tăng lượt xem',basis='single_video',evidence=evidence)
    return dict(item,evidence=evidence)

def topic_id(topic):
    return hashlib.sha256(topic.casefold().encode()).hexdigest()[:24]

def hashtags(caption):
    return sorted({m.casefold() for m in re.findall(r'#(\w{2,80})', caption, re.UNICODE)
                   if m.casefold() not in GENERIC})[:15]

def score(rank, views, growth=None):
    """Own heuristic, not a YouTube score: rank 0..40, volume 0..30, growth 0..30."""
    rank_part = 40 / math.sqrt(max(1, rank))
    volume_part = min(30, 4 * math.log10(max(1, views)))
    growth_part = min(30, max(0, growth or 0) * 0.3)
    return round(min(100, rank_part + volume_part + growth_part), 2)

def evidence_for(row):
    return dict(entity_id=row['id'], title=row['title'], url=row['url'], author=row.get('author'),
                created_at=row['created_at'].isoformat() if row.get('created_at') else None,
                detection=classify(dict(row,sponsorship_disclosed=sponsored_caption(row['title']))) if row['provider']=='youtube_api' else None,
                sponsorship_disclosed=sponsored_caption(row['title']),
                rank=row['rank'], views=row['views'], lifetime_views=row.get('lifetime_views'),
                provider=row['provider'], likes=row.get('likes'),comments=row.get('comments'),shares=row.get('shares'),
                posts=row.get('posts'), observed_at=row['observed_at'].isoformat(),
                source_updated_at=row['source_updated_at'].isoformat() if row['source_updated_at'] else None,
                period=row['period'], country=row['country'])

def candidates(rows):
    result = []
    groups = defaultdict(list)
    for row in rows:
        if row['kind'] == 'hashtag':
            curve = row['curve']
            growth = None
            if len(curve) >= 2 and curve[-2]['value'] >= 5:
                growth = round((curve[-1]['value'] - curve[-2]['value']) / curve[-2]['value'] * 100, 2)
            result.append(dict(id=topic_id(row['title']), topic=row['title'],
                score=score(row['rank'],row['views'],growth), basis='daily_popularity' if growth is not None else 'source_rank',
                evidence=dict(kind='hashtag', sources=[evidence_for(row)], curve=curve,
                    daily_growth_pct=growth, observed_velocity_per_hour=None,
                    explanation='Điểm riêng của nhóm từ thứ hạng, quy mô và biến động chỉ số phổ biến theo ngày. Không phải xu hướng toàn YouTube.')))
        else:
            for tag in hashtags(row['title']):
                groups[tag].append(row)
    for tag, items in groups.items():
        # Keep rising videos and several independent channels in the limited evidence list.
        confirmed=[r for r in items if r['provider']=='youtube_api' and not sponsored_caption(r['title'])
                   and classify(r)['state']=='rising_video']
        representatives={r['author']:r for r in confirmed if r.get('author')}
        ordered={r['id']:r for r in [*representatives.values(),*confirmed,*items]}
        authors = len({item['author'] for item in items if item.get('author')})
        total = sum(item['views'] for item in items)
        # Lifetime counters are compared on the same video; rolling window counts aren't velocity.
        velocities = [float(r['velocity']) for r in items if r.get('velocity') is not None]
        measured_views=sum(r['lifetime_views'] for r in items if r.get('velocity') is not None and r.get('lifetime_views') is not None)
        growth_per_hour=round(sum(velocities)/max(1,measured_views)*100,4) if velocities else None
        result.append(dict(id=topic_id('#'+tag), topic='#'+tag,
            score=score(min(r['rank'] for r in items),total,growth_per_hour), basis='observed_growth' if velocities else 'source_rank',
            evidence=dict(kind='video_topic', sources=[evidence_for(r) for r in list(ordered.values())[:6]],
                authors=authors, video_count=len(items), total_period_views=total,
                observed_velocity_per_hour=round(sum(velocities),2) if velocities else None,
                observed_growth_pct_per_hour=growth_per_hour,
                daily_growth_pct=None, curve=[],
                explanation='Hashtag từ caption video công khai; bộ đếm được đọc lại từ trang video. Tốc độ tăng chỉ so sánh cùng video, cùng nguồn.')))
    for row in rows:
        if row['kind']=='video' and (not hashtags(row['title']) or classify(row)['state']=='rising_video'):
            result.append(dict(id=topic_id(row['id']),topic=row['title'].splitlines()[0][:120],score=score(row['rank'],row['views']),basis='single_video',
                evidence=dict(kind='video_topic',sources=[evidence_for(row)],authors=1,video_count=1,
                    observed_growth_pct_per_hour=None,curve=[],explanation='Nội dung video trong mẫu nguồn; chưa chứng minh xu hướng toàn nền tảng.')))
    # Prefer directly remeasured video evidence over an older aggregate report.
    unique = {}
    for item in result:
        prior=unique.get(item['id'])
        if prior is None or (item['basis']=='observed_growth' and prior['basis']!='observed_growth'):
            unique[item['id']]=item
    return sorted(unique.values(), key=lambda r:r['score'], reverse=True)

def spreading_topics(rows, now):
    """Compare distinct uploads in two consecutive two-hour windows."""
    groups = defaultdict(list)
    for row in rows:
        created = row.get('created_at')
        title = row['title'].splitlines()[0]
        if not created or not row.get('author') or sponsored_caption(row['title']):
            continue
        age = (now-created).total_seconds()
        if not 0 <= age < 14400 or len(title.strip()) < 28:
            continue
        words = re.findall(r'[^\W\d_]+', re.sub(r'#\w+', '', title.casefold()))
        phrases = {' '.join(words[i:i+n]) for n in (3,4,5) for i in range(len(words)-n+1)}
        for phrase in phrases:
            groups[phrase].append((row, age < 7200))
    ranked = []
    for phrase, samples in groups.items():
        recent = [row for row, current in samples if current]
        previous = [row for row, current in samples if not current]
        channels = {row['author'] for row in recent}
        if len(channels) >= 3 and len(recent) >= max(3, 2*len(previous)):
            ranked.append((phrase, recent, previous, channels))
    selected = []
    covered = []
    for phrase, recent, previous, channels in sorted(
            ranked, key=lambda x: (-len(x[3]), -len(x[1]), -len(x[0].split()), x[0])):
        ids = {row['id'] for row in recent}
        if any(len(ids & prior) >= min(len(ids), len(prior)) * .6 for prior in covered):
            continue
        covered.append(ids)
        representatives = {}
        for row in sorted(recent, key=lambda row: row['created_at'], reverse=True):
            representatives.setdefault(row['author'], row)
        sources = [evidence_for(row) for row in list(representatives.values())[:5]]
        spread = dict(recent_videos=len(recent),previous_videos=len(previous),
                      channels=len(channels),previous_channels=len({row["author"] for row in previous}),window_hours=2)
        selected.append(dict(id=topic_id('spread:'+phrase), topic=phrase, score=min(100,50+5*len(channels)),
            basis='topic_spread', evidence=dict(kind='video_topic',sources=sources,curve=[], spread=spread,
                authors=len(channels),video_count=len(recent),total_period_views=sum(row['views'] for row in recent),
                explanation='Cụm từ xuất hiện trong tiêu đề của nhiều kênh. Tín hiệu là số video mới theo giờ đăng trong mẫu thu thập.')))
    return selected


def eligible(item, now=None):
    now = now or datetime.now(timezone.utc)
    evidence = item['evidence']
    if not editorial_sources(evidence):
        return False
    if not evidence.get('spread') and topic_state(editorial_sources(evidence)) not in ('rising_video','rising_topic'):
        return False
    for source in evidence['sources']:
        if source.get('provider') == 'youtube_api':
            if (now-datetime.fromisoformat(source['observed_at'])).total_seconds()>3600:
                return False
            continue
        updated = source.get('source_updated_at')
        if not updated or (now-datetime.fromisoformat(updated)).total_seconds() > 7*86400:
            return False
    return True

def load_candidates(db):
    rows = db.execute('''SELECT DISTINCT ON (e.id) e.*, o.rank,o.views,o.lifetime_views,o.posts,o.likes,o.comments,o.shares,o.provider,
        o.engagement,o.curve,o.observed_at,o.source_updated_at,o.country,o.period,previous.lifetime_views AS previous_views,
        CASE WHEN previous.lifetime_views IS NOT NULL AND o.lifetime_views >= previous.lifetime_views
             THEN (o.lifetime_views-previous.lifetime_views)*3600.0/
                  NULLIF(extract(epoch FROM o.observed_at-previous.observed_at),0) END AS velocity
        FROM entities e JOIN observations o ON o.entity_id=e.id
        LEFT JOIN LATERAL (
          SELECT p.lifetime_views,p.observed_at FROM observations p
          WHERE p.entity_id=o.entity_id AND p.period=o.period AND p.country=o.country AND p.provider=o.provider
            AND p.observed_at <= o.observed_at-(%s*interval '1 second')
            AND p.observed_at >= o.observed_at-interval '2 hours'
          ORDER BY p.observed_at DESC LIMIT 1
        ) previous ON true
        WHERE ((e.kind='hashtag' AND o.period=7 AND o.provider='creative_center')
          OR (e.kind='video' AND o.provider='youtube_api'))
          AND o.observed_at>now()-interval '2 hours'
        ORDER BY e.id,o.observed_at DESC''',(THRESHOLDS['min_sample_minutes']*60,)).fetchall()
    return spreading_topics(rows, datetime.now(timezone.utc)) + candidates(rows)

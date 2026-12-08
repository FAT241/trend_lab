"""Explicit project thresholds, not YouTube's official trending classification."""
from datetime import datetime,timezone

THRESHOLDS=dict(max_age_hours=240,min_views=10000,min_average_views_per_hour=500,
    min_measured_views_per_hour=1000,min_growth_percent_per_hour=10,
    min_acceleration_ratio=1.5,min_authors_for_topic=3,min_videos_for_hashtag=5,
    single_views=100000,large_views=300000,large_velocity=2000,large_growth=1,
    engaged_velocity=1500,engaged_growth=2,engaged_percent=1,min_sample_minutes=15)

def classify(row,now=None):
    now=now or datetime.now(timezone.utc)
    created=row.get('created_at')
    if isinstance(created,str):created=datetime.fromisoformat(created)
    views=row.get('lifetime_views') or row.get('views') or 0
    engagement=sum(row.get(k) or 0 for k in ('likes','comments','shares'))/max(1,views)
    age=(now-created).total_seconds()/3600 if created else None
    average=views/max(.25,age) if age is not None and age>=0 else None
    velocity=float(row['velocity']) if row.get('velocity') is not None else None
    baseline=row.get('previous_views')
    growth=velocity/max(1,baseline if baseline is not None else views)*100 if velocity is not None else None
    acceleration=velocity/max(1,average) if velocity is not None and average is not None else None
    reasons=[]
    if row.get('sponsorship_disclosed'):reasons.append('Caption có dấu hiệu tài trợ hoặc quảng cáo')
    if age is None or age<0:reasons.append('Chưa xác định được thời gian đăng hợp lệ')
    elif age>THRESHOLDS['max_age_hours']:reasons.append('Video đã vượt cửa sổ theo dõi 10 ngày')
    if views<THRESHOLDS['min_views']:reasons.append('Chưa đạt 10.000 lượt xem')
    if average is None or average<THRESHOLDS['min_average_views_per_hour']:reasons.append('View trung bình theo tuổi video dưới 500 mỗi giờ')
    state='watch'
    if not reasons:
        state='candidate'
        signals=[]
        if velocity is not None and velocity>=THRESHOLDS['min_measured_views_per_hour'] and (
            growth>=THRESHOLDS['min_growth_percent_per_hour'] or acceleration>=THRESHOLDS['min_acceleration_ratio']):
            signals.append('Tăng nhanh so với quy mô hoặc tuổi video')
        if views>=THRESHOLDS['large_views'] and velocity is not None and velocity>=THRESHOLDS['large_velocity'] and growth>=THRESHOLDS['large_growth']:
            signals.append('Video có độ phủ lớn và vẫn tăng rõ qua các mẫu')
        if (views>=THRESHOLDS['single_views'] and velocity is not None and velocity>=THRESHOLDS['engaged_velocity']
            and growth>=THRESHOLDS['engaged_growth'] and row.get('likes') is not None and row.get('comments') is not None
            and engagement*100>=THRESHOLDS['engaged_percent']):
            signals.append('Lượt xem tăng kèm tương tác công khai')
        if signals:
            state='rising_video'
            reasons.extend(signals)
        elif velocity is None:reasons.append('Chờ lần đo tiếp theo để xác nhận tốc độ tăng')
        else:reasons.append('Tốc độ tăng đo được chưa đạt ngưỡng')
    return dict(state=state,age_hours=round(age,2) if age is not None else None,
        views=views,likes=row.get('likes'),comments=row.get('comments'),shares=row.get('shares'),
        engagement_percent=round(engagement*100,2),average_views_per_hour=round(average,2) if average is not None else None,
        measured_views_per_hour=round(velocity,2) if velocity is not None else None,
        growth_percent_per_hour=round(growth,2) if growth is not None else None,
        acceleration_ratio=round(acceleration,2) if acceleration is not None else None,reasons=reasons)

def topic_state(sources):
    rising=[s for s in sources if s.get('detection',{}).get('state')=='rising_video']
    authors={s.get('author') for s in rising if s.get('author')}
    if len(authors)>=THRESHOLDS['min_authors_for_topic']:return 'rising_topic'
    if rising:return 'rising_video'
    if any(s.get('detection',{}).get('state')=='candidate' for s in sources):return 'candidate'
    return 'watch'

def scan(db):
    rows=db.execute("""WITH latest AS (
        SELECT DISTINCT ON(e.id) e.*,o.observed_at,o.views,o.lifetime_views,o.likes,o.comments,o.shares
        FROM entities e JOIN observations o ON o.entity_id=e.id
        WHERE o.provider='youtube_api' AND o.observed_at>now()-interval '2 hours'
        ORDER BY e.id,o.observed_at DESC)
        SELECT latest.*,p.lifetime_views AS previous_views,CASE WHEN latest.lifetime_views>=p.lifetime_views THEN
          (latest.lifetime_views-p.lifetime_views)*3600.0/nullif(extract(epoch FROM latest.observed_at-p.observed_at),0) END AS velocity
        FROM latest LEFT JOIN LATERAL (
          SELECT lifetime_views,observed_at FROM observations
          WHERE entity_id=latest.id AND provider='youtube_api' AND period=0
            AND observed_at<=latest.observed_at-(%s * interval '1 minute')
            AND observed_at>=latest.observed_at-interval '2 hours'
          ORDER BY observed_at DESC LIMIT 1) p ON true ORDER BY latest.created_at DESC NULLS LAST""",(THRESHOLDS['min_sample_minutes'],)).fetchall()
    from .trends import sponsored_caption
    return [dict(id=r['id'],title=r['title'],url=r['url'],author=r['author'],created_at=r['created_at'],
        observed_at=r['observed_at'],detection=classify(dict(r,sponsorship_disclosed=sponsored_caption(r['title'])))) for r in rows]

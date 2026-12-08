"""Measured operations and human evaluation; never invent ground truth."""
from datetime import datetime,timezone

def growth_state(evidence):
    key='daily_growth_pct' if evidence['kind']=='hashtag' else 'observed_growth_pct_per_hour'
    growth=evidence.get(key)
    if growth is None:
        return 'unmeasured'
    if growth>0:
        return 'rising'
    if growth<0:
        return 'falling'
    return 'flat'

def report(db,poll_seconds):
    summary=db.execute('''SELECT min(observed_at) AS first_sample,max(observed_at) AS last_sample,
        count(*) AS samples,count(DISTINCT entity_id) AS entities,
        count(*) FILTER(WHERE provider='youtube_api') AS video_samples FROM observations''').fetchone()
    days=db.execute('''SELECT (observed_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS day,
        count(*) AS samples,count(DISTINCT entity_id) AS entities,
        count(DISTINCT floor(extract(epoch FROM observed_at)/%s)) AS active_buckets
        FROM observations GROUP BY 1 ORDER BY 1''',(poll_seconds,)).fetchall()
    jobs=db.execute('''SELECT kind,count(*) AS total,count(*) FILTER(WHERE status='done') AS completed,
        count(*) FILTER(WHERE status='dead') AS exhausted,
        count(*) FILTER(WHERE attempts>1) AS retried FROM jobs GROUP BY kind ORDER BY kind''').fetchall()
    changes=db.execute('''WITH samples AS (
        SELECT entity_id,views,likes,comments,shares,observed_at,
        lag(views) OVER w AS previous_views,lag(likes) OVER w AS previous_likes,
        lag(comments) OVER w AS previous_comments,lag(shares) OVER w AS previous_shares,
        lag(observed_at) OVER w AS previous_at FROM observations
        WHERE provider='youtube_api' WINDOW w AS (PARTITION BY entity_id ORDER BY observed_at,id))
        SELECT count(*) FILTER(WHERE previous_at IS NOT NULL) AS comparisons,
        count(*) FILTER(WHERE views<>previous_views OR likes<>previous_likes OR comments<>previous_comments OR shares<>previous_shares) AS changed,
        max(extract(epoch FROM observed_at-previous_at)) AS maximum_gap_seconds FROM samples''').fetchone()
    labels=db.execute('''SELECT count(*) AS labelled,
        count(*) FILTER(WHERE predicted='rising') AS predicted_positive,
        count(*) FILTER(WHERE predicted='rising' AND label='rising') AS true_positive
        FROM evaluations WHERE label<>'uncertain' ''').fetchone()
    precision=labels['true_positive']/labels['predicted_positive'] if labels['predicted_positive'] else None
    discovery=db.execute('''SELECT coalesce(j.payload->>'category','all') AS category,
        count(DISTINCT o.entity_id) FILTER(WHERE e.kind='video') AS videos,
        count(*) AS samples,max(o.observed_at) AS latest
        FROM observations o JOIN jobs j ON j.id=o.job_id JOIN entities e ON e.id=o.entity_id
        WHERE j.kind='collect' GROUP BY 1 ORDER BY 1''').fetchall()
    return dict(measured_at=datetime.now(timezone.utc),summary=summary,days=days,jobs=jobs,changes=changes,
        discovery=discovery,
        evaluation=dict(**labels,precision=precision,recall=None,
            note='Đánh giá thủ công trên các mẫu được gán nhãn; chưa phải benchmark độc lập. Không tính recall vì chưa có tập xu hướng đầy đủ.'),
        note='Khoảng thời gian có mẫu không phải uptime liên tục. Active buckets đo có dữ liệu trong các ô thời gian; không chứng minh nguồn cập nhật mỗi chu kỳ.')

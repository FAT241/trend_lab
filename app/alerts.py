"""Bounded source alerts that do not wait for AI or blog publication."""
from psycopg.types.json import Jsonb
from . import config as c
from .db import enqueue
from .trends import sponsored_only
from .detection import topic_state

def maybe_alert(db,item,previous):
    if not c.NTFY_TOPIC or sponsored_only(item['evidence']):
        return None
    sources=[s for s in item['evidence']['sources'] if s.get('provider')=='youtube_api']
    if not sources:return None
    if not item['evidence'].get('spread') and topic_state(sources) not in ('rising_video','rising_topic'):return None
    previous_sources=previous['evidence'].get('sources',[]) if previous else []
    kind='new_topic' if previous is None else 'rising' if not previous['evidence'].get('spread') and topic_state(previous_sources) not in ('rising_video','rising_topic') else None
    if not kind:return None
    if db.execute("SELECT id FROM trend_alerts WHERE trend_id=%s AND created_at>now()-interval '6 hours' LIMIT 1",(item['id'],)).fetchone():
        return None
    # One analysis transaction owns the scheduler advisory lock; the global cap
    # prevents a new discovery batch from generating a notification storm.
    if db.execute("SELECT count(*) AS n FROM trend_alerts WHERE created_at>now()-interval '1 hour'").fetchone()['n']>=3:
        return None
    row=db.execute('''INSERT INTO trend_alerts(trend_id,topic,kind,evidence) VALUES(%s,%s,%s,%s) RETURNING id''',
        (item['id'],item['topic'],kind,Jsonb(item['evidence']))).fetchone()
    enqueue(db,'notify','ntfy:trend:'+str(row['id']),dict(alert_id=row['id'],channel='ntfy'),priority=20)
    return row['id']

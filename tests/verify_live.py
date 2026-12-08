"""Read-only checks of real collection and server-sent updates on the running VM."""
import json,time
import httpx
from app.db import connect

def verify():
    started=time.monotonic()
    with httpx.Client(base_url='http://web:8080',timeout=30,trust_env=False) as client:
        status=client.get('/api/status').json()
        assert status['fast_watch']['interval_seconds']>=120
        assert len(status['fast_watch']['targets'])<=5
        received=False
        with client.stream('GET','/api/events') as response:
            response.raise_for_status()
            assert response.headers['content-type'].startswith('text/event-stream')
            for line in response.iter_lines():
                if line=='event: update':received=True;break
                if time.monotonic()-started>70:break
        assert received,'No real update received in observation window'
        print('SSE_REAL_UPDATE_SECONDS',round(time.monotonic()-started,3))
    with connect() as db:
        gaps=db.execute("""WITH samples AS (
          SELECT o.entity_id,o.observed_at,lag(o.observed_at) OVER(PARTITION BY o.entity_id ORDER BY o.observed_at) AS previous
          FROM observations o JOIN jobs j ON j.id=o.job_id
          WHERE o.provider='tiktok_video_page' AND j.priority=10 AND o.observed_at>now()-interval '20 minutes')
          SELECT entity_id,count(*) AS samples,min(observed_at) AS first,max(observed_at) AS latest,
          min(extract(epoch FROM observed_at-previous)) AS minimum_gap_seconds,
          max(extract(epoch FROM observed_at-previous)) AS maximum_gap_seconds
          FROM samples GROUP BY entity_id ORDER BY entity_id""").fetchall()
        alerts=db.execute("SELECT id,topic,created_at,sent_at,extract(epoch FROM sent_at-created_at) AS processing_delivery_seconds FROM trend_alerts ORDER BY id DESC LIMIT 5").fetchall()
        backlog=db.execute("SELECT kind,priority,status,count(*) AS n FROM jobs WHERE status IN ('pending','running','dead') GROUP BY 1,2,3 ORDER BY 2 DESC,1").fetchall()
        errors=db.execute("SELECT event,details FROM events WHERE level='ERROR' AND at>now()-interval '10 minutes' ORDER BY at DESC LIMIT 5").fetchall()
    print(json.dumps(dict(fast_samples=gaps,alerts=alerts,backlog=backlog,recent_errors=errors),ensure_ascii=False,default=str,indent=2))

if __name__=='__main__':verify()

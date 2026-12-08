import uuid

from . import config as c
from .db import connect

class LeaseLost(RuntimeError):
    pass

def claim(kinds):
    token = uuid.uuid4().hex
    with connect() as db:
        return db.execute('''UPDATE jobs SET status='running',attempts=attempts+1,
            worker_id=%s,lease_token=%s,lease_until=now()+CASE WHEN kind='write' THEN interval '5 minutes' ELSE interval '90 seconds' END
            WHERE id=(SELECT id FROM jobs candidate WHERE kind=ANY(%s)
              AND attempts<max_attempts AND available_at<=now()
              AND (status='pending' OR (status='running' AND lease_until<now()))
              AND (%s<>'1' OR NOT EXISTS (
                SELECT 1 FROM workers preferred WHERE preferred.heartbeat_at>now()-interval '45 seconds'
                AND ((candidate.kind IN ('collect','refresh_video') AND preferred.meta->>'node_id' IN ('2','3','4'))
                  OR preferred.meta->>'node_id'=CASE candidate.kind WHEN 'cache_cover' THEN '3' WHEN 'notify' THEN '4' END)
                AND preferred.role=CASE candidate.kind WHEN 'collect' THEN 'crawler'
                  WHEN 'refresh_video' THEN 'crawler' WHEN 'cache_cover' THEN 'media' WHEN 'notify' THEN 'notifier' END
                AND (candidate.kind NOT IN ('collect','refresh_video') OR
                  coalesce(preferred.meta->>'crawler_mode','all') IN ('all',CASE candidate.kind WHEN 'collect' THEN 'discovery' ELSE 'video' END))))
              ORDER BY priority DESC,available_at,id FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING *''',(c.WORKER,token,kinds,c.NODE_ID)).fetchone()

def guard(db,job):
    if not db.execute("SELECT id FROM jobs WHERE id=%s AND status='running' AND lease_token=%s AND lease_until>now() FOR UPDATE",
                      (job['id'],job['lease_token'])).fetchone():
        raise LeaseLost('Task lease expired or was reassigned; no stale write allowed')

def complete(db,job):
    db.execute("UPDATE jobs SET status='done',completed_at=now(),lease_until=NULL WHERE id=%s AND lease_token=%s",
               (job['id'],job['lease_token']))

def defer_writer_connection(job,error):
    with connect() as db:
        db.execute("""UPDATE jobs SET status='pending',attempts=attempts-1,last_error=%s,
            available_at=now()+interval '15 seconds',lease_until=NULL,lease_token=NULL,worker_id=NULL
            WHERE id=%s AND lease_token=%s AND status='running' AND kind='write'""",
            (error[:2000],job['id'],job['lease_token']))

def fail(job,error):
    delay = min(3600,30 * 2**min(7,job['attempts']))
    with connect() as db:
        db.execute('''UPDATE jobs SET status=CASE WHEN attempts>=max_attempts THEN 'dead' ELSE 'pending' END,
            last_error=%s,available_at=now()+(%s * interval '1 second'),lease_until=NULL
            WHERE id=%s AND lease_token=%s AND status='running' ''',
            (error[:2000],delay,job['id'],job['lease_token']))

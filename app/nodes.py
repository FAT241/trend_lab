"""Machine states come from application heartbeats, not assumed VPN connectivity."""
from datetime import datetime,timezone

PLAN=[(1,'Lê Nhuận Phát','Điều phối, PostgreSQL, AI RTX 4060 và Cloudflare'),
      (2,'Uyển Nhi','Cùng tìm và theo dõi video; giám sát vận hành'),
      (3,'Nguyễn Vũ Hải Như','Cùng tìm và theo dõi video; tải ảnh nguồn'),
      (4,'Đàm Văn Nguyên','Cùng tìm và theo dõi video; web, API và ntfy')]
TASKS={'collect':'Tìm video và hashtag mới','refresh_video':'Đọc bộ đếm video',
       'write':'Viết và kiểm tra bài bằng AI local','notify':'Gửi thông báo','cache_cover':'Tải ảnh video'}

def work_totals(db):
    totals={str(n):dict(completed=0,samples=0,posts=0,notifications=0,retries=0,dead=0,requests=0,kinds={}) for n,_,_ in PLAN}
    jobs=db.execute("""SELECT coalesce(w.meta->>'node_id','1') AS node,j.kind,
        count(*) FILTER(WHERE j.status='done') AS completed,
        count(*) FILTER(WHERE j.status='dead') AS dead
        FROM jobs j LEFT JOIN workers w ON w.id=j.worker_id GROUP BY 1,2""").fetchall()
    for row in jobs:
        if row['node'] not in totals:continue
        target=totals[row['node']]
        for key in ('completed','dead'):target[key]+=row[key]
        target['kinds'][row['kind']]=row['completed']
    queries={
      'samples':"SELECT coalesce(w.meta->>'node_id','1') AS node,count(*) AS n FROM observations o LEFT JOIN workers w ON w.id=o.worker_id GROUP BY 1",
      'posts':"""SELECT coalesce(w.meta->>'node_id','1') AS node,count(*) AS n FROM posts p
        LEFT JOIN jobs j ON j.kind='write' AND j.payload->>'publication_key'=p.publication_key
        LEFT JOIN workers w ON w.id=j.worker_id GROUP BY 1""",
      'notifications':"""SELECT coalesce(e.details->>'node_id',w.meta->>'node_id','1') AS node,count(DISTINCT e.job_id) AS n
        FROM events e LEFT JOIN workers w ON w.id=e.worker_id
        WHERE e.event IN ('notification.sent','trend.alert_sent','health.notification_sent') GROUP BY 1""",
      'retries':"""SELECT coalesce(e.details->>'node_id',w.meta->>'node_id','1') AS node,count(*) AS n
        FROM events e LEFT JOIN workers w ON w.id=e.worker_id
        WHERE e.event='job.started' AND (e.details->>'attempt')::int>1 GROUP BY 1"""}
    queries['monitor_checks']="""SELECT details->>'node_id' AS node,count(*) AS n
        FROM events WHERE event='monitor.checked' GROUP BY 1"""
    queries['requests']='SELECT node_id AS node,requests AS n FROM node_web_counts'
    for key,query in queries.items():
        for row in db.execute(query).fetchall():
            if row['node'] in totals:totals[row['node']][key]=row['n']
    return totals

def summarize(workers,now=None,totals=None):
    now=now or datetime.now(timezone.utc)
    result=[]
    for ident,owner,purpose in PLAN:
        group=[]
        for worker in workers:
            if str((worker.get('meta') or {}).get('node_id','1'))!=str(ident):continue
            row=dict(worker)
            row['online']=(now-row['heartbeat_at']).total_seconds()<45
            active=row['online'] and row.get('job_status')=='running' and row.get('current_job')
            if active:
                row['activity']=TASKS.get(row.get('job_kind'),'Đang xử lý')+' · #'+str(row['current_job'])
                if ident==1 and row.get('job_kind') in ('collect','refresh_video','cache_cover','notify'):
                    replacement={'collect':2,'refresh_video':3,'cache_cover':3,'notify':4}[row['job_kind']]
                    row['activity']='Gánh thay máy '+str(replacement)+' · '+row['activity']
                    if row.get('job_kind') in ('collect','refresh_video'):
                        row['activity']='Gánh thay nhóm thu thập · '+TASKS[row['job_kind']]+' · #'+str(row['current_job'])
            elif not row['online']:row['activity']='Mất heartbeat'
            else:row['activity']={'scheduler':'Điều phối lịch và phân tích','web':'Phục vụ web và API',
                'writer':'Chờ bài viết AI','notifier':'Chờ thông báo','media':'Chờ tải ảnh',
                'crawler':'Chờ tác vụ thu thập','browser':'Trình duyệt tìm video · xem trạng thái nguồn',
                'monitor':'Giám sát heartbeat các máy'}.get(row['role'],'Đang chờ tác vụ')
            if ident==1 and row['online'] and not active and row['role'] in ('crawler','media','notifier'):
                row['activity']='Sẵn sàng gánh thay khi máy phụ mất heartbeat'
            group.append(row)
        last=max((row['heartbeat_at'] for row in group),default=None)
        online=any(row['online'] for row in group)
        result.append(dict(id=ident,owner=owner,purpose=purpose,workers=group,
            state='online' if online else 'offline' if group else 'not_connected',
            last_heartbeat=last,online_workers=sum(row['online'] for row in group),
            work=(totals or {}).get(str(ident),dict(completed=0,samples=0,posts=0,notifications=0,retries=0,dead=0,requests=0,kinds={}))))
    return result

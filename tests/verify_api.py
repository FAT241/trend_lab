"""Integration checks against the running local deployment; only real source URLs.

Run after initial collection. Does not publish messages or change source counters.
The temporary watchlist entry is removed in finally, preserving existing entries.
"""
import csv
import io
import json
import re

import httpx

from app import config

def verify():
    checks=[]
    with httpx.Client(base_url='http://web:8080',timeout=30,trust_env=False) as client:
        for path in ['/','/data','/blog','/logs','/admin','/technology','/report','/healthz','/api/status','/api/trends','/api/analytics?hours=6','/api/quality']:
            response=client.get(path)
            assert response.status_code==200,(path,response.status_code)
            checks.append('GET '+path+' = 200')
        assert client.get('/api/admin/watchlist').status_code==401
        assert client.get('/api/admin/drafts').status_code==401
        assert client.post('/api/admin/trigger-crawl').status_code==401
        assert client.post('/api/admin/article-reviews',json={}).status_code==401
        checks.append('Admin GET/POST reject requests without token')
        client.headers['Authorization']='Bearer '+config.ADMIN_TOKEN
        assert client.post('/api/admin/article-reviews',json=dict(post_id=999999,reviewer='API check',grounding=6,clarity=3,usefulness=3,note='Invalid score verification')).status_code==422
        assert client.post('/api/admin/article-reviews',json=dict(post_id=999999,reviewer='API check',grounding=3,clarity=3,usefulness=3,note='Missing post verification only')).status_code==404
        assert client.get('/api/admin/drafts').status_code==200
        chart=client.get('/api/analytics?hours=6').json()
        assert all(row['video']>=0 and row['discovery']>=0 for row in chart['timeline'])
        assert sum(chart['states'].values())==len(chart['ranking'])
        assert sum(row['video']+row['discovery'] for row in chart['timeline'])==sum(row['samples'] for row in chart['workers'])
        if chart['ranking']:
            assert client.get('/trends/'+chart['ranking'][0]['id']).status_code==200
        assert client.get('/trends/nonexistent-topic').status_code==404
        checks.append('Analytics contains nonnegative source samples and consistent state totals')
        for post in client.get('/api/posts').json()[:3]:
            page=client.get('/blog/'+post['slug'])
            assert page.status_code==200
            assert '/static/images/editorial' in page.text or '/media/videos/' in page.text
            for path in set(re.findall(r'src="(/media/videos/\d+)"',page.text)):
                cover=client.get(path)
                assert cover.status_code==200 and cover.headers['content-type'].startswith('image/')
                assert 'max-age=86400' in cover.headers['cache-control']
                assert 0<len(cover.content)<=2_000_000
                assert client.get(path,headers={'If-None-Match':cover.headers['etag']}).status_code==304
                assert 'Xem nguồn TikTok' in page.text
        assert client.get('/media/videos/invalid-id').status_code==404
        assert client.get('/static/images/editorial.jpg').status_code==200
        assert client.get('/static/images/editorial-2.jpg').status_code==200
        checks.append('Blog articles and local editorial artwork are served')
        old=client.get('/api/admin/watchlist').json()
        known={item['url'] for item in old}
        videos=client.get('/api/videos').json()
        candidate=next((v for v in videos if v['url'] not in known),None)
        if candidate and len(old)<20:
            row=None
            try:
                response=client.post('/api/admin/watchlist',json=dict(url=candidate['url'],label='Kiểm tra API',active=True))
                assert response.status_code==200,response.text
                row=response.json()
                response=client.put('/api/admin/watchlist/'+str(row['id']),json=dict(url=row['url'],label=row['label'],active=False))
                assert response.status_code==200 and response.json()['active'] is False
                checks.append('Watchlist create/read/update on an existing real TikTok URL')
            finally:
                if row:
                    assert client.delete('/api/admin/watchlist/'+str(row['id'])).status_code==200
                    checks.append('Watchlist delete removes only verification entry')
        assert client.post('/api/admin/watchlist',json=dict(url='https://example.com/video/1')).status_code==422
        checks.append('Reject non-TikTok source URL')
        if videos:
            history=client.get('/api/videos/'+videos[0]['id']+'/history').json()
            assert history and all(isinstance(item['views'],int) for item in history)
            checks.append('Video history contains measured counters')
        response=client.get('/api/observations.csv')
        response.raise_for_status()
        rows=list(csv.DictReader(io.StringIO(response.text.lstrip('\ufeff'))))
        assert rows and all(row['provider'] in ['creative_center','tiktok_video_page'] and row['job_id'].isdigit() for row in rows)
        checks.append('CSV exports source, worker, job-linked observations; rows='+str(len(rows)))
    print(json.dumps(dict(status='PASS',checks=checks),ensure_ascii=False,indent=2))

if __name__=='__main__':verify()

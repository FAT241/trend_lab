"""Anonymous public Creative Center reports, not the personalized TikTok feed.

These are website endpoints, not a supported developer API. An upstream change
must surface as an error instead of being treated as an empty successful crawl.
"""
import re
import json
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

import httpx

from .db import connect, runtime

BASE = 'https://ads.tiktok.com'
HASHTAGS = BASE + '/CreativeOne/KnowledgeAPI/GetHashtagList'
OVERVIEW = BASE + '/CreativeOne/Report/GetTopContentsOverview'
VIDEOS = BASE + '/CreativeOne/Report/CreativeCenterGetTopContentsList'
VIDEO_CATEGORIES={'11002':'Làm đẹp','11003':'Thời trang','11010':'Ăn uống','11013':'Đời sống','11015':'Công nghệ và tài chính'}
HEADERS = {'User-Agent': 'TrendLab/1.0 (academic trend observation; low frequency)', 'Accept': 'application/json'}

class SourceError(RuntimeError):
    pass

def throttle():
    with connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(712301)')
        row = db.execute("SELECT value FROM runtime WHERE key='provider_next_request'").fetchone()
        now = time.time()
        slot = max(now, float(row['value']) if row else now)
        runtime(db, 'provider_next_request', slot + 10)
    time.sleep(max(0, slot - now))

def request(client, method, url, **kwargs):
    throttle()
    response = client.request(method, url, **kwargs)
    response.raise_for_status()
    if len(response.content) > 5_000_000:
        raise SourceError('Response exceeds 5 MB limit')
    data = response.json()
    status = data.get('BaseResp')
    if not isinstance(status, dict) or status.get('StatusCode') != 0:
        raise SourceError(f'Upstream denied request: {status}')
    return data

def integer(value, field):
    if isinstance(value, bool):
        raise SourceError(f'Invalid numeric field: {field}')
    try:
        result = int(value)
    except (ValueError, TypeError):
        raise SourceError(f'Missing numeric field: {field}') from None
    if result < 0:
        raise SourceError(f'Negative field: {field}')
    return result

def normalize_hashtags(data):
    items = data.get('items')
    if not isinstance(items, list) or not items:
        raise SourceError('Hashtag list absent or empty; no fabricated fallback')
    result = []
    for index, item in enumerate(items):
        name = str(item.get('hashtagName', '')).strip()
        ident = str(item.get('hashtagID', ''))
        if not name or not ident.isdigit():
            raise SourceError('Hashtag identity missing')
        curve = []
        for point in item.get('popularityCurve', []):
            timestamp = integer(point.get('timestamp'), 'timestamp')
            value = float(point['value'])
            if not 0 <= value <= 100:
                raise SourceError('Popularity curve outside 0..100')
            curve.append({'timestamp': timestamp, 'value': value})
        curve.sort(key=lambda p: p['timestamp'])
        result.append(dict(id='h:'+ident, kind='hashtag', title='#'+name,
            url='https://www.tiktok.com/tag/'+quote(name), author=None, created_at=None,
            rank=integer(item.get('rankIndex', index+1), 'rank'),
            views=integer(item.get('vv'), 'vv'), lifetime_views=None,
            posts=integer(item.get('publishCnt'), 'publishCnt'), engagement=None,
            curve=curve, source_updated_at=datetime.fromtimestamp(curve[-1]['timestamp'], timezone.utc) if curve else None))
    return result

def normalize_videos(data, updated):
    items = data.get('entityInfos')
    if not isinstance(items, list) or not items:
        raise SourceError('Video list absent or empty')
    result = []
    for index, item in enumerate(items):
        info = item.get('itemInfo', {})
        metrics = item.get('itemMetrics', {})
        ident = str(info.get('itemID', ''))
        title = str(info.get('title', '')).strip()
        author = str(item.get('itemAuthorInfo', {}).get('handlerName', ''))
        if not ident.isdigit() or not title:
            continue
        if not re.fullmatch(r'[\w.]{1,100}', author):
            author = ''
        url = f'https://www.tiktok.com/@{quote(author)}/video/{ident}' if author else f'https://www.tiktok.com/video/{ident}'
        result.append(dict(id='v:'+ident, kind='video', title=title[:4000], url=url,
            author=author, created_at=datetime.fromtimestamp(integer(info.get('createTime'), 'createTime'), timezone.utc),
            rank=index+1, views=integer(metrics.get('videoViews'), 'videoViews'),
            lifetime_views=integer(metrics.get('videoViewsLifeTime'), 'videoViewsLifeTime'),
            posts=None, engagement=float(metrics.get('engagementRate', 0)), curve=[],
            source_updated_at=updated))
    if not result:
        raise SourceError('No usable video captions')
    return result

def collect(payload):
    country, period, kind = payload['country'], payload['period'], payload['kind']
    with httpx.Client(timeout=httpx.Timeout(35, connect=12), headers=HEADERS, trust_env=False) as client:
        if kind == 'hashtag':
            data = request(client, 'POST', HASHTAGS, json=dict(timeRange=period, countryCode=country, page=1, limit=20))
            return normalize_hashtags(data), data.get('pagination', {})
        if kind != 'video':
            raise SourceError('Unsupported source kind')
        overview = request(client, 'GET', OVERVIEW)
        end = integer(overview.get('lastDailyEndTimestamp'), 'lastDailyEndTimestamp')
        params=dict(periodDimension=3 if period == 7 else 5,
            periodEndTimestamp=end, orderByMetric=payload.get('order',1), countryCode=country,
            organicOnly='true', limit=20, page=1)
        if payload.get('category'):
            if payload['category'] not in VIDEO_CATEGORIES:
                raise SourceError('Unknown public content category')
            params['contentLabelIDs']=payload['category']
        data = request(client, 'GET', VIDEOS, params=params)
        return normalize_videos(data, datetime.fromtimestamp(end, timezone.utc)), data.get('pagination', {})

def parse_video_page(text, expected_id, url, rank):
    match = re.search(r'<script[^>]*\bid="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',text,re.S)
    if not match:
        raise SourceError('Public video has no structured data (login/challenge/layout change)')
    scope = json.loads(match.group(1)).get('__DEFAULT_SCOPE__', {})
    detail = scope.get('webapp.video-detail', {})
    item = detail.get('itemInfo', {}).get('itemStruct', {})
    if str(item.get('id')) != expected_id:
        raise SourceError(f'Video unavailable: status={detail.get("statusCode")}')
    stats = item.get('statsV2') or item.get('stats') or {}
    views = integer(stats.get('playCount'), 'playCount')
    video=item.get('video') or {}
    cover=video.get('cover') or video.get('originCover')
    return dict(id='v:'+expected_id,kind='video',title=str(item.get('desc',''))[:4000] or '(Video không có caption)',
        author=str(item.get('author',{}).get('uniqueId',''))[:100],url=url,
        created_at=datetime.fromtimestamp(integer(item.get('createTime'),'createTime'),timezone.utc),
        rank=rank,views=views,lifetime_views=views,posts=None,engagement=None,
        likes=integer(stats.get('diggCount'),'diggCount'),comments=integer(stats.get('commentCount'),'commentCount'),
        shares=integer(stats.get('shareCount'),'shareCount'),curve=[],source_updated_at=None,
        provider='tiktok_video_page',cover_url=cover if isinstance(cover,str) else None)

def refresh_video(payload):
    url=payload['url']
    parsed=urlparse(url)
    match=re.fullmatch(r'/(?:@[\w.]+/)?video/(\d+)',parsed.path)
    if parsed.scheme != 'https' or parsed.hostname != 'www.tiktok.com' or not match:
        raise SourceError('Only public TikTok video URLs are allowed')
    throttle()
    with httpx.Client(timeout=httpx.Timeout(35,connect=12),headers=HEADERS,trust_env=False,follow_redirects=True) as client:
        response=client.get(url)
        response.raise_for_status()
        if response.url.host != 'www.tiktok.com' or len(response.content)>5_000_000:
            raise SourceError('Unexpected video response')
        return parse_video_page(response.text,match.group(1),url,payload.get('rank',20))

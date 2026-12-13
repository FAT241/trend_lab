"""Public YouTube Data API v3 discovery and batched counter sampling."""
import os
import re
from datetime import datetime, timedelta, timezone

import httpx
from .detection import THRESHOLDS

TOPICS = ('âm nhạc', 'đời sống', 'ẩm thực', 'công nghệ', 'giải trí', 'du lịch', 'thể thao', 'trò chơi')
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}')
VIDEO_CATEGORIES = {'11002': 'Làm đẹp', '11003': 'Thời trang', '11010': 'Ăn uống', '11013': 'Đời sống', '11015': 'Công nghệ và tài chính'}


def search_budget(exhausted=False):
    from zoneinfo import ZoneInfo
    from .db import connect, runtime
    day = datetime.now(ZoneInfo('America/Los_Angeles')).date().isoformat()
    with connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(712310)')
        row = db.execute("SELECT value FROM runtime WHERE key='youtube_search_budget'").fetchone()
        value = row['value'] if row and row['value'].get('day') == day else {}
        used = value.get('used', 0)
        if not exhausted and (used >= 90 or value.get('exhausted')):
            return False
        runtime(db, 'youtube_search_budget', dict(day=day, used=used if exhausted else used+1, exhausted=exhausted))
    return True


def request(resource, params):
    key = os.getenv('YOUTUBE_API_KEY')
    if not key:
        raise ValueError('Chưa cấu hình YOUTUBE_API_KEY')
    response = httpx.get('https://www.googleapis.com/youtube/v3/' + resource,
                         params=params, headers={'X-Goog-Api-Key': key}, timeout=25)
    if response.status_code != 200:
        errors = response.json().get('error', {}).get('errors', [])
        reason = errors[0].get('reason', 'unknown') if errors else 'unknown'
        if resource == 'search' and reason in ('quotaExceeded','dailyLimitExceeded'):
            search_budget(exhausted=True)
        raise ValueError(f'YouTube HTTP {response.status_code}: {reason}')
    return response.json()['items']


def collect(payload):
    ids = payload.get('ids')
    if payload.get('chart'):
        rows = request('videos', dict(part='snippet,statistics', chart='mostPopular',
                                      regionCode=payload['country'], maxResults=50))
    elif ids is None:
        if not search_budget():
            return [], {'search_paused': True}
        since = datetime.now(timezone.utc) - timedelta(hours=THRESHOLDS['max_age_hours'])
        results = request('search', dict(part='snippet', type='video', q=payload['query'],
                          regionCode=payload['country'], relevanceLanguage='vi', order=payload.get('search_order','date'),
                          publishedAfter=since.isoformat(), maxResults=50))
        ids = [row['id']['videoId'] for row in results]
    if not payload.get('chart'):
        if not ids:
            return [], {}
        if len(ids) > 50 or any(not VIDEO_ID.fullmatch(i) for i in ids):
            raise ValueError('Invalid YouTube video IDs')
        rows = request('videos', dict(part='snippet,statistics', id=','.join(ids)))
    items = []
    for rank, row in enumerate(rows, 1):
        snippet, stats = row['snippet'], row['statistics']
        if 'viewCount' not in stats:
            continue
        ident = row['id']
        thumbnail = snippet.get('thumbnails', {}).get('high', {})
        title = snippet['title']
        description = snippet.get('description', '').strip()
        if description:
            title += '\n' + description[:500]
        items.append(dict(id='v:'+ident, kind='video', title=title,
            url='https://www.youtube.com/watch?v='+ident, author=snippet['channelId'],
            created_at=datetime.fromisoformat(snippet['publishedAt'].replace('Z','+00:00')),
            rank=rank, views=int(stats['viewCount']), lifetime_views=int(stats['viewCount']),
            likes=int(stats['likeCount']) if 'likeCount' in stats else None,
            comments=int(stats['commentCount']) if 'commentCount' in stats else None,
            shares=None, posts=None, engagement=None, curve=[], source_updated_at=None,
            provider='youtube_api', cover_url=thumbnail.get('url')))
    return items, {}

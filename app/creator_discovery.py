"""Read TikTok's public creator embeds and queue unseen videos for direct measurement."""
import json
import re
import time

import httpx

from app.db import connect, enqueue_refresh, event, runtime
from app.source import HEADERS, throttle


def discover():
    with connect() as db:
        authors = db.execute("""SELECT author, max(created_at) AS newest FROM entities
            WHERE kind='video' AND author ~ '^[A-Za-z0-9_.]{1,100}$'
            GROUP BY author ORDER BY newest DESC NULLS LAST, author LIMIT 80""").fetchall()
        last = db.execute("SELECT value FROM runtime WHERE key='creator_discovery'").fetchone()
    if not authors:
        return
    offset = (last['value']['offset'] if last else 0) % len(authors)
    selected = (authors[offset:] + authors[:offset])[:3]
    queued = 0
    errors = 0
    for row in selected:
        author = row['author']
        try:
            throttle()
            path = '/embed/@' + author
            response = httpx.get('https://www.tiktok.com' + path, headers=HEADERS, timeout=20)
            response.raise_for_status()
            match = re.search(r'<script id="__FRONTITY_CONNECT_STATE__"[^>]*>(.*?)</script>', response.text, re.S)
            if not match:
                raise ValueError('missing creator data')
            videos = json.loads(match[1])['source']['data'][path]['videoList']
            with connect() as db:
                for item in sorted(videos, key=lambda v: str(v.get('id', '')), reverse=True)[:8]:
                    ident = str(item.get('id', ''))
                    if not re.fullmatch(r'[0-9]{18,20}', ident) or item.get('privateItem') or item.get('authorUniqueId','').lower() != author.lower():
                        continue
                    if db.execute('SELECT 1 FROM entities WHERE id=%s', ('v:'+ident,)).fetchone():
                        continue
                    job = enqueue_refresh(db, f'https://www.tiktok.com/@{author}/video/{ident}', 20, 'creator:'+str(int(time.time()//3600)))
                    if job:
                        db.execute('UPDATE jobs SET priority=5 WHERE id=%s', (job,))
                        queued += 1
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            errors += 1
            event('source.creator_error', level='WARNING', author=author, error=str(exc)[:180])
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (403,429):
                break
    with connect() as db:
        runtime(db, 'creator_discovery', dict(offset=offset+len(selected), jobs_created=queued, errors=errors, at=time.time()))
    event('source.creator_discovered', jobs_created=queued, errors=errors)
    print(f'creator jobs={queued} errors={errors}', flush=True)


if __name__ == '__main__':
    discover()

"""Small raster cover cache from public YouTube CDN URLs; no browser hotlinking."""
import hashlib
import ipaddress
import socket
import time
from urllib.parse import urlparse

import httpx

from .db import connect,event,runtime

MAX_BYTES=2_000_000

def throttle():
    with connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(712301)')
        row=db.execute("SELECT value FROM runtime WHERE key='provider_next_request'").fetchone()
        now=time.time()
        slot=max(now,float(row['value']) if row else now)
        runtime(db,'provider_next_request',slot+10)
    time.sleep(max(0,slot-now))

def validate_url(url):
    parsed=urlparse(url)
    host=(parsed.hostname or '').lower()
    if (parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443)
        or host != 'i.ytimg.com'):
        raise ValueError('Only YouTube image CDN hosts are accepted')
    addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
        raise ValueError('Image CDN must resolve to public addresses')
    return url

def raster_type(data):
    if data.startswith(b'\xff\xd8\xff'):return 'image/jpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png'
    if len(data)>=12 and data[:4]==b'RIFF' and data[8:12]==b'WEBP':return 'image/webp'
    raise ValueError('Cover is not a supported static raster image')

def download(url):
    with httpx.Client(timeout=httpx.Timeout(15,connect=5),trust_env=False,follow_redirects=False) as client:
        for _ in range(3):
            validate_url(url)
            throttle()
            with client.stream('GET',url,headers={'Accept':'image/jpeg,image/png,image/webp'}) as response:
                if response.status_code in (301,302,303,307,308):
                    url=str(response.url.join(response.headers['location']))
                    continue
                response.raise_for_status()
                if int(response.headers.get('Content-Length','0'))>MAX_BYTES:
                    raise ValueError('Cover exceeds cache size limit')
                chunks=[];size=0
                for chunk in response.iter_bytes():
                    size+=len(chunk)
                    if size>MAX_BYTES:raise ValueError('Cover exceeds cache size limit')
                    chunks.append(chunk)
                data=b''.join(chunks)
                return data,raster_type(data)
    raise ValueError('Too many image redirects')

def cache_cover(item):
    url=item.get('cover_url')
    if not url:return False
    # Claim attempts before I/O. Success is retained, failed fetches wait six
    # hours; a broken image must never fail the source observation job.
    with connect() as db:
        claimed=db.execute('''INSERT INTO video_media(entity_id,source_url,video_url,author,last_attempt_at)
            VALUES(%s,%s,%s,%s,now()) ON CONFLICT(entity_id) DO UPDATE
            SET source_url=excluded.source_url,last_attempt_at=now()
            WHERE video_media.data IS NULL AND video_media.last_attempt_at<now()-interval '6 hours'
            RETURNING entity_id''',(item['id'],url,item['url'],item.get('author') or '')).fetchone()
    if not claimed:return False
    try:
        data,mime=download(url)
        digest=hashlib.sha256(data).hexdigest()
        with connect() as db:
            db.execute('UPDATE video_media SET data=%s,mime=%s,sha256=%s,fetched_at=now(),last_error=NULL WHERE entity_id=%s',
                (data,mime,digest,item['id']))
        event('media.cover_cached',entity_id=item['id'],bytes=len(data),mime=mime)
        return True
    except (httpx.HTTPError,ValueError,OSError,KeyError) as exc:
        with connect() as db:
            db.execute('UPDATE video_media SET last_error=%s WHERE entity_id=%s',(type(exc).__name__,item['id']))
        event('media.cover_unavailable',level='WARNING',entity_id=item['id'],error=type(exc).__name__)
        return False

def covers_for(db,posts):
    ids={s['entity_id'] for post in posts for s in post.get('evidence',{}).get('sources',[]) if s.get('provider')=='youtube_api'}
    if not ids:return {}
    return {row['entity_id']:row for row in db.execute('''SELECT entity_id,video_url,author,fetched_at
        FROM video_media WHERE entity_id=ANY(%s) AND data IS NOT NULL''',(list(ids),)).fetchall()}

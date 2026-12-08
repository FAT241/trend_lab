"""Fetch missing covers only for videos actually cited by existing articles."""
from . import media,source
from .db import connect

def run():
    with connect() as db:
        videos=db.execute('''SELECT DISTINCT e.id,e.url FROM posts p
            CROSS JOIN LATERAL jsonb_array_elements(p.evidence->'sources') s
            JOIN entities e ON e.id=s->>'entity_id'
            WHERE s->>'provider'='youtube_api'
            AND NOT EXISTS(SELECT 1 FROM video_media m WHERE m.entity_id=e.id AND m.data IS NOT NULL)
            LIMIT 50''').fetchall()
    for video in videos:
        try:
            item=source.refresh_video(dict(url=video['url'],rank=1))
            print(video['id'],'cached' if media.cache_cover(item) else 'unavailable or already attempted',flush=True)
        except Exception as exc:
            print(video['id'],type(exc).__name__,flush=True)

if __name__=='__main__':run()

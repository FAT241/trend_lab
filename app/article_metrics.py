"""Latest collected counters are separate from immutable publication evidence."""
def latest(db,evidence):
    ids=[s['entity_id'] for s in evidence.get('sources',[]) if s.get('provider')=='youtube_api']
    rows=db.execute('''SELECT DISTINCT ON(entity_id) entity_id,views,likes,comments,shares,observed_at
        FROM observations WHERE entity_id=ANY(%s) AND provider='youtube_api' AND period=0
        ORDER BY entity_id,observed_at DESC,id DESC''',(ids,)).fetchall()
    return {r['entity_id']:dict(r) for r in rows}

def cover_metrics(db,posts):
    by_post={p['id']:{s['entity_id']:s for s in p['evidence'].get('sources',[])
                       if s.get('provider')=='youtube_api'} for p in posts}
    sources={key:s for group in by_post.values() for key,s in group.items()}
    measured=latest(db,{'sources':sources.values()}) if sources else {}
    result={}
    for post_id,group in by_post.items():
        rows=[measured.get(key,original) for key,original in group.items()]
        totals={}
        for field in ('views','likes','comments'):
            values=[r.get(field) for r in rows]
            totals[field]=sum(values) if values and None not in values else None
        result[post_id]=dict(totals, videos=len(rows))
    return result

"""Evaluate stored articles with the local model, keeping an immutable snapshot.

Usage: docker compose exec -T writer python -m app.evaluate_articles [post_id ...]
Model ratings are not an independent human benchmark.
"""
import json,sys
import httpx
from psycopg.types.json import Jsonb
from . import ai,config as c
from .assessment import growth_state
from .db import connect,event
from .quality import inspect

def evaluate(post):
    evidence=post['evidence']
    package=dict(evidence=evidence,measured_context=growth_state(evidence),
        available_measurements=[key for key in ('views','likes','comments','shares') if any(s.get(key) is not None for s in evidence['sources'])])
    thinking={'think':False} if c.MODEL.startswith('qwen3') else {}
    with httpx.Client(timeout=240,trust_env=False) as client:
        response=client.post(c.OLLAMA_URL+'/api/chat',json=dict(model=c.MODEL,stream=False,format=ai.REVIEW_SCHEMA,
            options=dict(temperature=0,num_ctx=8192,num_predict=1600),keep_alive='5m',**thinking,
            messages=[dict(role='system',content=ai.REVIEW_SYSTEM),dict(role='user',content=json.dumps(dict(source=package,article=post['body']),ensure_ascii=False))]))
        response.raise_for_status()
        result=response.json()
        if not result.get('done') or result.get('done_reason')=='length':
            raise ValueError('Review truncated')
        review=json.loads(result['message']['content'])
        if any(type(review.get('scores',{}).get(k)) is not int or not 1<=review['scores'][k]<=5 for k in ('grounding','clarity','usefulness')):
            raise ValueError('Invalid review scores')
    reasoning='; '.join(str(item.get('criterion',''))+': “'+str(item.get('quote',''))+'” — '+str(item.get('assessment','')) for item in review.get('observations',[]))
    note='; '.join(review.get('issues',[])) or 'Không phát hiện lỗi qua lượt tự kiểm tra; chưa phải xác minh độc lập.'
    with connect() as db:
        db.execute('''INSERT INTO article_reviews(post_id,reviewer_kind,reviewer,scores,note,body_snapshot,evidence_snapshot)
            VALUES(%s,'local_ai',%s,%s,%s,%s,%s)''',
            (post['id'],c.MODEL,Jsonb(review['scores']),(note+' '+reasoning)[:4500],Jsonb(post['body']),Jsonb(evidence)))
    event('article.model_reviewed',post_id=post['id'],scores=review['scores'])
    return dict(post_id=post['id'],title=post['title'],review=review,metrics=inspect(post['body'],evidence))

if __name__=='__main__':
    ids=[int(value) for value in sys.argv[1:]]
    with connect() as db:
        posts=db.execute('SELECT * FROM posts WHERE id=ANY(%s) ORDER BY id',(ids,)).fetchall() if ids else db.execute('SELECT * FROM posts ORDER BY id LIMIT 10').fetchall()
    for post in posts:
        print(json.dumps(evaluate(post),ensure_ascii=False),flush=True)

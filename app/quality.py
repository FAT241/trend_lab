"""Observable writing checks, separate from model judgement and human ratings."""
import re

JARGON=('tín hiệu','định dạng','phạm vi mẫu','bộ đếm','retention','nhân quả','measured_context','source_ids')

def prose_parts(body):
    parts=[body.get(k,'') for k in ('title','summary','topic_explanation','research_notes','caveat')]
    parts.extend(p.get('text','') for p in body.get('paragraphs',[]))
    parts.extend(v for idea in body.get('creator_ideas',[]) for k,v in idea.items() if k in ('angle','hook','action','measure'))
    return [text for text in parts if isinstance(text,str) and text.strip()]

def inspect(body,evidence):
    parts=prose_parts(body)
    # Split Vietnamese prose conservatively; these are space-delimited tokens,
    # not a linguistic Vietnamese word count or an English readability formula.
    sentences=[s.strip() for text in parts for s in re.split(r'[.!?…]+(?:[”"\s]|$)',text) if s.strip()]
    lengths=[len(s.split()) for s in sentences]
    normalized=[' '.join(s.casefold().split()) for s in sentences]
    ids={s['entity_id'] for s in evidence.get('sources',[])}
    paragraphs=body.get('paragraphs',[])
    body_sentences=[' '.join(s.casefold().split()) for p in paragraphs
        for s in re.split(r'[.!?…]+(?:[”"\s]|$)',p.get('text','')) if s.strip()]
    cited=sum(bool(p.get('source_ids')) and all(i in ids for i in p['source_ids']) for p in paragraphs)
    text=' '.join(parts).casefold()
    return dict(space_tokens=sum(len(p.split()) for p in parts),sentences=len(sentences),
        average_sentence_tokens=round(sum(lengths)/max(1,len(lengths)),1),
        long_sentences=sum(n>35 for n in lengths),repeated_sentences=len(normalized)-len(set(normalized)),
        repeated_body_sentences=len(body_sentences)-len(set(body_sentences)),
        jargon_mentions=sum(text.count(term) for term in JARGON),
        sourced_paragraphs=cited,paragraphs=len(paragraphs),
        concrete_ideas=sum(bool(i.get('hook')) and len(i.get('action',''))>=12 and len(i.get('measure',''))>=8 for i in body.get('creator_ideas',[])))

def publication_issues(body,evidence):
    metrics=inspect(body,evidence)
    issues=[]
    if metrics['repeated_body_sentences']>0:
        issues.append('Bài lặp lại nhiều câu nguyên văn; viết mỗi đoạn một ý khác nhau.')
    if metrics['average_sentence_tokens']>28 or metrics['long_sentences']>3:
        issues.append('Nhiều câu quá dài; tách thành câu ngắn, mỗi câu một ý.')
    if metrics['concrete_ideas']<2:
        issues.append('Thiếu hai ý tưởng có câu mở đầu, cách làm và cách đo cụ thể.')
    growth=evidence.get('daily_growth_pct') if evidence.get('kind')=='hashtag' else evidence.get('observed_growth_pct_per_hour')
    title=body.get('title','').casefold()
    if len(evidence.get('sources',[]))==1 and re.search(r'#\w|\bhashtag\b',title):
        issues.append('Đặt tiêu đề về người, sự việc hoặc nội dung cụ thể của video. Bỏ hashtag khỏi tiêu đề bài đơn.')
    if len(evidence.get('sources',[]))==1:
        narrative=' '.join([body.get('summary',''),body.get('topic_explanation','')]+[p.get('text','') for p in body.get('paragraphs',[])])
        for sentence in re.split(r'[.!?;\n]',narrative.casefold()):
            if re.search(r'(?:hashtag\s*(?:#\w+|này)?|#\w+)\s+(?:đang\s+)?(?:viral|lan rộng|bùng nổ|tăng trưởng|trở thành xu hướng|thu hút sự chú ý|được quan tâm hơn)',sentence) and not re.search(r'\b(chưa|không)\b',sentence):
                issues.append('Một video chỉ chứng minh lượt xem của chính video đang tăng. Sửa câu suy rộng ra toàn hashtag: '+sentence[:160])
                break
    if re.fullmatch(r'(xu hướng|video|nội dung)( trên)? youtube[:\s].*', title) and not re.search(
            r'\b(về|của|khi)\b', title):
        issues.append('Tiêu đề quá chung. Nêu rõ người, sự kiện, món ăn hoặc vấn đề mà nguồn thực sự đề cập.')
    if evidence.get('sources') and all(s.get('provider')=='youtube_api' for s in evidence['sources']) and re.search(r'trên\s+(threads|facebook|instagram|tiktok)\b',title):
        issues.append('Nguồn là video YouTube; hashtag không xác nhận nội dung đang nổi trên nền tảng khác. Sửa tiêu đề theo chủ đề dòng mô tả.')
    if growth is not None and growth<0 and any(word in title for word in ('tăng trưởng chậm','đang tăng','bùng nổ')):
        issues.append('Chỉ số đang giảm nhưng tiêu đề nói tăng/chậm lại; chưa có căn cứ cho giai đoạn tăng trước đó.')
    observed=' '.join([body.get('topic_explanation','')]+[p.get('text','') for p in body.get('paragraphs',[])])
    for sentence in re.split(r'(?<=[.!?])\s+|\n', observed):
        if re.search(r'video\s+(?:bắt đầu|mở đầu)|cảnh quay cho thấy|ta nghe thấy', sentence, re.I):
            issues.append('Câu mô tả hình ảnh hoặc âm thanh chưa được kiểm chứng: '+sentence[:180])
            break
    if re.search(r'(lượt thích|bình luận|chia sẻ)[^.!?]{0,100}(?:chưa|không)[^.!?]{0,35}(?:thay đổi|tăng|giảm)',observed,re.I):
        issues.append('Chỉ có hướng biến động lượt xem; không kết luận lượt thích/bình luận/chia sẻ cũng đứng yên.')
    return issues

def snapshot(db):
    posts=db.execute('SELECT id,slug,title,body,evidence,model FROM posts ORDER BY published_at DESC LIMIT 50').fetchall()
    reviews=db.execute('''SELECT id,post_id,reviewer_kind,reviewer,scores,note,created_at,body_snapshot,evidence_snapshot
        FROM article_reviews ORDER BY created_at DESC LIMIT 100''').fetchall()
    for review in reviews:
        review['metrics']=inspect(review.pop('body_snapshot'),review.pop('evidence_snapshot'))
    return dict(note='Độ dài câu và lặp từ là phép đo kỹ thuật, không chứng minh chất lượng. Điểm local_ai là mô hình tự kiểm tra và có thể chấm quá cao; agent_review là rà soát của trợ lý; human chỉ được ghi khi người dùng gửi đánh giá.',
        posts=[dict(id=p['id'],slug=p['slug'],title=p['title'],model=p['model'],metrics=inspect(p['body'],p['evidence']),rule_issues=publication_issues(p['body'],p['evidence'])) for p in posts],
        reviews=reviews,human_reviews=sum(r['reviewer_kind']=='human' for r in reviews))

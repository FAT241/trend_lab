import json
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch

from app import ai,config,queue,source,trends,media
from app.db import connect,enqueue,enqueue_refresh,enqueue_collect
from app.alerts import maybe_alert
from app.assessment import growth_state
from app.quality import inspect,publication_issues

class SourceTests(unittest.TestCase):
    def test_large_video_needs_measured_momentum(self):
        from app.detection import classify
        now=datetime.now(timezone.utc)
        row=dict(created_at=now-timedelta(days=8),views=400000,previous_views=390000,
                 velocity=4500,likes=None,comments=None)
        self.assertEqual(classify(row,now)['state'],'rising_video')
        row['velocity']=0
        self.assertNotEqual(classify(row,now)['state'],'rising_video')
        row.update(views=130000,previous_views=127000,velocity=2700,likes=2000,comments=300,
                   created_at=now-timedelta(days=2))
        self.assertEqual(classify(row,now)['state'],'rising_video')
        row['likes']=None
        self.assertNotEqual(classify(row,now)['state'],'rising_video')

    def test_editorial_counts_rising_videos_once_across_hashtags(self):
        def source(i):
            return dict(entity_id=f'v:{i}',provider='youtube_api',author=f'channel-{i%3}',
                title='Cách Manchester United triển khai một pha tấn công #football #mu',
                detection=dict(state='rising_video',measured_views_per_hour=1500),views=150000)
        def item(topic,sources,basis='observed_growth'):
            return dict(topic=topic,basis=basis,evidence=dict(sources=sources))
        rows=[source(i) for i in range(5)]
        for tag in ('#football','#mu'):
            self.assertIsNone(trends.publication_item(item(tag,[rows[0]]*5)))
        single=trends.publication_item(item(rows[0]['title'],[rows[0]],'single_video'))
        self.assertEqual(single['id'],trends.topic_id('v:0'))
        self.assertNotIn('#',single['topic'])
        group=trends.publication_item(item('#football',rows))
        self.assertTrue(trends.overlapping_sources(single['evidence'],group['evidence']))
        self.assertFalse(trends.overlapping_sources(group['evidence'],single['evidence']))
        self.assertIsNone(trends.publication_item(item('#other',rows)))
        self.assertIsNone(trends.publication_item(item('#football',[dict(s,author='one') for s in rows])))
        rows[-1]['detection']['state']='watch'
        self.assertIsNone(trends.publication_item(item('#football',rows)))

    def test_tiktok_hashtag_does_not_establish_a_trend_on_another_platform(self):
        evidence=dict(sources=[dict(entity_id='v:1',provider='tiktok_video_page',title='đi chợ #threads')])
        issues=publication_issues(dict(title='Trending trên Threads: đi chợ',paragraphs=[]),evidence)
        self.assertTrue(any('nền tảng khác' in issue for issue in issues))
        self.assertFalse(any('nền tảng khác' in issue for issue in publication_issues(dict(title='Đi chợ mua ít nhưng bị mời mua thêm',paragraphs=[]),evidence)))

    def test_editorial_review_receives_recorded_counters_including_zero(self):
        import httpx
        article=dict(title='Một câu chuyện đi chợ',publishable=True,paragraphs=[dict(text='Đi chợ',source_ids=['Nguồn A'])])
        review=dict(accepted=True,issues=[],scores=dict(grounding=5,clarity=4,usefulness=4))
        def response(value):return httpx.Response(200,json=value,request=httpx.Request('POST','http://local.test'))
        item=dict(topic='#threads',basis='observed_growth',score=80,evidence=dict(kind='video_topic',
            explanation='Measured public data',observed_growth_pct_per_hour=20,
            sources=[dict(entity_id='v:123',title='đi chợ mua ít nhưng cứ bị ép mua nhiều hơn',views=12345,likes=0,comments=3,shares=2)]))
        with patch('app.ai.httpx.Client') as client,patch('app.ai.validate_editorial',return_value=article),patch('app.quality.publication_issues',return_value=[]):
            connection=client.return_value.__enter__.return_value
            connection.post.side_effect=[response(dict(done=True,message=dict(content=json.dumps(article)))),
                response(dict(done=True,message=dict(content=json.dumps(review))))]
            connection.get.return_value=response(dict(models=[]))
            result,_,_=ai.generate(item)
            supplied=json.loads(connection.post.call_args_list[1].kwargs['json']['messages'][1]['content'])
            self.assertEqual(supplied['recorded_measurements'][0]['entity_id'],'Nguồn A')
            self.assertEqual(result['paragraphs'][0]['source_ids'],['v:123'])
            self.assertEqual(supplied['recorded_measurements'][0]['views'],12345)
            self.assertEqual(supplied['recorded_measurements'][0]['likes'],0)
            self.assertTrue(result['publishable'])

    def test_browser_search_reuses_owner_context_and_bounds_valid_links(self):
        from unittest.mock import MagicMock
        from app.search_discovery import discover,validate_links
        urls=[f'https://www.tiktok.com/@creator/video/{7700000000000000000+i}' for i in range(15)]
        self.assertEqual(validate_links([urls[0],urls[0],
            'https://www.tiktok.com.evil.test/@a/video/7700000000000000000',
            'http://www.tiktok.com/@a/video/7700000000000000000']),[urls[0]])
        context=MagicMock();page=context.pages[0]
        page.locator.return_value.evaluate_all.return_value=urls
        with patch('app.search_discovery.throttle'):
            self.assertEqual(discover('âm nhạc',context=context),urls[:10])
        context.new_page.assert_not_called()
        page.goto.assert_called_once()

    def test_real_trend_thresholds_use_age_engagement_and_measured_growth(self):
        from app.detection import classify,topic_state
        now=datetime.now(timezone.utc)
        row=dict(created_at=now-timedelta(hours=12),views=24000,likes=1000,comments=100,shares=100,velocity=4000)
        self.assertEqual(classify(row,now)['state'],'rising_video')
        row['velocity']=None
        self.assertEqual(classify(row,now)['state'],'candidate')
        row['velocity']=100
        self.assertEqual(classify(row,now)['state'],'candidate')
        row['created_at']=now-timedelta(days=200);row['views']=10000000;row['velocity']=20000
        self.assertEqual(classify(row,now)['state'],'watch')
        row.update(created_at=now-timedelta(hours=12),views=24000,velocity=4000,sponsorship_disclosed=True)
        self.assertEqual(classify(row,now)['state'],'watch')
        sources=[dict(author='same',detection={'state':'rising_video'}) for _ in range(3)]
        self.assertEqual(topic_state(sources),'rising_video')
        for i,s in enumerate(sources):s['author']=str(i)
        self.assertEqual(topic_state(sources),'rising_topic')

    def test_editorial_ignores_counters_and_rejects_sponsored_only_sources(self):
        source=dict(entity_id='v:1',title='Một chuyến đi cuối tuần qua những con đường miền núi',provider='tiktok_video_page',detection={'state':'rising_video'},observed_at=datetime.now(timezone.utc).isoformat(),views=100)
        evidence=dict(kind='video_topic',sources=[source],authors=1)
        self.assertTrue(trends.eligible(dict(evidence=evidence)))
        before=trends.editorial_fingerprint(evidence)
        source['views']=200
        self.assertEqual(before,trends.editorial_fingerprint(evidence))
        source['title']+=' với một trải nghiệm mới'
        self.assertNotEqual(before,trends.editorial_fingerprint(evidence))
        source['title']='Tóm tắt TVC quảng cáo Pönnie và các sản phẩm của thương hiệu'
        self.assertFalse(trends.eligible(dict(evidence=evidence)))
        self.assertTrue(trends.sponsored_only(evidence))
        evidence['sources'].append(dict(entity_id='v:2',title='Một trải nghiệm tự làm bánh trong căn bếp nhỏ',provider='tiktok_video_page'))
        self.assertFalse(trends.sponsored_only(evidence))

    def test_node_states_require_real_heartbeats_and_running_jobs(self):
        from app.nodes import summarize
        now=datetime.now(timezone.utc)
        worker=dict(id='node3-video',role='crawler',meta={'node_id':'3'},heartbeat_at=now,
            current_job=42,job_status='running',job_kind='refresh_video')
        rows=summarize([worker],now)
        self.assertEqual(rows[1]['state'],'not_connected')
        self.assertEqual(rows[2]['state'],'online')
        self.assertIn('#42',rows[2]['workers'][0]['activity'])
        worker['job_status']='done'
        self.assertNotIn('#42',summarize([worker],now)[2]['workers'][0]['activity'])
        worker['heartbeat_at']=now-timedelta(seconds=46)
        self.assertEqual(summarize([worker],now)[2]['state'],'offline')

    def test_distributed_workers_only_claim_assigned_tasks(self):
        from app.runner import task_kinds
        self.assertEqual(task_kinds('crawler','discovery'),['collect'])
        self.assertEqual(task_kinds('crawler','video'),['refresh_video'])
        self.assertEqual(task_kinds('crawler'),['collect','refresh_video'])
        self.assertEqual(task_kinds('writer'),['write'])
        with self.assertRaises(ValueError):task_kinds('crawler','typo')

    def test_cover_url_stays_bound_to_the_requested_video(self):
        item=dict(id='123456789',desc='Video',createTime='1700000000',author={},
            stats=dict(playCount=2,diggCount=1,commentCount=0,shareCount=0),
            video=dict(cover='https://p16.tiktokcdn.com/cover.jpeg'))
        text='<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">'+json.dumps({'__DEFAULT_SCOPE__':{'webapp.video-detail':{'itemInfo':{'itemStruct':item}}}})+'</script>'
        self.assertEqual(source.parse_video_page(text,'123456789','url',1)['cover_url'],item['video']['cover'])
        with self.assertRaises(source.SourceError):source.parse_video_page(text,'987654321','url',1)

    def test_cover_cache_rejects_internal_hosts_and_active_content(self):
        from socket import AF_INET,SOCK_STREAM
        with patch('app.media.socket.getaddrinfo',return_value=[(AF_INET,SOCK_STREAM,6,'',('8.8.8.8',443))]):
            self.assertEqual(media.validate_url('https://p16.tiktokcdn.com/image'), 'https://p16.tiktokcdn.com/image')
            for url in ['http://p16.tiktokcdn.com/a','https://tiktokcdn.com.evil.example/a','https://127.0.0.1/a','https://p16.tiktokcdn.com:8080/a','https://user@p16.tiktokcdn.com/a']:
                with self.assertRaises(ValueError):media.validate_url(url)
        with patch('app.media.socket.getaddrinfo',return_value=[(AF_INET,SOCK_STREAM,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError):media.validate_url('https://p16.tiktokcdn.com/image')
        with self.assertRaises(ValueError):media.raster_type(b'<svg onload="alert(1)">')
        self.assertEqual(media.raster_type(b'\xff\xd8\xff'+b'0'*30),'image/jpeg')

    def test_cover_download_is_bounded_and_checks_every_redirect(self):
        import httpx
        from contextlib import contextmanager
        @contextmanager
        def fake(method,url,**kwargs):
            yield httpx.Response(200,content=b'\xff\xd8\xff'+b'x'*50,request=httpx.Request(method,url))
        with patch('app.media.validate_url',side_effect=lambda url:url),patch('app.source.throttle'),patch('app.media.MAX_BYTES',20),patch('app.media.httpx.Client') as client:
            client.return_value.__enter__.return_value.stream.side_effect=lambda method,url,**kwargs:fake(method,url)
            with self.assertRaises(ValueError):media.download('https://p16.tiktokcdn.com/image')
        @contextmanager
        def redirect(method,url,**kwargs):
            yield httpx.Response(302,headers={'Location':'http://127.0.0.1/private'},request=httpx.Request(method,url))
        with patch('app.media.socket.getaddrinfo',return_value=[(2,1,6,'',('8.8.8.8',443))]),patch('app.source.throttle'),patch('app.media.httpx.Client') as client:
            client.return_value.__enter__.return_value.stream.side_effect=redirect
            with self.assertRaises(ValueError):media.download('https://p16.tiktokcdn.com/image')
    def test_category_is_sent_to_public_source_and_unknown_category_rejected(self):
        video=dict(itemInfo=dict(itemID='123',title='Caption thật #food',createTime=1700000000),
            itemAuthorInfo=dict(handlerName='tester'),itemMetrics=dict(videoViews=50,videoViewsLifeTime=100))
        with patch('app.source.request',side_effect=[{'lastDailyEndTimestamp':1700000000},{'entityInfos':[video]}]) as request:
            items,_=source.collect(dict(country='VN',period=7,kind='video',category='11010'))
            self.assertEqual(request.call_args.kwargs['params']['contentLabelIDs'],'11010')
            self.assertEqual(items[0]['id'],'v:123')
        with patch('app.source.request',return_value={'lastDailyEndTimestamp':1700000000}):
            with self.assertRaises(source.SourceError):source.collect(dict(country='VN',period=7,kind='video',category='unknown'))

    def test_sponsorship_is_a_caption_flag_not_an_organic_guarantee(self):
        self.assertTrue(trends.sponsored_caption('#BàiđăngđượctàitrợbởiNestléViệtNam'))
        self.assertTrue(trends.sponsored_caption('#hoptaccungTH'))
        self.assertFalse(trends.sponsored_caption('Một chuyến xe ngẫu nhiên #storytelling'))
    def test_writing_metrics_measure_text_without_claiming_accuracy(self):
        body=dict(title='Câu chuyện nhỏ',paragraphs=[dict(text='Câu này lặp lại. Câu này lặp lại.',source_ids=['v:1']),
            dict(text=' '.join(['tiếng']*40)+'.',source_ids=['invented'])])
        measured=inspect(body,{'sources':[dict(entity_id='v:1')]})
        self.assertEqual(measured['repeated_sentences'],1)
        self.assertEqual(measured['long_sentences'],1)
        self.assertEqual(measured['sourced_paragraphs'],1)
        self.assertNotIn('accuracy',measured)
        self.assertTrue(any('lặp' in issue for issue in publication_issues(body,{'sources':[dict(entity_id='v:1')]})))

    def test_falling_source_cannot_support_slowing_growth_title(self):
        issues=publication_issues(dict(title='Tăng trưởng chậm lại',paragraphs=[]),dict(kind='hashtag',daily_growth_pct=-2,sources=[]))
        self.assertTrue(any('đang giảm' in issue for issue in issues))
    def test_growth_labels_do_not_call_popularity_rising(self):
        self.assertEqual(growth_state(dict(kind='hashtag',daily_growth_pct=-2)),'falling')
        self.assertEqual(growth_state(dict(kind='video_topic',observed_growth_pct_per_hour=0)),'flat')
        self.assertEqual(growth_state(dict(kind='video_topic',observed_growth_pct_per_hour=None)),'unmeasured')
        self.assertEqual(growth_state(dict(kind='video_topic',observed_growth_pct_per_hour=1.2)),'rising')
    def test_public_video_parser_preserves_real_counters(self):
        item=dict(id='123456789',desc='Caption #robot',createTime='1700000000',author={'uniqueId':'tester'},
                  statsV2={'playCount':'12345','diggCount':'98','commentCount':'7','shareCount':'6'})
        text='<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'+json.dumps({'__DEFAULT_SCOPE__':{'webapp.video-detail':{'itemInfo':{'itemStruct':item}}}})+'</script>'
        parsed=source.parse_video_page(text,'123456789','https://www.tiktok.com/@tester/video/123456789',2)
        self.assertEqual(parsed['views'],12345)
        self.assertEqual(parsed['likes'],98)
        self.assertIsNone(parsed['source_updated_at'])
        with self.assertRaises(source.SourceError):
            source.parse_video_page(text,'999','https://www.tiktok.com/video/999',1)

    def test_source_failure_is_not_empty_success(self):
        with self.assertRaises(source.SourceError):source.normalize_hashtags({'items':[]})
        with self.assertRaises(source.SourceError):source.integer(None,'views')
        with self.assertRaises(source.SourceError):source.parse_video_page('<html>login</html>','123','url',1)

    def test_hashtag_groups_and_score(self):
        self.assertEqual(trends.hashtags('#AI #ai #fyp #côngnghệ'),['ai','côngnghệ'])
        self.assertGreater(trends.score(1,10000,20),trends.score(10,10000,0))
        self.assertLessEqual(trends.score(1,10**15,1000),100)

    def test_unchanged_counters_do_not_become_new_blog_content(self):
        first={'sources':[dict(entity_id='v:1',views=100,observed_at='first')]}
        second={'sources':[dict(entity_id='v:1',views=100,observed_at='later')]}
        self.assertEqual(trends.content_fingerprint(first),trends.content_fingerprint(second))
        second['sources'][0]['views']=101
        self.assertNotEqual(trends.content_fingerprint(first),trends.content_fingerprint(second))

    def test_editorial_gate_requires_context_and_actionable_ideas(self):
        evidence={'sources':[dict(entity_id='h:1',title='#robot',provider='creative_center')]}
        article=dict(title='Phân tích chủ đề robot trong mẫu quan sát',summary='Một bản phân tích chỉ sử dụng dữ liệu được theo dõi.',
            caveat='Chưa có đủ dữ liệu để kết luận về toàn bộ TikTok.',
            paragraphs=[dict(heading='Nội dung quan sát',text='Chỉ có tên hashtag trong báo cáo, chưa có caption để mô tả nội dung.',source_ids=['h:1']) for _ in range(3)],
            publishable=True,editor_note='Đánh giá cấu trúc',topic_explanation='Chỉ có tên hashtag robot trong báo cáo, thiếu video và ngữ cảnh nên chưa thể mô tả chủ đề cụ thể.',
            creator_ideas=[dict(angle='Phân tích caption nguồn',hook='Caption này thực sự mô tả điều gì?',action='Thu thập thêm caption và đối chiếu ngữ cảnh trước khi chọn một góc viết cụ thể.',measure='So sánh thông tin nguồn giữa các mẫu được lấy theo thời gian, giữ nguyên tiêu chí phân tích.') for _ in range(2)],
            research_notes='Cần lấy thêm nhiều nguồn độc lập để biết hashtag này chỉ nội dung nào, không suy diễn từ tên và lượt xem.')
        checked=ai.validate_editorial(article,evidence)
        self.assertFalse(checked['publishable'])
        article['creator_ideas'][0].pop('measure')
        with self.assertRaises(ValueError):ai.validate_editorial(article,evidence)

    def test_ai_rejects_invented_sources_and_numbers(self):
        evidence={'sources':[{'entity_id':'h:1','title':'5 cặp anh em chơi robot #robot Tập 6 ngày 20/11','period':7,'views':69400000}],
                  'curve':[{'timestamp':1700000000,'value':100.0}],'daily_growth_pct':-2.52}
        article=dict(title='Tín hiệu về chủ đề robot',summary='Chủ đề đang có mặt trong mẫu dữ liệu công khai được theo dõi.',
            paragraphs=[dict(text='Đây là một nhận xét chỉ dựa trên phạm vi dữ liệu đang theo dõi.',source_ids=['h:1']) for _ in range(3)],
            caveat='Mẫu dữ liệu này không đại diện cho toàn bộ nền tảng TikTok.')
        ai.validate_article(article,evidence)
        article['summary']+=' Tên nguồn ghi Tập 6 ngày 20/11.'
        ai.validate_article(article,evidence)
        with self.assertRaises(ValueError):
            ai.validate_article(dict(article,summary=article['summary']+' Có 6 kênh đăng.'),evidence)
        ai.validate_article(dict(article,summary=article['summary']+' Tiêu đề ghi “5 cặp anh em chơi robot”.'),evidence)
        with self.assertRaises(ValueError):
            ai.validate_article(dict(article,summary=article['summary']+' Tiêu đề ghi “9 cặp anh em chơi robot”.'),evidence)
        article['summary']+=' Nguồn công bố 69,4 triệu lượt xem.'
        ai.validate_article(article,evidence)
        article['summary']+=' Kỳ báo cáo 7 ngày.'
        ai.validate_article(article,evidence)
        article['summary']+=' Chỉ số chuẩn hóa 100, biến động -2,52%.'
        ai.validate_article(article,evidence)
        article['paragraphs'][0]['source_ids']=['invented']
        with self.assertRaises(ValueError):ai.validate_article(article,evidence)
        article['paragraphs'][0]['source_ids']=['h:1'];article['summary']+=' Có 999 lượt xem.'
        with self.assertRaises(ValueError):ai.validate_article(article,evidence)

class QueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original=config.DB
        cls.schema='verify_'+uuid.uuid4().hex[:12]
        with connect() as db:db.execute('CREATE SCHEMA '+cls.schema)
        config.DB=cls.original+'?options=-csearch_path%3D'+cls.schema
        with connect() as db:
            db.execute((Path(__file__).parent/'schema.sql').read_text())
            db.execute((Path(__file__).parent/'migrate.sql').read_text())

    @classmethod
    def tearDownClass(cls):
        config.DB=cls.original
        with connect() as db:db.execute('DROP SCHEMA '+cls.schema+' CASCADE')

    def setUp(self):
        with connect() as db:db.execute('TRUNCATE observations,jobs,entities,posts,notifications,events,workers,trends,runtime,watchlist,trend_alerts,node_web_counts CASCADE')

    def test_writer_queues_new_sources_immediately_even_while_busy(self):
        from app.scheduler import analyze
        from psycopg.types.json import Jsonb
        source=dict(entity_id='v:new',title='Một hành trình khám phá những con đường miền núi cuối tuần',provider='tiktok_video_page',detection={'state':'rising_video'},observed_at=datetime.now(timezone.utc).isoformat(),url='https://www.tiktok.com/@test/video/12345')
        item=dict(id='new-topic',topic='#travel',score=80,basis='source_rank',evidence=dict(kind='video_topic',sources=[source],authors=1))
        with connect() as db:
            for n in range(4):
                db.execute("INSERT INTO posts(slug,trend_id,title,summary,body,evidence,model,generation_ms,publication_key) VALUES(%s,%s,'old','old','{}','{\"sources\":[]}','fixture',1,%s)",(f'old-{n}',f'old-{n}',f'old-{n}'))
        with patch('app.scheduler.load_candidates',return_value=[item]),patch.object(config,'NTFY_TOPIC',''):
            with connect() as db:analyze(db)
        job=queue.claim(['write']);self.assertIsNotNone(job)
        # Same topic, different video: an active writer and a recent post must not impose a cooldown.
        source['entity_id']='v:another';source['title']='Một chuyến đi khám phá vùng biển với câu chuyện hoàn toàn khác'
        from copy import deepcopy
        third=deepcopy(item);third['id']='third-topic'
        third['evidence']['sources'][0].update(entity_id='v:third',title='Một trải nghiệm làm bánh mới trong căn bếp cuối tuần')
        with patch('app.scheduler.load_candidates',return_value=[item,third]),patch.object(config,'NTFY_TOPIC',''):
            with connect() as db:analyze(db)
        self.assertIsNotNone(queue.claim(['write']))
        with patch('app.scheduler.load_candidates',return_value=[item,third]),patch.object(config,'NTFY_TOPIC',''):
            with connect() as db:
                analyze(db)
                self.assertEqual(db.execute("SELECT count(*) AS n FROM jobs WHERE kind='write'").fetchone()['n'],3)

    def test_fast_watch_rotates_and_excludes_disclosed_ads(self):
        from app.scheduler import fast_targets
        with connect() as db:
            for n in range(7):
                ident='v:'+str(100000+n)
                title='Tóm tắt TVC Pönnie quảng cáo' if n==0 else 'Một video du lịch có nội dung '+str(n)
                db.execute("INSERT INTO entities(id,kind,title,url) VALUES(%s,'video',%s,%s)",(ident,title,'https://www.tiktok.com/@test/video/'+str(100000+n)))
                job=enqueue(db,'refresh_video','fixture:'+str(n),{})
                db.execute("INSERT INTO observations(entity_id,job_id,provider,country,period,rank,views,worker_id) VALUES(%s,%s,'tiktok_video_page','VN',0,1,100,'fixture')",(ident,job))
            first=fast_targets(db)
            self.assertNotIn('v:100000',{r['id'] for r in first})
            self.assertEqual([r['id'] for r in first],[r['id'] for r in fast_targets(db)])
            for row in first:
                db.execute("UPDATE jobs SET priority=10 WHERE id IN (SELECT job_id FROM observations WHERE entity_id=%s)",(row['id'],))
            db.execute("DELETE FROM runtime WHERE key='fast_rotation'")
            second=fast_targets(db)
            self.assertIn('v:100006',{r['id'] for r in second})

    def test_all_three_remote_crawlers_share_jobs_and_master_waits_for_any_live_remote(self):
        with connect() as db:
            for node in (2,3,4):
                db.execute("INSERT INTO workers(id,role,meta) VALUES(%s,'crawler',%s)",
                    (f'node{node}-crawler',json.dumps(dict(node_id=str(node),crawler_mode='all'))))
            for n in range(6):enqueue(db,'collect' if n%2 else 'refresh_video',f'joint:{n}',{})
            db.execute("UPDATE workers SET heartbeat_at=now()-interval '46 seconds' WHERE id<>'node3-crawler'")
        with patch.object(config,'NODE_ID','1'):
            self.assertIsNone(queue.claim(['collect','refresh_video']))
        ids=[]
        for node in (2,3,4):
            with patch.object(config,'NODE_ID',str(node)),patch.object(config,'WORKER',f'node{node}-crawler'):
                for _ in range(2):ids.append(queue.claim(['collect','refresh_video'])['id'])
        self.assertEqual(len(set(ids)),6)
        with connect() as db:
            db.execute("UPDATE workers SET heartbeat_at=now()-interval '46 seconds'")
            enqueue(db,'collect','fallback-new',{})
        with patch.object(config,'NODE_ID','1'):
            self.assertIsNotNone(queue.claim(['collect']))

    def test_article_counters_follow_latest_direct_sample_without_changing_snapshot(self):
        from app.article_metrics import latest
        from psycopg.types.json import Jsonb
        evidence=dict(sources=[dict(entity_id='v:live',provider='tiktok_video_page',views=100,likes=10)])
        with connect() as db:
            db.execute("INSERT INTO entities(id,kind,title,url) VALUES('v:live','video','Caption','https://www.tiktok.com/@test/video/7700000000000000000')")
            for n,views in enumerate((100,200)):
                job=enqueue(db,'refresh_video',f'live:{n}',{})
                db.execute("INSERT INTO observations(entity_id,job_id,provider,country,period,rank,views,likes,worker_id) VALUES('v:live',%s,'tiktok_video_page','VN',0,1,%s,0,'node3-crawler')",(job,views))
            self.assertEqual(latest(db,evidence)['v:live']['views'],200)
            self.assertEqual(latest(db,evidence)['v:live']['likes'],0)
            self.assertEqual(evidence['sources'][0]['views'],100)

    def test_published_video_remains_in_background_collection(self):
        from app.scheduler import schedule_collection
        from psycopg.types.json import Jsonb
        evidence=dict(sources=[dict(entity_id='v:7700000000000000000',provider='tiktok_video_page',url='https://www.tiktok.com/@test/video/7700000000000000000')])
        with connect() as db:
            db.execute("INSERT INTO posts(slug,trend_id,title,summary,body,evidence,model,generation_ms,publication_key) VALUES('tracked','tracked','title','summary','{}',%s,'fixture',1,'tracked')",(Jsonb(evidence),))
            schedule_collection(db,1)
            self.assertIsNotNone(db.execute("SELECT id FROM jobs WHERE kind='refresh_video' AND payload->>'entity_id'='v:7700000000000000000'").fetchone())

    def test_master_waits_for_primary_then_reclaims_and_gets_actual_credit(self):
        from app.nodes import work_totals
        with connect() as db:
            db.execute("INSERT INTO workers(id,role,meta) VALUES('node2-discovery','crawler','{\"node_id\":\"2\",\"crawler_mode\":\"discovery\"}')")
            enqueue(db,'collect','remote',{})
        with patch.object(config,'NODE_ID','1'),patch.object(config,'WORKER','master-fallback'):
            self.assertIsNone(queue.claim(['collect']))
        with patch.object(config,'NODE_ID','2'),patch.object(config,'WORKER','node2-discovery'):
            original=queue.claim(['collect'])
        with connect() as db:
            db.execute("UPDATE workers SET heartbeat_at=now()-interval '46 seconds'")
            db.execute("UPDATE jobs SET lease_until=now()-interval '1 second' WHERE id=%s",(original['id'],))
        with patch.object(config,'NODE_ID','1'),patch.object(config,'WORKER','master-fallback'):
            recovered=queue.claim(['collect'])
            self.assertEqual(recovered['id'],original['id'])
            with connect() as db:queue.guard(db,recovered);queue.complete(db,recovered)
        with self.assertRaises(queue.LeaseLost):
            with connect() as db:queue.guard(db,original)
        with connect() as db:totals=work_totals(db)
        self.assertEqual(totals['1']['completed'],1)
        self.assertEqual(totals['2']['completed'],0)

    def test_completed_work_and_samples_belong_to_the_executing_node(self):
        from app.nodes import work_totals
        with connect() as db:
            db.execute("INSERT INTO workers(id,role,meta) VALUES('node3-video','crawler','{\"node_id\":\"3\",\"crawler_mode\":\"video\"}')")
            enqueue(db,'refresh_video','remote',{})
        with patch.object(config,'NODE_ID','3'),patch.object(config,'WORKER','node3-video'):
            job=queue.claim(['refresh_video'])
            with connect() as db:
                db.execute("INSERT INTO entities(id,kind,title,url) VALUES('v:12345','video','Fixture','https://www.tiktok.com/@test/video/12345')")
                db.execute("INSERT INTO observations(entity_id,job_id,country,period,rank,views,worker_id) VALUES('v:12345',%s,'VN',0,1,100,'node3-video')",(job['id'],))
                queue.guard(db,job);queue.complete(db,job)
        with connect() as db:totals=work_totals(db)
        self.assertEqual(totals['3']['completed'],1)
        self.assertEqual(totals['3']['samples'],1)
        self.assertEqual(totals['1']['completed'],0)
        self.assertEqual(totals['2']['completed'],0)

    def test_web_counter_uses_actual_serving_machine(self):
        from app.web import record_web_request
        from app.nodes import work_totals
        with patch.object(config,'NODE_ID','4'):
            record_web_request();record_web_request()
        with connect() as db:totals=work_totals(db)
        self.assertEqual(totals['4']['requests'],2)
        self.assertEqual(totals['1']['requests'],0)

    def test_public_notification_url_uses_valid_current_tunnel(self):
        from app.workers import public_url
        from app.db import runtime
        with connect() as db:runtime(db,'public_url',dict(url='https://real-test.trycloudflare.com'))
        self.assertEqual(public_url(),'https://real-test.trycloudflare.com')
        with connect() as db:runtime(db,'public_url',dict(url='https://evil.example'))
        self.assertEqual(public_url(),config.PUBLIC_URL)

    def test_fast_priority_and_coalescing_preserve_retry_backoff(self):
        url='https://www.tiktok.com/@test/video/123456789'
        with connect() as db:
            enqueue(db,'collect','background',{})
            ident=enqueue_refresh(db,url,1,1)
            self.assertIsNone(enqueue_refresh(db,url,1,2,fast=True))
        job=queue.claim(['collect','refresh_video'])
        self.assertEqual(job['id'],ident)
        queue.fail(job,'HTTP 429')
        with connect() as db:
            self.assertIsNone(enqueue_refresh(db,url,1,3,fast=True))
            self.assertEqual(db.execute("SELECT count(*) AS n FROM jobs WHERE kind='refresh_video'").fetchone()['n'],1)
        self.assertIsNone(queue.claim(['refresh_video']))

    def test_concurrent_refresh_schedules_create_one_active_task(self):
        def schedule(bucket):
            with connect() as db:return enqueue_refresh(db,'https://www.tiktok.com/@test/video/123456789',1,bucket,fast=True)
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(schedule,[1,2]))
        self.assertEqual(sum(r is not None for r in results),1)

    def test_discovery_coalesces_only_active_matching_requests(self):
        payload=dict(country='VN',period=7,kind='video')
        with connect() as db:
            enqueue_collect(db,'first',payload)
            self.assertIsNone(enqueue_collect(db,'second',payload))
        job=queue.claim(['collect'])
        with connect() as db:
            queue.complete(db,job)
            self.assertIsNotNone(enqueue_collect(db,'third',payload))

    def test_alerts_are_independent_of_writer_bounded_and_do_not_repeat(self):
        with patch.object(config,'NTFY_TOPIC','test-topic'):
            with connect() as db:
                item=dict(id='topic',topic='#topic',score=100,evidence=dict(kind='video_topic',sources=[dict(provider='tiktok_video_page',detection={'state':'rising_video'},url='https://www.tiktok.com/@a/video/12345')],observed_growth_pct_per_hour=1))
                ident=maybe_alert(db,item,None)
                self.assertIsNotNone(ident)
                self.assertIsNone(maybe_alert(db,item,None))
                for key in ['two','three']:
                    item['id']=key
                    self.assertIsNotNone(maybe_alert(db,item,None))
                item['id']='four'
                self.assertIsNone(maybe_alert(db,item,None))
                jobs=db.execute('SELECT kind,priority FROM jobs').fetchall()
                self.assertEqual(len(jobs),3)
                self.assertTrue(all(j['kind']=='notify' and j['priority']==20 for j in jobs))

    def test_known_flat_topic_and_unqualified_sources_do_not_alert(self):
        with patch.object(config,'NTFY_TOPIC','test-topic'):
            with connect() as db:
                item=dict(id='topic',topic='#topic',score=100,evidence=dict(kind='video_topic',sources=[dict(provider='tiktok_video_page',detection={'state':'rising_video'})],observed_growth_pct_per_hour=0))
                self.assertIsNone(maybe_alert(db,item,dict(evidence=item['evidence'])))
                item['evidence']['sources'][0]['detection']['state']='watch'
                self.assertIsNone(maybe_alert(db,item,None))
                item['score']=100;item['evidence']['sources']=[]
                self.assertIsNone(maybe_alert(db,item,None))

    def test_notifier_records_delivery_without_any_blog_post(self):
        import httpx
        from app.workers import notify
        with patch.object(config,'NTFY_TOPIC','test-topic'):
            with connect() as db:
                ident=maybe_alert(db,dict(id='topic',topic='#topic',score=100,evidence=dict(kind='video_topic',sources=[dict(provider='tiktok_video_page',detection={'state':'rising_video'},url='https://www.tiktok.com/@a/video/12345')])),None)
            job=queue.claim(['notify'])
            response=httpx.Response(200,json=dict(id='test-receipt'),request=httpx.Request('POST','https://ntfy.sh'))
            with patch('app.workers.httpx.Client') as client:
                client.return_value.__enter__.return_value.post.return_value=response
                notify(job)
                self.assertIn('Chủ đề mới trong mẫu',client.return_value.__enter__.return_value.post.call_args.kwargs['json']['message'])
            with connect() as db:
                row=db.execute('SELECT sent_at,receipt FROM trend_alerts WHERE id=%s',(ident,)).fetchone()
                self.assertIsNotNone(row['sent_at']);self.assertEqual(row['receipt'],'test-receipt')
                self.assertEqual(db.execute('SELECT count(*) AS n FROM posts').fetchone()['n'],0)

    def test_fast_selection_is_capped_and_excluded_from_background(self):
        from app.scheduler import schedule_fast,schedule_collection
        with connect() as db:
            job=enqueue(db,'collect','fixture',{})
            for n in range(30):
                ident='v:'+str(100000+n);url='https://www.tiktok.com/@test/video/'+str(100000+n)
                db.execute("INSERT INTO entities(id,kind,title,url) VALUES(%s,'video','Fixture',%s)",(ident,url))
                for provider in ['creative_center','tiktok_video_page']:
                    db.execute("INSERT INTO observations(entity_id,job_id,provider,country,period,rank,views,worker_id) VALUES(%s,%s,%s,'VN',%s,%s,100,'fixture')",(ident,job if provider=='creative_center' else enqueue(db,'refresh_video','fixture:'+str(n),{}),provider,7 if provider=='creative_center' else 0,n+1))
            fast=schedule_fast(db,1)
            schedule_collection(db,1)
            self.assertEqual(len(fast),5)
            rows=db.execute("SELECT payload,priority FROM jobs WHERE kind='refresh_video' AND payload ? 'entity_id'").fetchall()
            self.assertEqual(len(rows),25)
            self.assertEqual(len({r['payload']['entity_id'] for r in rows}),25)
            self.assertEqual(sum(r['priority']==10 for r in rows),5)

    def test_two_workers_do_not_claim_same_job(self):
        with connect() as db:
            enqueue(db,'collect','one',{});enqueue(db,'collect','two',{})
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:queue.claim(['collect']),range(2)))
        self.assertEqual(len({r['id'] for r in results}),2)

    def test_expired_lease_is_reclaimed_and_old_worker_cannot_commit(self):
        with connect() as db:enqueue(db,'collect','crash',{})
        old=queue.claim(['collect'])
        with connect() as db:db.execute("UPDATE jobs SET lease_until=now()-interval '1 second' WHERE id=%s",(old['id'],))
        new=queue.claim(['collect'])
        self.assertEqual(old['id'],new['id']);self.assertNotEqual(old['lease_token'],new['lease_token'])
        with self.assertRaises(queue.LeaseLost):
            with connect() as db:queue.guard(db,old)
        with connect() as db:queue.guard(db,new);queue.complete(db,new)
        self.assertIsNone(queue.claim(['collect']))

    def test_dedup_and_retry_are_durable(self):
        with connect() as db:
            self.assertIsNotNone(enqueue(db,'collect','same',{}))
            self.assertIsNone(enqueue(db,'collect','same',{}))
        job=queue.claim(['collect']);queue.fail(job,'HTTP 429')
        with connect() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
        self.assertEqual(row['status'],'pending');self.assertEqual(row['last_error'],'HTTP 429')
        self.assertIsNone(queue.claim(['collect']))

if __name__=='__main__':unittest.main(verbosity=2)

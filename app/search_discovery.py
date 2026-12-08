"""Discover public video URLs from rendered search; never bypass challenges."""
import re,time,signal,threading,sys
from urllib.parse import quote,urlparse
from . import config as c,runner
from .db import connect,enqueue_refresh,event,runtime
from .source import throttle,SourceError

QUERIES=['xu hướng','ẩm thực','du lịch','âm nhạc','đời sống','công nghệ','giải trí','thời trang']

def validate_links(values):
    result=[]
    for value in values:
        parsed=urlparse(value)
        if parsed.scheme=='https' and parsed.hostname=='www.tiktok.com' and re.fullmatch(r'/@[\w.]+/video/\d{15,25}',parsed.path):
            url='https://www.tiktok.com'+parsed.path
            if url not in result:result.append(url)
    return result[:20]

def read_search(context,query):
    throttle()
    page=context.pages[0] if context.pages else context.new_page()
    page.goto('https://www.tiktok.com/search?q='+quote(query),wait_until='domcontentloaded',timeout=45000)
    try:page.locator('a[href*="/video/"]').first.wait_for(state='attached',timeout=20000)
    except Exception as exc:raise SourceError('Search did not expose public video links; login, challenge or layout change may require manual attention') from exc
    urls=validate_links(page.locator('a[href*="/video/"]').evaluate_all('(nodes)=>nodes.map(node=>node.href)'))
    if not urls:raise SourceError('Search returned no valid public video URLs')
    return urls[:10]

def discover(query,context=None):
    if context is not None:return read_search(context,query)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True)
        try:
            context=browser.new_context(locale='vi-VN')
            return read_search(context,query)
        finally:browser.close()

def cycle(query,context=None):
    urls=discover(query,context=context)
    with connect() as db:
        jobs=[enqueue_refresh(db,url,index+1,'search:'+str(int(time.time()//600))) for index,url in enumerate(urls)]
        for ident in jobs:
            if ident:db.execute('UPDATE jobs SET priority=5 WHERE id=%s',(ident,))
        runtime(db,'search_discovery',dict(status='ok',query=query,links=len(urls),jobs_created=sum(bool(j) for j in jobs),at=time.time(),node_id=c.NODE_ID))
    event('source.search_discovered',query=query,links=len(urls),jobs_created=sum(bool(j) for j in jobs))
    return urls

def run():
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:runner.stop.set())
    threading.Thread(target=runner.heartbeat,daemon=True).start()
    while not runner.stop.is_set():
        query=QUERIES[int(time.time()//600)%len(QUERIES)]
        try:cycle(query)
        except Exception as exc:
            with connect() as db:runtime(db,'search_discovery',dict(status='needs_attention',query=query,error=type(exc).__name__,at=time.time(),node_id=c.NODE_ID))
            event('source.search_failed',level='WARNING',query=query,error=str(exc)[:350])
        runner.stop.wait(600)

if __name__=='__main__':
    if '--once' in sys.argv:cycle(sys.argv[sys.argv.index('--once')+1] if len(sys.argv)>sys.argv.index('--once')+1 else 'xu hướng')
    else:run()

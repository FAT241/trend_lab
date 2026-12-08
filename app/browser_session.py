"""Visible crawler browser. The owner signs in through a private VNC console."""
import signal
import threading
import time
from pathlib import Path
from playwright.sync_api import sync_playwright
from . import runner,config as c
from .db import connect,runtime,event
from .search_discovery import QUERIES,cycle

CONTROL=Path('/browser-control/auto-enabled')

def status(state,**details):
    with connect() as db:
        runtime(db,'search_discovery',dict(status=state,at=time.time(),node_id=c.NODE_ID,**details))

def run():
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:runner.stop.set())
    threading.Thread(target=runner.heartbeat,daemon=True).start()
    with sync_playwright() as p:
        context=p.chromium.launch_persistent_context('/browser-profile',headless=False,
            locale='vi-VN',viewport=None,accept_downloads=False)
        try:
            page=context.pages[0] if context.pages else context.new_page()
            if not CONTROL.exists():
                status('waiting_for_owner_login')
                page.goto('https://www.tiktok.com/login',wait_until='domcontentloaded',timeout=45000)
            next_cycle=0
            while not runner.stop.is_set():
                if CONTROL.exists() and time.monotonic()>=next_cycle:
                    query=QUERIES[int(time.time()//600)%len(QUERIES)]
                    try:cycle(query,context=context)
                    except Exception as exc:
                        status('needs_attention',query=query,error=type(exc).__name__)
                        event('source.search_failed',level='WARNING',query=query,error=str(exc)[:250])
                    next_cycle=time.monotonic()+600
                page.wait_for_timeout(500)
        finally:context.close()

if __name__=='__main__':run()

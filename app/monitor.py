"""Node 2 checks the shared heartbeat table independently of the scheduler."""
import signal,threading
from datetime import datetime,timezone
from .db import connect,event,runtime
from . import runner

def run():
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:runner.stop.set())
    threading.Thread(target=runner.heartbeat,daemon=True).start()
    event('monitor.started')
    while not runner.stop.is_set():
        try:
            with connect() as db:
                rows=db.execute("SELECT id,heartbeat_at>now()-interval '45 seconds' AS online FROM workers ORDER BY id").fetchall()
                runtime(db,'node2_monitor',dict(at=datetime.now(timezone.utc).isoformat(),workers=rows))
            event('monitor.checked',online=sum(r['online'] for r in rows),total=len(rows))
        except Exception as exc:event('monitor.failed',level='ERROR',error=type(exc).__name__)
        runner.stop.wait(60)

if __name__=='__main__':run()

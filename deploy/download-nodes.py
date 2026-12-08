"""Only bind on the VPN; onboarding files are never exposed by Cloudflare."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import shutil

ROOT=Path('/home/fat/trend-onboarding')
FILES={'trend-lab-image.tar.gz','trend-lab-image.tar.gz.sha256',
       'trend-node2.tar.gz','trend-node3.tar.gz','trend-node4.tar.gz'}

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        name=self.path.removeprefix('/')
        if name not in FILES or not (ROOT/name).is_file():
            self.send_error(404);return
        self.send_response(200)
        self.send_header('Content-Type','application/gzip' if name.endswith('.gz') else 'text/plain')
        self.send_header('Content-Length',str((ROOT/name).stat().st_size))
        self.send_header('Cache-Control','no-store');self.end_headers()
        with (ROOT/name).open('rb') as file:
            try:shutil.copyfileobj(file,self.wfile)
            except (BrokenPipeError,ConnectionResetError):pass

if __name__=='__main__':ThreadingHTTPServer(('100.95.10.103',8090),Handler).serve_forever()

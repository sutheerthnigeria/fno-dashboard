"""Serve only the generated dashboard on loopback. No file browsing or orders."""
import argparse
import http.server
import json
from pathlib import Path


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path=self.path.split("?",1)[0]
        if path in ("/","/research-app.html"):
            try:
                body=self.server.dashboard.read_bytes()
            except OSError:
                self.send_error(503,"Dashboard unavailable")
                return
            content="text/html; charset=utf-8"
        elif path=="/health":
            body=json.dumps({"ok":self.server.dashboard.is_file()}).encode()
            content="application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type",content)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self,format,*args):
        pass


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("dashboard",type=Path)
    parser.add_argument("--port",type=int,default=8081)
    args=parser.parse_args()
    server=http.server.ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    server.dashboard=args.dashboard
    server.serve_forever()

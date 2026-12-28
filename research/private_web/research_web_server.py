"""Serve only the generated dashboard on loopback. No file browsing or orders."""
import argparse
import http.server
import json
import mimetypes
import re
from pathlib import Path
from urllib.parse import unquote

FO_SITE=Path("/home/deploy/fo-dashboard-mirror/site").resolve()
FO_ASSETS=Path("/home/deploy/private-research/fo-assets")


def fo_content(path):
    """Allow only public dashboard assets from the dedicated mirror."""
    if path=="/fo/vendor/echarts.min.js":
        file=FO_ASSETS/"echarts.min.js"
    else:
        relative=path.removeprefix("/fo/")
        if relative in ("","index.html"):
            relative="index.html"
        elif relative not in ("app.js","style.css") and not re.fullmatch(
            r"data/(?:(?:history|profiles|valuechain|news|optionchain)/)?[A-Za-z0-9_&-]+\.json",relative):
            raise FileNotFoundError()
        file=(FO_SITE/relative).resolve()
        if not file.is_relative_to(FO_SITE):
            raise FileNotFoundError()
    body=file.read_bytes()
    if file==FO_SITE/"index.html":
        body=body.replace(b"https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js",
                          b"/fo/vendor/echarts.min.js")
    return body,mimetypes.guess_type(str(file))[0] or "application/octet-stream"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path=unquote(self.path.split("?",1)[0])
        if path in ("/","/research-app.html"):
            try:
                body=self.server.dashboard.read_bytes()
                version=str(self.server.dashboard.stat().st_mtime_ns).encode()
                body=body.replace(b"<!--DASHBOARD_VERSION-->",b'<meta name="dashboard-version" content="'+version+b'">')
            except OSError:
                self.send_error(503,"Dashboard unavailable")
                return
            content="text/html; charset=utf-8"
        elif path.startswith("/fo/"):
            try:
                body,content=fo_content(path)
            except (OSError,ValueError):
                self.send_error(404)
                return
        elif path=="/health":
            body=json.dumps({"ok":self.server.dashboard.is_file()}).encode()
            content="application/json"
        elif path=="/api/fo-status":
            status=self.server.dashboard.parent/"fo-smartapi-status.json"
            try:
                body=status.read_bytes() if status.exists() else b'{"state":"waiting_for_cooldown"}'
            except OSError:
                body=b'{"state":"unavailable"}'
            content="application/json"
        elif path=="/api/fo-quotes":
            snapshot=self.server.dashboard.parent/"angel-market"/"fo-latest.json"
            try:
                body=snapshot.read_bytes() if snapshot.exists() else b'{"state":"unavailable"}'
            except OSError:
                body=b'{"state":"unavailable"}'
            content="application/json"
        elif path=="/api/dashboard-version":
            files=[FO_SITE/"data"/n for n in ("market.json","latest.json")]
            try:
                body=json.dumps(dict(
                    dashboard=str(self.server.dashboard.stat().st_mtime_ns),
                    fo=[str(p.stat().st_mtime_ns) for p in files if p.exists()]
                )).encode()
            except OSError:
                body=b"{}"
            content="application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type",content)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","SAMEORIGIN")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; font-src 'self'; frame-src 'self'; base-uri 'none'; frame-ancestors 'self'")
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

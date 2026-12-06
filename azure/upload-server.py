#!/usr/bin/env python3
"""Cloud Shell only: a one-purpose upload page on port 8080, reached through Cloud Shell's authenticated Web preview.
Files are written to ~/up/ (names restricted to [A-Za-z0-9._-]); nothing is stored elsewhere and no credential is involved.
Run: python3 upload-server.py   then open Web preview -> port 8080."""
import http.server, os, re, html
UP = os.path.expanduser("~/up"); os.makedirs(UP, exist_ok=True)
PAGE = b"""<!doctype html><title>upload</title><input id=f type=file multiple><button id=b>send</button><pre id=o></pre>
<script>b.onclick=async()=>{for(const x of f.files){const r=await fetch('up?name='+encodeURIComponent(x.name),{method:'POST',body:x});
o.textContent+=x.name+' '+x.size+' '+r.status+'\\n'}}</script>"""
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(PAGE)
    def do_POST(self):
        m = re.search(r"name=([A-Za-z0-9._-]{1,80})$", self.path)
        n = int(self.headers.get("Content-Length", "0"))
        if not m or n > 8_000_000: self.send_response(400); self.end_headers(); return
        data = self.rfile.read(n); open(os.path.join(UP, m.group(1)), "wb").write(data)
        self.send_response(201); self.end_headers(); print("saved", m.group(1), len(data), flush=True)
    def log_message(self, *a): pass
import sys
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8080), H).serve_forever()

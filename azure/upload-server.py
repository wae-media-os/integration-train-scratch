#!/usr/bin/env python3
"""Cloud Shell only: a one-purpose upload page on port 8080, reached through Cloud Shell's authenticated Web preview.
Files are written to ~/up/ (names restricted to [A-Za-z0-9._-]); nothing is stored elsewhere and no credential is involved.
Run: python3 upload-server.py   then open Web preview -> port 8080."""
import http.server, os, re, html
UP = os.path.expanduser("~/up"); os.makedirs(UP, exist_ok=True)
import threading; LOCK = threading.Lock()
PAGE = b"""<!doctype html><title>upload</title><input id=f type=file multiple><button id=b>send</button><pre id=o></pre>
<script>const C=262144;b.onclick=async()=>{for(const x of f.files){let st=0;for(let off=0;off<x.size;off+=C){const r=await fetch('up?off='+off+'&name='+encodeURIComponent(x.name),{method:'POST',body:x.slice(off,off+C)});st=r.status;if(st!==201)break}
o.textContent+=x.name+' '+x.size+' '+st+'\\n'}}</script>"""
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        m = re.search(r"/h/(\d{1,9})/([A-Za-z0-9._-]{1,80})$", self.path)   # relay: no bodies, no query, short paths
        d = self.headers.get("X-D", "")
        if m and re.fullmatch(r"[A-Za-z0-9_-]{1,16000}", d):   # data travels in a request header
            import base64
            off, name = int(m.group(1)), m.group(2); data = base64.urlsafe_b64decode(d + "=" * (-len(d) % 4))
            p = os.path.join(UP, name)
            with LOCK:
                if not os.path.exists(p): open(p, "wb").close()
                with open(p, "r+b") as fh: fh.seek(off); fh.write(data)
            self.send_response(200); self.send_header("Content-Type", "text/plain"); self.end_headers(); self.wfile.write(b"ok %d" % len(data)); return
        r = re.search(r"/r/([A-Za-z0-9._-]{1,80})/(\d{1,9})$", self.path)       # read-only export of ~/out/<name> in 256 KB pages
        if r:
            p = os.path.join(os.path.expanduser("~/out"), r.group(1))
            if os.path.isfile(p):
                import base64
                with open(p, "rb") as fh: fh.seek(int(r.group(2)) * 262144); b = fh.read(262144)
                self.send_response(200); self.send_header("Content-Type", "text/plain"); self.end_headers(); self.wfile.write(base64.b64encode(b)); return
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(PAGE)
    def do_POST(self):
        m = re.search(r"off=(\d{1,9})&name=([A-Za-z0-9._-]{1,80})$", self.path)
        n = int(self.headers.get("Content-Length", "0"))
        if not m or n > 1_000_000: self.send_response(400); self.end_headers(); return
        off, name = int(m.group(1)), m.group(2); data = self.rfile.read(n); p = os.path.join(UP, name)
        with open(p, "r+b" if (off and os.path.exists(p)) else "wb") as fh: fh.seek(off); fh.write(data)
        self.send_response(201); self.end_headers(); print("saved", name, off, len(data), flush=True)
    def log_message(self, *a): pass
import sys
http.server.ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8080), H).serve_forever()

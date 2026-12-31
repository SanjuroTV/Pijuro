"""Serves a stand-in for Sanjuro as a release, for the launcher to install: a web server that says what it finds. Runs in the container."""
import hashlib
import http.server
import io
import json
import sys
import zipfile

START = '''
import http.server, json, os, pathlib, sys, time
what = sys.argv[1]
if what == "background":
    time.sleep(100000)
if what != "web":
    sys.exit()

def can(do):
    try:
        do()
        return True
    except OSError:
        return False

def look():
    media = pathlib.Path(os.environ["SANJURO_MEDIA_DIR"])
    return {"env": dict(os.environ), "uid": os.getuid(), "videos": sorted(p.name for p in media.iterdir()),
            "writes": {where: can(lambda: pathlib.Path(where, "try").touch()) for where in (str(media), "/etc", "/usr/lib/pijuro", "/var/lib/sanjuro")},
            "sees": {where: can(lambda: os.listdir(where)) for where in ("/media", "/mnt", "/srv", "/home")}}

class Web(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(look()).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *_):
        pass
http.server.ThreadingHTTPServer(("0.0.0.0", int(os.environ["SANJURO_LAUNCHER_PORT"])), Web).serve_forever()
'''
FLASK = '''
import os, sys
print("flask", *sys.argv[1:], os.getuid(), os.environ["SANJURO_DATA_DIR"], os.environ.get("SANJURO_MINE"))
'''
file = io.BytesIO()
with zipfile.ZipFile(file, "w") as code:
    for name, text in {"sanjuro/__init__.py": "", "sanjuro/start.py": START, "flask/__init__.py": "", "flask/__main__.py": FLASK, "requirements.txt": ""}.items():
        code.writestr(name, text)
said = {"version": "0.9.0", "python": ["3.13"], "launcher": 1, "notes": "",
        "file": {"name": "sanjuro-0.9.0.zip", "size": len(file.getvalue()), "sha256": hashlib.sha256(file.getvalue()).hexdigest()}}


class Releases(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = file.getvalue() if self.path.endswith(".zip") else json.dumps(said).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Releases).serve_forever()

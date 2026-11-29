"""Damla local app: talks to GitHub, downloads compressed files, serves the player.

Run:  python app/server.py   then open http://127.0.0.1:8766
Needs: pip install cryptography
"""
import base64
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DAMLA_DATA") or os.path.join(os.path.dirname(ROOT), "data")
MEDIA = os.path.join(DATA, "media")
CONFIG_FILE = os.path.join(DATA, "config.json")
JOBS_FILE = os.path.join(DATA, "jobs.json")
PORT = int(os.environ.get("DAMLA_PORT") or 8766)
POLL_SEC = 20
PROBE_TIMEOUT = 30 * 60
COMPRESS_TIMEOUT = 7 * 3600
WORKFLOW = "damla.yml"

sys.path.insert(0, os.path.join(os.path.dirname(ROOT), "worker"))
import crypt  # noqa: E402

os.makedirs(MEDIA, exist_ok=True)
lock = threading.RLock()


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


config = load(CONFIG_FILE, {"token": "", "repo": ""})
if not config.get("key"):  # AES key shared with the GitHub secret DAMLA_KEY
    config["key"] = base64.b64encode(os.urandom(32)).decode()
    save(CONFIG_FILE, config)
state = load(JOBS_FILE, {"jobs": {}, "stats": {"downloaded": 0, "saved": 0}})


def persist():
    with lock:
        save(JOBS_FILE, state)


# ---------------- GitHub ----------------

class GitHubError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


no_redirect = urllib.request.build_opener(NoRedirect)


def gh(method, path, body=None, ok404=False):
    if not config.get("token") or not config.get("repo"):
        raise GitHubError("Ayarlardan GitHub anahtarını ve depo adını girin.")
    url = path if path.startswith("http") else f"https://api.github.com{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {config['token']}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "damla",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404 and ok404:
            return None
        msg = e.read().decode(errors="replace")[:300]
        raise GitHubError(f"GitHub {e.code}: {msg}")
    except urllib.error.URLError as e:
        raise GitHubError(f"Bağlantı hatası: {e.reason}")


_branch = {}


def default_branch():
    repo = config["repo"]
    if repo not in _branch:
        _branch[repo] = gh("GET", f"/repos/{repo}")["default_branch"]
    return _branch[repo]


def dispatch(job, action):
    payload = crypt.seal_json({"url": job["url"], "action": action, "mode": job["mode"]}, config["key"])
    gh("POST", f"/repos/{config['repo']}/actions/workflows/{WORKFLOW}/dispatches", {
        "ref": default_branch(),
        "inputs": {"job_id": job["id"], "payload": payload},
    })


_rel_cache = {"t": 0, "list": []}


def release(tag):
    """Results are draft releases (hidden from public), so search the list."""
    if time.time() - _rel_cache["t"] > 5:
        _rel_cache["list"] = gh("GET", f"/repos/{config['repo']}/releases?per_page=100") or []
        _rel_cache["t"] = time.time()
    return next((r for r in _rel_cache["list"] if r["tag_name"] == tag), None)


def delete_release(rel):
    if not rel:
        return
    try:
        gh("DELETE", f"/repos/{config['repo']}/releases/{rel['id']}")
        gh("DELETE", f"/repos/{config['repo']}/git/refs/tags/{rel['tag_name']}", ok404=True)
    except GitHubError:
        pass


def asset_url(asset_id):
    """Resolve asset to signed download URL (do not send token to storage host)."""
    req = urllib.request.Request(
        f"https://api.github.com/repos/{config['repo']}/releases/assets/{asset_id}",
        headers={"Authorization": f"Bearer {config['token']}",
                 "Accept": "application/octet-stream", "User-Agent": "damla"})
    try:
        no_redirect.open(req, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return e.headers["Location"]
        raise GitHubError(f"GitHub {e.code}")
    raise GitHubError("İndirme adresi alınamadı.")


def fetch_small(asset):
    with urllib.request.urlopen(asset_url(asset["id"]), timeout=60) as r:
        raw = r.read()
    if asset["name"].endswith(".enc"):
        raw = crypt.unseal(raw, config["key"])
    return json.loads(raw)


def download(job, asset):
    """Resumable download into media folder."""
    plain = asset["name"][:-4] if asset["name"].endswith(".enc") else asset["name"]
    name = job["id"] + os.path.splitext(plain)[1]
    final = os.path.join(MEDIA, name)
    part = final + ".part"
    total = asset["size"]
    while True:
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have >= total:
            break
        req = urllib.request.Request(asset_url(asset["id"]),
                                     headers={"Range": f"bytes={have}-", "User-Agent": "damla"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab") as f:
                if r.status == 200 and have:  # server ignored Range
                    f.truncate(0)
                    have = 0
                while True:
                    chunk = r.read(64 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    with lock:
                        state["stats"]["downloaded"] += len(chunk)
                        job["got"] = have = have + len(chunk)
                        job["size"] = total
        except (urllib.error.URLError, OSError, TimeoutError):
            persist()
            time.sleep(10)  # connection dropped: resume from where it stopped
    if asset["name"].endswith(".enc"):
        crypt.unseal_file(part, final, config["key"])
        os.remove(part)
    else:
        os.replace(part, final)
    return name


# ---------------- Job worker ----------------

def set_job(job, **kw):
    with lock:
        job.update(kw)
        job["updated"] = time.time()
    persist()


def handle(job):
    st = job["status"]
    age = time.time() - job.get("since", job["created"])
    if st == "probing":
        rel = release(f"p-{job['id']}")
        if not rel:
            if age > PROBE_TIMEOUT:
                set_job(job, status="error", error="Bilgi alma zaman aşımına uğradı.")
            return
        asset = rel["assets"][0] if rel["assets"] else None
        if not asset:
            return
        info = fetch_small(asset)
        delete_release(rel)
        if "error" in info:
            set_job(job, status="error", error="Bilgi alınamadı. Link veya çerez sorunlu olabilir.")
        else:
            set_job(job, status="probed", info=info, title=info.get("title") or job["url"])
    elif st == "compressing":
        rel = release(f"c-{job['id']}")
        if not rel:
            if age > COMPRESS_TIMEOUT:
                set_job(job, status="error", error="Sıkıştırma zaman aşımına uğradı.")
            return
        asset = next((a for a in rel["assets"] if a["name"].endswith(".enc")), None)
        if not asset:
            set_job(job, status="error", error="Sıkıştırma başarısız oldu.")
            delete_release(rel)
            return
        set_job(job, status="downloading", size=asset["size"], got=0)
        name = download(job, asset)
        delete_release(rel)
        orig = (job.get("info") or {}).get("original_mb") or 0
        with lock:
            saved = max(int(orig * 1e6) - asset["size"], 0)
            state["stats"]["saved"] += saved
        set_job(job, status="ready", file=name, size=asset["size"], saved=saved)


def worker():
    while True:
        with lock:
            jobs = [j for j in state["jobs"].values() if j["status"] in ("probing", "compressing", "downloading")]
        for job in jobs:
            try:
                if job["status"] == "downloading":  # app restarted mid download
                    job["status"] = "compressing"
                handle(job)
            except GitHubError as e:
                set_job(job, last_error=str(e))
            except Exception as e:  # keep worker alive
                set_job(job, last_error=f"{type(e).__name__}: {e}")
        time.sleep(POLL_SEC)


# ---------------- HTTP ----------------

YT = re.compile(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([\w-]{11})")


def public_state():
    with lock:
        return {
            "jobs": sorted(state["jobs"].values(), key=lambda j: -j["created"]),
            "stats": state["stats"],
            "configured": bool(config.get("token") and config.get("repo")),
            "repo": config.get("repo", ""),
        }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self.send_file(os.path.join(ROOT, "static", "index.html"))
        if path.startswith("/static/"):
            return self.send_file(os.path.join(ROOT, "static", os.path.basename(path)))
        if path == "/api/state":
            return self.send_json(public_state())
        if path.startswith("/media/"):
            return self.send_file(os.path.join(MEDIA, os.path.basename(unquote(path))))
        self.send_error(404)

    def do_POST(self):
        path = urlparse(self.path).path
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            return self.send_json({"error": "İzin yok."}, 403)  # block other websites
        try:
            data = self.body()
            if path == "/api/settings":
                if data.get("token"):
                    config["token"] = data["token"].strip()
                if data.get("repo"):
                    config["repo"] = data["repo"].strip().strip("/")
                save(CONFIG_FILE, config)
                gh("GET", f"/repos/{config['repo']}")  # validate
                return self.send_json({"ok": True})
            if path == "/api/probe":
                url = (data.get("url") or "").strip()
                m = YT.search(url)
                if not m:
                    return self.send_json({"error": "Geçerli bir YouTube linki değil."}, 400)
                mode = "audio" if data.get("mode") == "audio" else "video"
                job = {"id": secrets.token_hex(5), "url": f"https://www.youtube.com/watch?v={m.group(1)}",
                       "mode": mode, "status": "probing", "title": url, "created": time.time()}
                job["since"] = job["created"]
                dispatch(job, "probe")
                with lock:
                    state["jobs"][job["id"]] = job
                persist()
                return self.send_json(job)
            job = state["jobs"].get(data.get("id"))
            if not job:
                return self.send_json({"error": "Bulunamadı."}, 404)
            if path == "/api/approve" and job["status"] == "probed":
                dispatch(job, "compress")
                set_job(job, status="compressing", since=time.time())
                return self.send_json(job)
            if path == "/api/delete":
                if job.get("file"):
                    try:
                        os.remove(os.path.join(MEDIA, job["file"]))
                    except OSError:
                        pass
                with lock:
                    state["jobs"].pop(job["id"], None)
                persist()
                return self.send_json({"ok": True})
            if path == "/api/retry" and job["status"] == "error":
                action = "compress" if job.get("info") else "probe"
                dispatch(job, action)
                set_job(job, status="compressing" if action == "compress" else "probing",
                        since=time.time(), error=None, last_error=None)
                return self.send_json(job)
            self.send_json({"error": "Geçersiz istek."}, 400)
        except GitHubError as e:
            self.send_json({"error": str(e)}, 502)

    def send_file(self, fp):
        if not os.path.isfile(fp):
            return self.send_error(404)
        ext = os.path.splitext(fp)[1].lower()
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".mp4": "video/mp4", ".ogg": "audio/ogg",
                 ".svg": "image/svg+xml"}.get(ext, "application/octet-stream")
        size = os.path.getsize(fp)
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and size:
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else end
            elif m.group(2):
                start = max(size - int(m.group(2)), 0)
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                return self.end_headers()
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            with open(fp, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Damla çalışıyor: http://127.0.0.1:{PORT}")
    if not os.environ.get("DAMLA_NO_BROWSER"):
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    srv.serve_forever()

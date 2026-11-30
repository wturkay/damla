"""Damla local app: talks to GitHub, downloads compressed files, serves the player.

Run:  python app/server.py   then open http://127.0.0.1:8766
Needs: pip install cryptography
"""
import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DAMLA_DATA") or os.path.join(os.path.dirname(ROOT), "data")
MEDIA = os.path.join(DATA, "media")
CONFIG_FILE = os.path.join(DATA, "config.json")
JOBS_FILE = os.path.join(DATA, "jobs.json")
PORT = int(os.environ.get("DAMLA_PORT") or 8766)
POLL_SEC = 20
POLL_FAST = 5
PROBE_TIMEOUT = 30 * 60
COMPRESS_TIMEOUT = 7 * 3600
WORKFLOW = "damla.yml"
QUALITIES = ("tasarruf", "dengeli", "yuksek")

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
state.setdefault("cookie_bad", False)
search = {"id": None, "status": "idle", "query": "", "results": [], "since": 0}
# Home / subscriptions are refreshed in the background so they open instantly.
FEED_EVERY = 2 * 3600   # about 60 KB per refresh
FEED_RETRY = 5 * 60
FEED_AHEAD = 80       # unseen videos kept ready below the scroll position
FEED_BATCH = 60
FEED_MAX = 1000
feeds = state.setdefault("feeds", {})
for _k in ("home", "subs"):
    feeds.setdefault(_k, {"status": "idle", "results": [], "updated": 0, "tried": 0})
    if feeds[_k]["status"] == "searching" and not feeds[_k].get("id"):
        feeds[_k]["status"] = "idle"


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


def dispatch(job, action, extra=None):
    req = {"url": job.get("url"), "action": action, "mode": job.get("mode"), "quality": job.get("quality")}
    req.update(extra or {})
    payload = crypt.seal_json(req, config["key"])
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


def clear_tags(*tags):
    """Remove every release with these tags (drafts can share a tag)."""
    _rel_cache["t"] = 0
    for t in tags:
        while True:
            rel = release(t)
            if not rel:
                break
            delete_release(rel)
            _rel_cache["list"] = [r for r in _rel_cache["list"] if r["id"] != rel["id"]]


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


def download(job, asset, final, count=True):
    """Resumable download of one asset; decrypts .enc into final path."""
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
                        if count:
                            state["stats"]["downloaded"] += len(chunk)
                            job["got"] = job.get("got", 0) + len(chunk)
                        have += len(chunk)
        except (urllib.error.URLError, OSError, TimeoutError):
            persist()
            time.sleep(5)  # connection dropped: resume from where it stopped
    if asset["name"].endswith(".enc"):
        crypt.unseal_file(part, final, config["key"])
        os.remove(part)
    else:
        os.replace(part, final)


def release_assets(rel):
    out, page = [], 1
    while True:
        batch = gh("GET", f"/repos/{config['repo']}/releases/{rel['id']}/assets?per_page=100&page={page}") or []
        out += batch
        if len(batch) < 100:
            return out
        page += 1


# ---------------- Job worker ----------------

def set_job(job, **kw):
    with lock:
        job.update(kw)
        job["updated"] = time.time()
    persist()


def finish(job, size):
    orig = (job.get("info") or {}).get("original_mb") or 0
    saved = max(int(orig * 1e6) - size, 0)
    with lock:
        state["stats"]["saved"] += saved
    set_job(job, status="ready", size=size, saved=saved)


def cookie_state(bad):
    with lock:
        state["cookie_bad"] = bad
    persist()


COOKIE_MSG = "YouTube çerezinin süresi dolmuş. Ayarlardan yeni çerez yükle."


def error_msg(info, default):
    if info.get("error") == "cookie":
        cookie_state(True)
        return COOKIE_MSG
    return default


def fail(job, msg):
    delete_release(release(f"w-{job['id']}"))
    set_job(job, status="error", error=msg)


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
            set_job(job, status="error", error=error_msg(info, "Bilgi alınamadı. Link hatalı ya da video gizli olabilir."))
        else:
            cookie_state(False)
            set_job(job, status="probed", info=info, title=info.get("title") or job["url"])
        return

    # compressing / streaming
    rel_c = release(f"c-{job['id']}")
    if rel_c:
        asset = next((a for a in rel_c["assets"] if a["name"].endswith(".enc")), None)
        if not asset:
            err = next((a for a in rel_c["assets"] if a["name"] == "error.json"), None)
            info = fetch_small(err) if err else {}
            delete_release(rel_c)
            return fail(job, error_msg(info if isinstance(info, dict) else {}, "Sıkıştırma başarısız oldu."))
        name = job["id"] + os.path.splitext(asset["name"][:-4])[1]  # audio mode: single file
        set_job(job, status="downloading", got=0, size=asset["size"])
        download(job, asset, os.path.join(MEDIA, name))
        delete_release(rel_c)
        set_job(job, file=name)
        return finish(job, asset["size"])

    rel_w = release(f"w-{job['id']}")
    if not rel_w:
        if age > COMPRESS_TIMEOUT:
            fail(job, "Sıkıştırma zaman aşımına uğradı.")
        return
    folder = os.path.join(MEDIA, job["id"])
    os.makedirs(folder, exist_ok=True)
    assets = {a["name"]: a for a in release_assets(rel_w) if a.get("state", "uploaded") == "uploaded"}
    if not job.get("manifest"):
        if "manifest.json.enc" not in assets or "audio.mp4.enc" not in assets:
            return
        man = fetch_small(assets["manifest.json.enc"])
        download(job, assets["audio.mp4.enc"], os.path.join(folder, "audio.mp4"))
        set_job(job, manifest=man, dir=job["id"], chunks=[])
    man = job["manifest"]
    # Download ready chunks in order; stop at first gap so playback stays continuous.
    for c in range(len(job["chunks"]), man["n"]):
        name = f"v{c:03d}.mp4"
        a = assets.get(name + ".enc")
        if not a:
            break
        download(job, a, os.path.join(folder, name))
        with lock:
            job["chunks"].append(c)
        set_job(job, status="streaming")
    if len(job["chunks"]) >= man["n"]:
        delete_release(rel_w)
        size = sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder))
        finish(job, size)


ACTIVE = ("probing", "compressing", "downloading", "streaming")


def collect(target):
    """Poll one search/feed request; fills target dict when the result arrives."""
    if target.get("status") != "searching":
        return
    rel = release(f"s-{target['id']}")
    if not rel:
        if time.time() - target["since"] > PROBE_TIMEOUT:
            target.update(status="error", error="Zaman aşımına uğradı.")
        return
    asset = rel["assets"][0] if rel["assets"] else None
    if not asset:
        return
    data = fetch_small(asset)
    delete_release(rel)
    with lock:
        state["stats"]["downloaded"] += asset["size"]
    if "error" in data:
        target.update(status="error", error=error_msg(data, "Getirilemedi."))
        return
    cookie_state(False)
    new = data.get("results", [])
    if target.get("append"):
        # Endless feed: keep what the user has, add only unseen videos at the end.
        have = {r["id"] for r in target["results"]}
        fresh = [r for r in new if r["id"] not in have]
        target["results"] = (target["results"] + fresh)[-FEED_MAX:]
        target.update(status="done", updated=time.time(), error=None, last_new=len(fresh))
    else:
        target.update(status="done", results=new, updated=time.time(), error=None, last_new=len(new),
                      gen=target.get("gen", 0) + 1, seen=0)


def start_feed(kind, append=False):
    f = feeds[kind]
    fid = secrets.token_hex(5)
    f.update(tried=time.time())
    append = append and bool(f["results"])
    dispatch({"id": fid}, "search", {"feed": kind, "count": FEED_BATCH if append else 40})
    f.update(id=fid, status="searching", since=time.time(), append=append)
    persist()


def feed_needs_more(f):
    """Keep enough unseen videos ahead of the user's scroll position."""
    ahead = len(f["results"]) - f.get("seen", 0)
    if ahead >= FEED_AHEAD:
        return False
    # If the last batch brought nothing new, YouTube has run dry for now: wait a bit.
    return f.get("last_new", 1) > 0 or time.time() - f.get("tried", 0) > FEED_RETRY


def handle_search():
    collect(search)
    for kind, f in feeds.items():
        collect(f)
        if f["status"] == "done":
            persist()
        now = time.time()
        if not config.get("token") or f["status"] == "searching" or state.get("cookie_bad"):
            continue
        if now - f.get("updated", 0) > FEED_EVERY and now - f.get("tried", 0) > FEED_RETRY:
            start_feed(kind, append=True)   # periodic: new videos join the end of the list
        elif f["status"] == "done" and f["results"] and feed_needs_more(f):
            start_feed(kind, append=True)


def worker():
    while True:
        try:
            handle_search()
        except Exception as e:
            search["last_error"] = str(e)
        with lock:
            jobs = [j for j in state["jobs"].values() if j["status"] in ACTIVE]
        for job in jobs:
            try:
                handle(job)
            except GitHubError as e:
                set_job(job, last_error=str(e))
            except Exception as e:  # keep worker alive
                set_job(job, last_error=f"{type(e).__name__}: {e}")
            else:
                if job.get("last_error"):
                    set_job(job, last_error=None)
        time.sleep(POLL_FAST if jobs or search["status"] == "searching" else POLL_SEC)


# ---------------- HTTP ----------------

YT = re.compile(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([\w-]{11})")


def public_state():
    with lock:
        return {
            "jobs": sorted(state["jobs"].values(), key=lambda j: -j["created"]),
            "stats": state["stats"],
            "configured": bool(config.get("token") and config.get("repo")),
            "repo": config.get("repo", ""),
            "cookie_bad": state.get("cookie_bad", False),
            "search": search,
            # Feed items are fetched separately (/api/feeditems) so this stays small.
            "feeds": {k: {x: v.get(x) for x in ("status", "updated", "error", "gen", "append")} | {"count": len(v["results"]), "gen": v.get("gen", 0)}
                      for k, v in feeds.items()},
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
        if path == "/api/feeditems":
            qs = parse_qs(urlparse(self.path).query)
            kind = (qs.get("kind") or [""])[0]
            start = int((qs.get("from") or ["0"])[0] or 0)
            f = feeds.get(kind)
            if not f:
                return self.send_json({"error": "Geçersiz."}, 404)
            return self.send_json({"gen": f.get("gen", 0), "from": start, "items": f["results"][start:start + 200]})
        if path.startswith("/media/"):
            parts = [p for p in unquote(path[7:]).split("/") if p]
            if 1 <= len(parts) <= 2 and all(re.fullmatch(r"[\w.-]+", p) and p not in (".", "..") for p in parts):
                return self.send_file(os.path.join(MEDIA, *parts))
            return self.send_error(404)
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
            if path == "/api/feed":  # manual refresh: brand new list
                kind = data.get("kind")
                if kind not in feeds:
                    return self.send_json({"error": "Geçersiz."}, 400)
                if feeds[kind]["status"] != "searching":
                    start_feed(kind)
                return self.send_json({"ok": True})
            if path == "/api/feedseen":
                kind = data.get("kind")
                if kind in feeds:
                    feeds[kind]["seen"] = max(feeds[kind].get("seen", 0), int(data.get("seen") or 0))
                return self.send_json({"ok": True})
            if path == "/api/search":
                q = (data.get("query") or "").strip()[:200]
                feed = data.get("feed") if data.get("feed") in ("home", "subs") else None
                if not q and not feed:
                    return self.send_json({"error": "Aranacak bir şey yaz."}, 400)
                sid = secrets.token_hex(5)
                dispatch({"id": sid}, "search", {"query": q, "feed": feed, "count": 24})
                search.update(id=sid, status="searching", query=q, feed=feed, results=[], since=time.time(), error=None)
                return self.send_json(search)
            if path == "/api/start":  # from a search result: skip the size check
                r = data.get("result") or {}
                vid = r.get("id") or ""
                if not re.fullmatch(r"[\w-]{11}", vid):
                    return self.send_json({"error": "Geçersiz video."}, 400)
                mode = "audio" if data.get("mode") == "audio" else "video"
                quality = data.get("quality") if data.get("quality") in QUALITIES else "dengeli"
                est = r.get("audio_mb") if mode == "audio" else (r.get("estimates") or {}).get(quality)
                info = {"title": r.get("title"), "channel": r.get("channel"), "duration": r.get("duration"),
                        "estimate_mb": est, "original_mb": 0,
                        "thumb": r.get("thumb") if str(r.get("thumb") or "").startswith("data:image/") else None}
                job = {"id": secrets.token_hex(5), "url": f"https://www.youtube.com/watch?v={vid}", "mode": mode,
                       "quality": quality, "status": "compressing", "title": r.get("title") or vid, "info": info, "created": time.time()}
                job["since"] = job["created"]
                dispatch(job, "compress")
                with lock:
                    state["jobs"][job["id"]] = job
                persist()
                return self.send_json(job)
            if path == "/api/cookies":
                text = (data.get("text") or "").replace("\r", "")
                if ".youtube.com" not in text or "\t" not in text:
                    return self.send_json({"error": "Bu bir YouTube çerez dosyası gibi görünmüyor (Netscape biçimi)."}, 400)
                r = subprocess.run(["gh", "secret", "set", "YT_COOKIES", "-R", config["repo"]],
                                   input=text, text=True, encoding="utf-8", capture_output=True, timeout=60)
                if r.returncode:
                    return self.send_json({"error": "Çerez GitHub'a yüklenemedi: " + (r.stderr or "")[:200]}, 502)
                cookie_state(False)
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
                if data.get("quality") in QUALITIES:
                    job["quality"] = data["quality"]
                info = job.get("info") or {}
                if job["mode"] == "video" and info.get("estimates"):
                    info["estimate_mb"] = info["estimates"].get(job.get("quality") or "dengeli")
                dispatch(job, "compress")
                set_job(job, status="compressing", since=time.time())
                return self.send_json(job)
            if path == "/api/delete":
                if job.get("file"):
                    try:
                        os.remove(os.path.join(MEDIA, job["file"]))
                    except OSError:
                        pass
                if job.get("dir"):
                    shutil.rmtree(os.path.join(MEDIA, job["dir"]), ignore_errors=True)
                with lock:
                    state["jobs"].pop(job["id"], None)
                persist()
                return self.send_json({"ok": True})
            if path == "/api/retry" and job["status"] == "error":
                clear_tags(f"p-{job['id']}", f"c-{job['id']}", f"w-{job['id']}")
                for k in ("manifest", "chunks", "dir", "got"):
                    job.pop(k, None)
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
                 ".svg": "image/svg+xml", ".json": "application/json"}.get(ext, "application/octet-stream")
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

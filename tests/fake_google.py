"""A small Google on this computer: sign-in, resumable uploads, subtitles, thumbnails. It can break in every way the real one can."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import fakes

SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
NAMES = ("google_accounts", "google_oauth", "youtube", "youtube_upload")


class Google:
    def __init__(self):
        self.videos, self.sessions, self.codes, self.keys, self.passes = {}, {}, {}, {"start-key"}, set()
        self.trouble: list[str] = []           # what the next pieces of a video run into
        self.refuse: dict[str, tuple] = {}     # videos | captions | thumbnails | channels | list -> (code, reason)
        self.scope, self.channel, self.lifetime, self.say_no = SCOPE, "River Stories", None, False
        self.channel_id = "UC123"
        self.captions, self.thumbnails, self.revoked, self.pieces, self.metas = {}, {}, [], [], []
        self.uploaded, self.rejected, self.looks = "processed", "", 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, code, body=b"", extra=(), kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                for k, v in (("Content-Type", kind), ("Content-Length", str(len(data))), *extra):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def no(self, code, reason, message="No."):
                self.send(code, {"error": {"code": code, "message": message, "errors": [{"reason": reason, "message": message}]}})

            def do_GET(self):
                self.work(b"")

            def do_POST(self):
                self.work(self.rfile.read(int(self.headers.get("Content-Length") or 0)))

            do_PUT = do_POST

            def work(self, body: bytes):
                u = urlparse(self.path)
                name, _, path = u.path.lstrip("/").partition("/")
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if name == "google_accounts":
                    assert q["code_challenge_method"] == "S256" and q["scope"] == SCOPE and q["redirect_uri"].startswith("http://127.0.0.1:") and len(q["state"]) > 30
                    if outer.say_no:
                        return self.send(302, extra=[("Location", f"{q['redirect_uri']}?{urlencode({'error': 'access_denied', 'state': q['state']})}")])
                    code = f"code-{len(outer.codes)}"
                    outer.codes[code] = (q["code_challenge"], q["redirect_uri"])
                    return self.send(302, extra=[("Location", f"{q['redirect_uri']}?{urlencode({'code': code, 'state': q['state'], 'scope': outer.scope})}")])
                if name == "google_oauth":
                    f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                    if path == "revoke":
                        outer.revoked.append(f["token"])
                        return self.send(200, {})
                    if f.get("client_secret") != fakes.GOOD["client_secret"]:
                        return self.send(401, {"error": "invalid_client"})
                    if f["grant_type"] == "refresh_token":
                        if f["refresh_token"] not in outer.keys:
                            return self.send(400, {"error": "invalid_grant"})
                        return self.send(200, {"access_token": outer.pass_(), "expires_in": 3599, "scope": SCOPE, "token_type": "Bearer"})
                    challenge, back = outer.codes.pop(f["code"], ("", ""))
                    if base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode() != challenge or f["redirect_uri"] != back:
                        return self.send(400, {"error": "invalid_grant"})
                    key = f"secret-refresh-key-{len(outer.keys)}"
                    outer.keys.add(key)
                    return self.send(200, {"access_token": outer.pass_(), "refresh_token": key, "expires_in": 3599, "scope": outer.scope, **({"refresh_token_expires_in": outer.lifetime} if outer.lifetime else {})})
                if self.headers.get("Authorization", "").removeprefix("Bearer ") not in outer.passes:
                    return self.no(401, "authError")
                if path == "piece":
                    return self.piece(q["id"], body)
                what = path.rsplit("/v3/", 1)[1]
                kind = "thumbnails" if what == "thumbnails/set" else "list" if what == "videos" and self.command == "GET" else what
                if kind in outer.refuse:
                    return self.no(*outer.refuse[kind])
                if what == "channels":
                    return self.send(200, {"items": [{"id": outer.channel_id, "snippet": {"title": outer.channel}}]} if outer.channel else {"pageInfo": {"totalResults": 0}})
                if what == "videos" and self.command == "POST":
                    meta = json.loads(body)
                    outer.metas.append(meta)
                    if "defaultLanguage" in meta["snippet"] and meta["snippet"]["defaultLanguage"] == "iu":
                        return self.no(400, "invalidLanguage")
                    assert q["uploadType"] == "resumable" and q["part"] == "snippet,status" and self.headers["X-Upload-Content-Type"] == "video/mp4"
                    sid = f"s{len(outer.sessions)}"
                    outer.sessions[sid] = {"meta": meta, "total": int(self.headers["X-Upload-Content-Length"]), "got": bytearray(), "video": None}
                    return self.send(200, extra=[("Location", f"{outer.url}/youtube_upload/piece?id={sid}")])
                if what == "videos" and self.command == "PUT":
                    d = json.loads(body)
                    outer.videos[d["id"]]["meta"]["status"] = d["status"]
                    return self.send(200, {"id": d["id"], "status": d["status"]})
                if what == "videos":
                    outer.looks += 1
                    v = outer.videos.get(q["id"])
                    return self.send(200, {"items": [{"id": q["id"], "status": {**v["meta"]["status"], "uploadStatus": outer.uploaded if outer.looks > 2 else "uploaded",
                                                                 **({"rejectionReason": outer.rejected} if outer.rejected and outer.looks > 2 else {})},
                                                      "processingDetails": {"processingStatus": "processing"}}] if v else []})
                if what == "captions":
                    line = re.search(r"boundary=(\S+)", self.headers["Content-Type"])[1].encode()
                    _, first, second, end = body.split(b"--" + line)
                    assert end == b"--\r\n"
                    meta, text = (json.loads(first.split(b"\r\n\r\n", 1)[1]), second.split(b"\r\n\r\n", 1)[1][:-2])
                    outer.captions[meta["snippet"]["videoId"]] = (meta["snippet"], text.decode())
                    return self.send(200, {"id": "c1"})
                if what == "thumbnails/set":
                    assert body[:2] == b"\xff\xd8" and self.headers["Content-Type"] == "image/jpeg"
                    outer.thumbnails[q["videoId"]] = body
                    return self.send(200, {})
                self.no(404, "notFound")

            def piece(self, sid: str, body: bytes):
                s = outer.sessions.get(sid)
                if not s:
                    return self.no(404, "notFound")
                span = self.headers["Content-Range"]
                trouble = outer.trouble.pop(0) if outer.trouble and body else ""
                outer.pieces.append((span, trouble))
                if trouble == "expire":
                    outer.sessions.pop(sid)
                    return self.no(404, "notFound")
                if trouble.isdigit():
                    return self.send(int(trouble), {"error": {"code": int(trouble)}})
                if trouble == "signed out":
                    outer.passes.clear()
                    return self.no(401, "authError")
                if trouble in ("quotaExceeded", "uploadLimitExceeded"):
                    return self.no(403, trouble)
                if body:
                    a, z, total = map(int, re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", span).groups())
                    assert a == len(s["got"]) and z - a + 1 == len(body) and total == s["total"], (span, len(s["got"]))
                    assert z + 1 == total or len(body) % (256 * 1024) == 0
                    if trouble != "drop before":
                        s["got"] += body[:256 * 1024] if trouble == "half" else body
                if len(s["got"]) == s["total"] and not s["video"]:
                    s["video"] = f"vid{len(outer.videos)}"
                    outer.videos[s["video"]] = {"meta": s["meta"], "file": bytes(s["got"])}
                if trouble == "drop and expire":
                    outer.sessions.pop(sid)
                if trouble.startswith("drop"):
                    self.close_connection = True
                    self.connection.close()
                    return None
                if s["video"]:
                    return self.send(201 if body else 200, {"id": s["video"], **s["meta"]})
                return self.send(308, extra=[("Range", f"bytes=0-{len(s['got']) - 1}")] if s["got"] else [])

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *a):  # a connection that was cut on purpose
                pass
        self.server = Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def pass_(self) -> str:
        self.passes.add(p := f"pass-for-an-hour-{len(self.passes)}-{len(self.keys)}")
        return p

    def install(self, base: dict) -> None:
        for k in NAMES:
            base[k] = f"{self.url}/{k}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

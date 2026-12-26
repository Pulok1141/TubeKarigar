"""A small Telegram on this computer. It is as strict as the real one about lengths, buttons and tags, and it can be driven like a phone."""
from __future__ import annotations

import json
import re
import threading
import time
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fakes

BOT = "tubekarigar_test_bot"
KNOWN = {"getMe", "getUpdates", "deleteWebhook", "setMyCommands", "sendMessage", "editMessageText", "editMessageReplyMarkup", "sendVideo", "sendPhoto", "answerCallbackQuery"}


def bare(text: str) -> str:
    """What is left after the tags. Fails where Telegram would say “can't parse entities”."""
    open_tags = []
    for slash, tag in re.findall(r"<(/?)(\w+)>", text):
        assert tag in ("b", "i", "code"), tag
        if slash:
            assert open_tags and open_tags.pop() == tag
        else:
            open_tags.append(tag)
    out = re.sub(r"</?\w+>", "", text)
    assert not open_tags and "<" not in out and not re.search(r"&(?!amp;|lt;|gt;|quot;)", out), text
    return out.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


class Telegram:
    def __init__(self, token: str = fakes.GOOD["telegram"]):
        self.token, self.updates, self.confirmed, self.number = token, [], 0, 100
        self.chats: dict[int, dict[int, dict]] = {}     # chat -> message number -> what the person sees
        self.answers: list[dict] = []                   # what flashes up after a button
        self.commands, self.asked, self.wrong = [], [], []
        self.trouble: dict[str, list] = {}              # method -> answers to give first: a code, or “cut”
        self.new = threading.Condition()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:  # the asker has gone
                    self.close_connection = True

            def do_GET(self):
                self.do_POST()

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                m = re.fullmatch(r"/telegram/bot([^/]+)/(\w+)", self.path)
                if not m or m[1] != outer.token:
                    return self.send(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
                method, kind = m[2], self.headers.get("Content-Type", "")
                outer.asked.append(method)
                if outer.trouble.get(method):
                    t = outer.trouble[method].pop(0)
                    if t == "cut":
                        self.close_connection = True
                        return self.connection.close()
                    return self.send(t, {"ok": False, "error_code": t, "description": "Forced", **({"parameters": {"retry_after": 1}} if t == 429 else {})})
                files = {}
                if kind.startswith("multipart/"):
                    d = {}
                    for part in BytesParser().parsebytes(f"Content-Type: {kind}\r\n\r\n".encode() + raw).get_payload():
                        name, body = part.get_param("name", header="content-disposition"), part.get_payload(decode=True)
                        if part.get_filename():
                            files[name] = body
                        else:
                            text = body.decode()
                            try:
                                d[name] = json.loads(text)
                            except ValueError:
                                d[name] = text
                else:
                    d = json.loads(raw) if raw else {}
                try:
                    code, result = outer.work(method, d, files)
                except AssertionError as x:  # the app broke a rule: the test sees it at the end
                    outer.wrong.append(f"{method}: {x!r} {d}")
                    code, result = 400, "Bad Request: a rule was broken"
                self.send(code, {"ok": True, "result": result} if code == 200 else {"ok": False, "error_code": code, "description": result})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def buttons(markup) -> list[dict]:
        rows = (markup or {}).get("inline_keyboard") or []
        assert all(row and len(row) <= 8 for row in rows) and sum(map(len, rows)) <= 100
        out = [k for row in rows for k in row]
        for k in out:
            assert 1 <= len(k["text"]) <= 64 and ("url" in k) != ("callback_data" in k), k
            assert "url" in k or 1 <= len(k["callback_data"].encode()) <= 64, k
        return out

    def work(self, method: str, d: dict, files: dict):
        assert method in KNOWN, method
        if method == "getMe":
            return 200, {"id": 1, "is_bot": True, "first_name": "TubeKarigar", "username": BOT}
        if method == "deleteWebhook":
            if d.get("drop_pending_updates"):
                self.updates.clear()
            return 200, True
        if method == "setMyCommands":
            assert all(re.fullmatch(r"[a-z0-9_]{1,32}", c["command"]) and 1 <= len(c["description"]) <= 256 for c in d["commands"])
            self.commands = d["commands"]
            return 200, True
        if method == "getUpdates":
            assert 1 <= d["limit"] <= 100 and set(d["allowed_updates"]) == {"message", "callback_query"}
            with self.new:
                self.updates = [u for u in self.updates if u["update_id"] >= d["offset"]]
                if not self.updates:
                    self.new.wait(min(d["timeout"], 1))  # the real one keeps the line open for longer
                return 200, self.updates[:d["limit"]]
        if method == "answerCallbackQuery":
            assert len(d.get("text") or "") <= 200
            self.answers.append(d)
            return 200, True
        chat = self.chats.setdefault(d["chat_id"], {})
        keys = self.buttons(d.get("reply_markup"))
        if method in ("sendMessage", "editMessageText"):
            assert d["parse_mode"] == "HTML" and 1 <= len(bare(d["text"])) <= 4096
        if method.startswith("edit"):
            m = chat.get(d["message_id"])
            if not m:
                return 400, "Bad Request: message to edit not found"
            if method == "editMessageText" and "film" in m:
                return 400, "Bad Request: there is no text in the message to edit"
            new = {**m, "keys": keys, **({"text": bare(d["text"])} if "text" in d else {})}
            if new == m:
                return 400, "Bad Request: message is not modified"
            chat[d["message_id"]] = new
            return 200, {"message_id": d["message_id"]}
        self.number += 1
        if method == "sendMessage":
            chat[self.number] = {"text": bare(d["text"]), "keys": keys}
        else:
            assert len(bare(d["caption"])) <= 1024 and d["parse_mode"] == "HTML"
            what = files["video" if method == "sendVideo" else "photo"]
            assert 1000 < len(what) <= 50_000_000
            if method == "sendVideo":
                assert len(files["thumbnail"]) < 200_000 and files["thumbnail"][:2] == b"\xff\xd8" and d["duration"] > 0 and d["width"] > 0 and d["supports_streaming"] is True
            chat[self.number] = {"text": bare(d["caption"]), "keys": keys, "film" if method == "sendVideo" else "photo": what}
        return 200, {"message_id": self.number}

    # ------------------------------------------------------------ being the person with the phone

    def _arrives(self, u: dict) -> None:
        with self.new:
            self.confirmed += 1
            self.updates.append({"update_id": self.confirmed, **u})
            self.new.notify_all()

    def write(self, text: str, who: int = 7, name: str = "Mahmudul", chat: int | None = None, kind: str = "private") -> None:
        self._arrives({"message": {"message_id": 0, "from": {"id": who, "is_bot": False, "first_name": name}, "chat": {"id": chat or who, "type": kind}, "date": int(time.time()), "text": text}})

    def last(self, who: int = 7) -> tuple[int, dict]:
        chat = self.chats.get(who) or {0: {"text": "", "keys": []}}
        return max(chat.items())

    def tap(self, label: str, who: int = 7, message: int | None = None, data: str = "", chat: int | None = None) -> None:
        """Press the newest button with these words."""
        mine = self.chats.get(chat or who) or {}
        if not data:
            message = message or max(n for n, m in mine.items() if any(k["text"].removeprefix("● ") == label for k in m["keys"]))
            data = next(k for k in mine[message]["keys"] if k["text"].removeprefix("● ") == label)["callback_data"]
        self._arrives({"callback_query": {"id": str(self.confirmed), "from": {"id": who, "is_bot": False, "first_name": "x"}, "message": {"message_id": message, "chat": {"id": chat or who, "type": "private"}}, "data": data}})

    def install(self, base: dict) -> None:
        base["telegram"] = f"{self.url}/telegram"

    def close(self) -> None:
        self.server.shutdown()

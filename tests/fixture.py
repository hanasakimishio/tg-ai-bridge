"""The local cross-language test drives this child process over stdio."""

import importlib.util
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from bridge.frontend import Frontend
from bridge.relay import Relay
from bridge.store import Config, Mailbox, Mailboxes, server
from tests.fakes import BIND, CHAT, FRONTEND, GROUP, OFF, OWNER, FakeTelegram, message


class FakeFrontend(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.path == "/reply"
        assert self.headers["Authorization"] == "Bearer " + os.environ["FRONTEND_TOKEN"]
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        history = json.loads(body["message"].split("\n")[-1])
        if "attachments" in body:
            assert [m["attachment"] for m in history[-2:]] == [
                att["name"] for att in body["attachments"]
            ]
            assert [a["media_type"] for a in body["attachments"]] == [
                "image/jpeg",
                "image/png",
            ]
            assert all(a["data"] not in body["message"] for a in body["attachments"])
        else:
            assert set(body) == {"message"}
            assert all(set(item) == {"speaker", "body"} for item in history)
        self.send_response(200)
        if history[-1]["speaker"] == "owner":
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b'event: thinking\ndata: {"text":"ignored"}\n\n'
                b'event: text\ndata: {"text":"hello owner"}\n\n'
                b"event: done\ndata: {}\n\n"
            )
        elif history[-1]["speaker"].startswith("human-"):
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"text":"hello guest"}')
        else:
            assert history[-1]["speaker"] == "chat"
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"text":"hello chat"}')


def listen(stack, service):
    stack.enter_context(service)
    threading.Thread(target=service.serve_forever, args=(0.05,), daemon=True).start()
    stack.callback(service.shutdown)


def emit(value):
    print(json.dumps(value), flush=True)


def send_raw(path, body):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        sock.connect(str(path))
        sock.sendall(json.dumps(body).encode())
        sock.shutdown(socket.SHUT_WR)
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline())


def run():
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        web, peer = tmp / "w.sock", tmp / "p.sock"
        if "direct" in sys.argv:
            tg = FakeTelegram((OWNER, GROUP))
            bot = tg.bot(CHAT)
            both = {
                s: Mailbox(Config(tmp, OWNER, CHAT, mode="chat", scope=s), bot)
                for s in ("group", "dm")
            }
            for scope, mailbox in both.items():
                relay = Relay(OWNER, bot, None, local=mailbox.peer, scope=scope)
                dst = (
                    {"type": "private", "id": OWNER}
                    if scope == "dm"
                    else {"type": "group", "id": GROUP}
                )
                relay.input(message("/bind@" + bot.username, chat=dst))
                relay.input(message(scope + " example", mid=2, chat=dst))
                relay.call(op="pull")
            uid = os.getuid()
            stack.enter_context(patch("bridge.store.peer_uid", return_value=uid + 1))
            listen(stack, server(Mailboxes(both), web, uid + 1))
            emit({"socket": str(web)})
            for line in sys.stdin:
                if line.strip() == "end":
                    return
                emit([("dm" if m.chat_id == OWNER else "group") for m in tg.sent[2:]])
            return
        tg = FakeTelegram()
        store = Mailbox(Config(tmp, OWNER, FRONTEND), tg.bot(CHAT))
        # Only kernel credentials are substituted. Both sockets and RPC handlers are real.
        uid = os.getuid()
        identities = {str(web): uid + 1, str(peer): uid + 2}
        stack.enter_context(
            patch("bridge.store.peer_uid", lambda s: identities[s.getsockname()])
        )
        for path in (web, peer):
            listen(stack, server(store, path, uid + 1, uid + 2))
        assert send_raw(web, {"op": "pull", "peer": FRONTEND, "uid": uid + 2}).get(
            "error"
        )
        bad = send_raw(peer, {"op": "group", "action": "tg_status", "uid": uid + 1})
        assert bad == {"status": "denied"}
        frontend = ThreadingHTTPServer(("127.0.0.1", 0), FakeFrontend)
        listen(stack, frontend)
        os.environ.update(
            BRIDGE_SOCKET=str(peer),
            FRONTEND_TOKEN=secrets.token_hex(16),
            FRONTEND_URL=f"http://127.0.0.1:{frontend.server_port}/reply",
            FRONTEND_FIELDS_JSON="",
            FRONTEND_PARAGRAPH_MARKER="",
        )
        relay = Relay(OWNER, tg.bot(FRONTEND), Frontend(), policy="conversation")
        relay.input(message(BIND))
        assert not relay.call(op="pull")
        emit({"socket": str(web)})
        for line in sys.stdin:
            action = line.strip()
            if action == "owner":
                relay.input(message("hello", mid=2))
            if action == "mixed":
                relay.input(message("other AI", mid=3, who=89, bot=True))
                relay.input(message("@demo_front_bot hello", mid=4, who=90))
                relay.input(message("@demo_chat_bot hello", mid=5, who=91))
            if action == "media":
                relay.input(
                    message(
                        "",
                        mid=6,
                        caption="view",
                        photo=[dict(width=1280, height=960, file_id="sample-photo")],
                    )
                )
                relay.input(message("", mid=7, sticker={"file_id": "sample-sticker"}))
            if action in ("owner", "reply", "mixed", "media"):
                relay.respond(relay.call(op="pull"))
            elif action == "off":
                relay.input(message(OFF))
            elif action == "end":
                return
            else:
                raise AssertionError("Unknown command")
            emit(
                {
                    "sent": [m.text for m in tg.sent],
                    "images": bool(importlib.util.find_spec("PIL")),
                }
            )


if __name__ == "__main__":
    run()

"""One update consumer per listening token, independent of group size."""

import contextlib
import json
import os
import socket
import threading
import time

from .common import Bot, mentions, owner_and_exclusion, required, socket_path
from .frontend import Frontend, clean


def rpc(**args):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(35)
        sock.connect(str(socket_path()))
        sock.sendall(json.dumps(args, ensure_ascii=False).encode())
        sock.shutdown(socket.SHUT_WR)
        with sock.makefile("rb") as stream:
            data = json.loads(stream.readline(1024 * 1024))
        if "error" in data or data.get("status") == "denied":
            raise RuntimeError("Mailbox unavailable")
        return data


@contextlib.contextmanager
def typing(bot, chat):
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            with contextlib.suppress(Exception):
                bot("sendChatAction", {"chat_id": chat, "action": "typing"}, timeout=4)
            stop.wait(4)

    threading.Thread(target=loop, daemon=True).start()
    try:
        yield
    finally:
        stop.set()


class Relay:
    def __init__(self, owner, bot, turn, excluded=0, *, local=None, policy="mention"):
        if policy not in ("mention", "conversation"):
            raise ValueError("Unknown REPLY_MODE")
        self.owner, self.bot, self.turn, self.excluded = owner, bot, turn, excluded
        self.local, self.policy = local, policy
        self.last_poll = 0

    def call(self, **args):
        args.update(peer=self.bot.id, listener=self.bot.username)
        return self.local(args) if self.local else rpc(**args)

    def input(self, msg):
        group = msg.get("chat") or {}
        chat = group.get("id")
        if (
            group.get("type") not in ("group", "supergroup")
            or not chat
            or chat >= 0
            or chat == self.excluded
        ):
            return
        sender = msg.get("from") or {}
        uid = sender.get("id")
        if (
            not uid
            or uid == self.bot.id
            or msg.get("sender_chat")
            or type(sender.get("is_bot")) is not bool
        ):
            return
        text = (msg.get("text") or msg.get("caption") or "").strip()
        if not text:
            return
        command = text.casefold()
        suffix = "@" + self.bot.username.casefold()
        if command in ("/bind" + suffix, "/unbind" + suffix):
            if (
                uid != self.owner
                or sender["is_bot"]
                or msg.get("forward_origin")
                or msg.get("via_bot")
                or not msg.get("text")
            ):
                return
            bind = command.startswith("/bind@")
            if bind and (group.get("is_forum") or msg.get("is_topic_message")):
                return
            result = self.call(op="bind" if bind else "unbind", owner=uid, chat=chat)
            line = {
                "bound": "群聊已连接。本 Bot 可见的群消息会存入本地信箱，并可能交给 AI 处理。",
                "closed": "此连接已断开。",
                "occupied": "请先在原群解除绑定。",
                "unbound": "此连接没有绑定这个群。",
            }.get(result.get("status"))
            if line:
                self.bot("sendMessage", {"chat_id": chat, "text": line})
            return
        if text.startswith("/") or msg.get("is_topic_message") or group.get("is_forum"):
            return
        scope = self.call(op="scope", chat=chat)
        if not scope.get("room"):
            return
        names = mentions(text)
        reply = msg.get("reply_to_message") or {}
        addressed = (
            self.bot.username.casefold() in names
            if names
            else ((reply.get("from") or {}).get("id") == self.bot.id)
        )
        ambient = (
            self.policy == "conversation"
            and not sender["is_bot"]
            and not names
            and not reply
        )
        self.call(
            op="input",
            chat=chat,
            room=scope["room"],
            sender=uid,
            bot=sender["is_bot"],
            mid=msg["message_id"],
            text=text,
            direct=addressed,
            ask=self.turn is not None and (addressed or ambient),
        )

    def respond(self, job):
        chat, room = job["chat"], job["room"]
        if self.turn is None or not self.call(op="confirm", chat=chat, room=room).get(
            "current"
        ):
            return
        with typing(self.bot, chat):
            text = clean(self.turn(job["history"]))
        if not text or not self.call(op="confirm", chat=chat, room=room).get("current"):
            return
        saved = self.bot(
            "sendMessage",
            {
                "chat_id": chat,
                "text": text,
                "reply_parameters": {"message_id": job["reply_to"]},
                "link_preview_options": {"is_disabled": True},
            },
        )
        # Mirror our own successful send; never depend on bot-to-bot updates.
        self.call(
            op="frontend",
            chat=chat,
            room=room,
            mid=saved["message_id"],
            text=saved.get("text") or text,
        )

    def watch(self):
        while True:
            try:
                if self.connected():
                    job = self.call(op="pull")
                    if "history" in job:
                        self.respond(job)
            except Exception as exc:  # noqa: BLE001 - report the type only, never the URL
                print("Frontend turn skipped:", type(exc).__name__, flush=True)
                time.sleep(5)
            time.sleep(3)

    def connected(self):
        return 0 < self.last_poll and time.monotonic() - self.last_poll < 50

    def mark_poll(self):
        """Report a successful poll, including an empty one, from the listener."""
        self.last_poll = time.monotonic()

    def update(self, update):
        # Existing pollers can forward each update here instead of starting another poller.
        if "message" in update:
            self.input(update["message"])

    def poll(self):
        if self.bot("getWebhookInfo", {}).get("url"):
            raise RuntimeError("An existing webhook must be handled separately")
        offset = 0
        threading.Thread(target=self.watch, name="group-turns", daemon=True).start()
        while True:
            try:
                updates = self.bot(
                    "getUpdates",
                    {
                        "timeout": 25,
                        "offset": offset,
                        "allowed_updates": ["message"],
                    },
                    timeout=40,
                )
                self.mark_poll()
                for update in updates:
                    self.update(update)
                    offset = update["update_id"] + 1
            except Exception as exc:  # noqa: BLE001 - avoid logging URLs or request data
                # No credentials, request URL, group details or message bodies in logs.
                print("Polling interrupted:", type(exc).__name__, flush=True)
                time.sleep(5)


def main():
    os.umask(0o077)
    owner, excluded = owner_and_exclusion()
    bot = Bot(required("FRONTEND_BOT_TOKEN"))
    Relay(
        owner, bot, Frontend(), excluded, policy=os.getenv("REPLY_MODE", "mention")
    ).poll()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - keep bot credentials out of diagnostics
        raise SystemExit("Relay stopped: " + type(exc).__name__) from None

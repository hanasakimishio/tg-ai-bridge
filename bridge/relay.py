"""One update consumer per listening token, independent of group size."""

import contextlib
import json
import os
import socket
import threading
import time

from .common import Bot, mentions, owner_and_exclusion, required, socket_path
from .frontend import Frontend, clean
from .media import incoming


def rpc(**args):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(35)
        sock.connect(str(socket_path()))
        sock.sendall(json.dumps(args, ensure_ascii=False).encode())
        sock.shutdown(socket.SHUT_WR)
        with sock.makefile("rb") as stream:
            # Up to 18 recent messages with bounded previews.
            data = json.loads(stream.readline(4 * 1024 * 1024))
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
    def __init__(
        self,
        owner,
        bot,
        turn,
        excluded=0,
        *,
        local=None,
        policy="conversation",
        scope="group",
        control=None,
        membership=None,
    ):
        if policy not in ("mention", "conversation"):
            raise ValueError("Unknown REPLY_MODE")
        self.owner, self.bot, self.turn, self.excluded = owner, bot, turn, excluded
        self.local, self.policy = local, policy
        if scope not in ("group", "dm") or (scope == "dm" and local is None):
            raise ValueError("DMs require a standalone mailbox")
        self.scope = scope
        self.control = control
        self.membership = membership
        self.last_poll = 0

    def call(self, **args):
        args.update(peer=self.bot.id, listener=self.bot.username)
        if args["op"] in ("bind", "pull"):
            args["policy"] = self.policy
        return self.local(args) if self.local else rpc(**args)

    def direct(self, msg):
        # Only a native private message from the configured account to this bot.
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        if (
            chat.get("type") != "private"
            or type(chat.get("id")) is not int
            or type(sender.get("id")) is not int
            or chat["id"] != self.owner
            or sender["id"] != self.owner
            or sender.get("is_bot") is not False
            or any(k.startswith("forward_") for k in msg)
            or any(
                k in msg
                for k in (
                    "sender_chat",
                    "via_bot",
                    "business_connection_id",
                    "is_automatic_forward",
                )
            )
        ):
            return
        text = (msg.get("text") or msg.get("caption") or "").strip()
        if text.startswith("/"):
            if not msg.get("text"):
                return
            if self.control:
                note = self.control(text)
                if note:
                    self.bot(
                        "sendMessage",
                        {"chat_id": self.owner, "text": note, "protect_content": True},
                    )
                return
            command = text.casefold().removesuffix("@" + self.bot.username.casefold())
            if command == "/start":
                note = "私信默认未连接。发送 /bind 后，私信会存入独立信箱，供对应 AI 处理。用 /unbind 解绑并清空。"
            elif command in ("/bind", "/unbind"):
                status = self.call(op=command[1:], owner=self.owner, chat=self.owner)
                note = {
                    "bound": "私信已连接。用 /unbind 解绑并清空本地私信记录。",
                    "closed": "私信已断开，本地私信记录已清空。",
                    "unbound": "私信尚未连接。发送 /bind 开始。",
                }.get(status.get("status"))
            else:
                return
            if note:
                self.bot("sendMessage", {"chat_id": self.owner, "text": note})
            return
        scope = self.call(op="scope", chat=self.owner)
        if room := scope.get("room"):
            text, image = incoming(
                self.bot, msg, text, on_demand=scope.get("mode") == "muse"
            )
            if not text:
                return
            self.call(
                op="input",
                chat=self.owner,
                room=room,
                sender=self.owner,
                bot=False,
                mid=msg["message_id"],
                text=text,
                image=image,
                direct=True,
                ask=self.turn is not None,
            )

    def input(self, msg):
        if self.scope == "dm":
            return self.direct(msg)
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
        command = text.casefold()
        suffix = "@" + self.bot.username.casefold()
        if command in ("/bind" + suffix, "/unbind" + suffix):
            if (
                uid != self.owner
                or sender["is_bot"]
                or any(k.startswith("forward_") for k in msg)
                or any(
                    k in msg
                    for k in (
                        "via_bot",
                        "is_automatic_forward",
                        "business_connection_id",
                    )
                )
                or not msg.get("text")
            ):
                return
            bind = command.startswith("/bind@")
            if bind and (group.get("is_forum") or msg.get("is_topic_message")):
                return
            result = self.call(op="bind" if bind else "unbind", owner=uid, chat=chat)
            line = {
                "bound": "群聊已连接。本 Bot 可见的群消息会存入本地信箱，并可能交给 AI 处理。",
                "awaiting_approval": "群聊已绑定。配置者在私聊批准后，本 Bot 可见的群消息会存入本地信箱，并可能交给 Muse 处理。",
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
        text, image = incoming(
            self.bot, msg, text, on_demand=scope.get("mode") == "muse"
        )
        if not text:
            return
        names = mentions(text)
        reply = msg.get("reply_to_message") or {}
        addressed = (
            self.bot.username.casefold() in names
            if names
            else ((reply.get("from") or {}).get("id") == self.bot.id)
        )
        # In conversation mode, a mention leaves others free to join or pass.
        invite = self.policy == "conversation" or addressed
        self.call(
            op="input",
            chat=chat,
            room=scope["room"],
            sender=uid,
            bot=sender["is_bot"],
            mid=msg["message_id"],
            text=text,
            image=image,
            direct=addressed,  # Kept for older paired stores during an upgrade.
            ask=self.turn is not None and invite,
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
        data = {
            "chat_id": chat,
            "text": text,
            "link_preview_options": {"is_disabled": True},
        }
        if job["reply_to"] is not None and (
            self.scope == "dm" or self.policy == "mention"
        ):
            data["reply_parameters"] = {"message_id": job["reply_to"]}
        saved = self.bot("sendMessage", data)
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
        if self.membership and "my_chat_member" in update:
            self.membership(update["my_chat_member"])
        if "message" in update:
            self.input(update["message"])

    def poll(self, *others):
        listeners = (self, *others)
        if len({r.scope for r in listeners}) != len(listeners) or any(
            r.bot is not self.bot or r.owner != self.owner for r in others
        ):
            raise ValueError("One poller per bot")
        if self.bot("getWebhookInfo", {}).get("url"):
            raise RuntimeError("An existing webhook must be handled separately")
        offset = 0
        allowed = ["message"]
        if any(r.membership for r in listeners):
            allowed.append("my_chat_member")
        for relay in listeners:
            threading.Thread(
                target=relay.watch, name=relay.scope + "-turns", daemon=True
            ).start()
        while True:
            try:
                updates = self.bot(
                    "getUpdates",
                    {
                        "timeout": 25,
                        "offset": offset,
                        "allowed_updates": allowed,
                    },
                    timeout=40,
                )
                for relay in listeners:
                    relay.mark_poll()
                for update in updates:
                    for relay in listeners:
                        relay.update(update)
                    offset = update["update_id"] + 1
            except Exception as exc:  # noqa: BLE001 - avoid logging URLs or request data
                # No credentials, request URL, group details or message bodies in logs.
                print("Polling interrupted:", type(exc).__name__, flush=True)
                time.sleep(5)


def main():
    os.umask(0o077)
    owner, excluded = owner_and_exclusion()
    if os.getenv("BRIDGE_SCOPE", "group") != "group":
        raise ValueError("Paired mode only listens to groups")
    bot = Bot(required("FRONTEND_BOT_TOKEN"))
    Relay(
        owner, bot, Frontend(), excluded, policy=os.getenv("REPLY_MODE", "conversation")
    ).poll()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - keep bot credentials out of diagnostics
        raise SystemExit("Relay stopped: " + type(exc).__name__) from None

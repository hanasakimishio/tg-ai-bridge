"""Owner-approved HTTPS connector. One consumer, one or two scoped mailboxes."""

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import uuid
from functools import partial

from .media import preview
from .relay import Relay

INVALID = {"error": "invalid_arguments"}
DENIED = {"error": "unauthorized"}
TTL = 600


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


class Muse:
    def __init__(self, stores):
        self.stores = stores
        first = next(iter(stores.values()))
        self.cfg, self.bot = first.cfg, first.tg
        self.lock = threading.RLock()
        self.pending = {}
        for scope, box in stores.items():
            if (
                scope != box.cfg.scope
                or box.cfg.mode != "muse"
                or box.tg is not self.bot
                or box.cfg.owner != self.cfg.owner
                or box.cfg.state != self.cfg.state
            ):
                raise ValueError("Use one bot and a separate state directory for Muse")
            with box.db() as db:
                db.executescript("""
                  CREATE TABLE IF NOT EXISTS muse_grant(
                    slot INTEGER PRIMARY KEY CHECK(slot=1), room TEXT NOT NULL, digest TEXT NOT NULL);
                  CREATE TRIGGER IF NOT EXISTS forget_muse AFTER DELETE ON binding
                    BEGIN DELETE FROM muse_grant; END;
                """)
        # Even a group-only bot needs an owner-only path for private approval.
        self.listeners = [
            Relay(
                self.cfg.owner,
                self.bot,
                None,
                self.cfg.excluded,
                scope=scope,
                local=partial(self.peer, scope),
                control=self.control if scope == "dm" else None,
                membership=self.membership if scope == "group" else None,
            )
            for scope in ("dm", "group")
            if scope == "dm" or scope in stores
        ]

    def state(self, scope):
        with self.stores[scope].db() as db:
            row = db.execute(
                "SELECT b.room, g.digest FROM binding b LEFT JOIN muse_grant g ON b.room=g.room"
            ).fetchone()
            return tuple(row) if row else (None, None)

    def peer(self, scope, body):
        with self.lock:
            if scope not in self.stores:
                return {}
            if body["op"] in ("scope", "input") and not self.state(scope)[1]:
                return {}
            result = self.stores[scope].peer(body)
            if result.get("status") == "closed":
                self.pending.clear()
            if result.get("status") == "bound" and not self.state(scope)[1]:
                return {"status": "awaiting_approval"}
            return result

    def membership(self, event):
        # Only this bot's own status update. Never query the member list.
        role = event.get("new_chat_member") or {}
        if (role.get("user") or {}).get("id") != self.bot.id:
            return
        if role.get("status") in ("left", "kicked") or (
            role.get("status") == "restricted" and not role.get("is_member")
        ):
            self.peer(
                "group",
                dict(
                    op="unbind",
                    peer=self.bot.id,
                    owner=self.cfg.owner,
                    chat=(event.get("chat") or {}).get("id"),
                ),
            )

    def matches(self, scope, digest):
        if scope not in self.stores or not fingerprint(digest):
            return False
        stored = self.state(scope)[1]
        return bool(stored and hmac.compare_digest(stored, digest))

    def setup(self, req):
        action = req.get("action")
        if action == "info":
            return {"bot": self.bot.username, "scopes": sorted(self.stores)}
        hashes = req.get("hashes")
        if (
            action not in ("pair", "check")
            or set(req) != {"op", "action", "hashes", "bot"}
            or req["bot"] != self.bot.username
            or not isinstance(hashes, dict)
            or hashes.keys() != self.stores.keys()
            or not all(map(fingerprint, hashes.values()))
            or len(set(hashes.values())) != len(hashes)
        ):
            return INVALID
        if action == "check":
            return {s: self.matches(s, v) for s, v in hashes.items()}
        if any(not box.online() for box in self.stores.values()):
            return {"error": "listener_offline"}
        group = self.state("group")[0] if "group" in self.stores else None
        if "group" in self.stores and not group:
            return {"error": "bind_group_first"}
        now = time.monotonic()
        self.pending = {k: item for k, item in self.pending.items() if item[0] > now}
        if len(self.pending) >= 16:
            return {"error": "busy"}
        # Only the logged-in browser gets the disposable confirmation command.
        # Do not rely on Telegram preserving a deep-link parameter on app switch.
        code = secrets.token_urlsafe(24)
        digest = hashlib.sha256(code.encode()).digest()
        self.pending[digest] = (now + TTL, group, hashes.copy())
        return {"command": "/allow " + code, "expires_in_seconds": TTL}

    def change(self, scopes, hashes=None):
        # Use one SQLite transaction across both files, even on re-pairing.
        # A new room invalidates outstanding sends and waiting readers.
        first, *rest = scopes
        with self.stores[first].db() as db:
            if rest:
                db.execute(
                    "ATTACH DATABASE ? AS other", (str(self.stores[rest[0]].path),)
                )
            db.execute("BEGIN IMMEDIATE")
            for scope, alias in zip(scopes, ("main", "other"), strict=False):
                for table in ("events", "receipts", "muse_grant"):
                    db.execute(f"DELETE FROM {alias}.{table}")
                if hashes is None:
                    db.execute(f"DELETE FROM {alias}.binding")
                    continue
                room = str(uuid.uuid4())
                if scope == "dm":
                    db.execute("DELETE FROM " + alias + ".binding")
                    db.execute(
                        f"INSERT INTO {alias}.binding(slot,chat,room,peer,owner,bot,mode,salt) "
                        "VALUES(1,?,?,?,?,?,?,?)",
                        (
                            self.cfg.owner,
                            room,
                            self.bot.id,
                            self.cfg.owner,
                            self.bot.id,
                            "muse",
                            secrets.token_bytes(32),
                        ),
                    )
                else:
                    if (
                        db.execute(
                            f"UPDATE {alias}.binding SET room=?, salt=?",
                            (room, secrets.token_bytes(32)),
                        ).rowcount
                        != 1
                    ):
                        raise RuntimeError("Missing group")
                db.execute(
                    f"INSERT INTO {alias}.muse_grant VALUES(1,?,?)",
                    (room, hashes[scope]),
                )
        self.pending.clear()

    def control(self, text):
        # Relay calls this only for an original text in the owner's private chat.
        command, _, arg = text.strip().partition(" ")
        command = command.casefold().removesuffix("@" + self.bot.username.casefold())
        arg = arg.strip()
        with self.lock:
            if command == "/allow":
                if not re.fullmatch(r"[A-Za-z0-9_-]{32}", arg):
                    return "请从配对页复制完整确认指令，长按输入框粘贴。不要发送密钥。"
                item = self.pending.pop(hashlib.sha256(arg.encode()).digest(), None)
                if (
                    not item
                    or time.monotonic() >= item[0]
                    or (item[1] and item[1] != self.state("group")[0])
                ):
                    return "确认指令无效或已过期。请回原页面检查授权，再重新生成指令。"
                self.change(list(self.stores), item[2])
                return "已批准。请让 Muse 先检查各信箱的状态。"
            if command == "/cancel" and not arg:
                self.pending.clear()
                return "已取消待确认的申请，现有授权不变。"
            if command == "/revoke" and arg in self.stores:
                self.change([arg])
                return "已撤销该信箱授权，解除绑定并清空本地记录。"
            if command == "/stop" and not arg:
                self.change(list(self.stores))
                return "已撤销全部授权，解除绑定并清空本地信箱。"
            if command in ("/start", "/help", "/status"):
                return (
                    " · ".join(
                        s + (" 已授权" if self.state(s)[1] else " 待授权")
                        for s in sorted(self.stores)
                    )
                    + "。配对请粘贴本人从配对页复制的整条指令。请勿发送密钥。"
                )
            return None

    def image(self, scope, digest, body):
        with self.lock:
            if not self.matches(scope, digest):
                return DENIED
            if self.state(scope)[0] != body["room"]:
                return {"error": "stale_room"}
            with self.stores[scope].db() as db:
                row = db.execute(
                    "SELECT image FROM events WHERE mid=?", (body["message_id"],)
                ).fetchone()
            if not row or not row["image"]:
                return {"error": "image_not_found"}
            ref = json.loads(row["image"])
        # Keep /revoke responsive even while Telegram is serving a large file.
        try:
            image = preview(self.bot.download(ref["file_id"]), ref["kind"])
        except Exception:
            return {"error": "unavailable"}
        with self.lock:
            if not self.matches(scope, digest) or self.state(scope)[0] != body["room"]:
                return DENIED
        return {"image": image}

    def web(self, body):
        if body.get("op") == "muse_setup":
            with self.lock:
                return self.setup(body)
        if body.get("op") != "muse":
            return DENIED
        scope, digest, action = (
            body.get("scope"),
            body.get("fingerprint"),
            body.get("action"),
        )
        if action == "tg_image":
            return self.image(scope, digest, body)
        if action not in ("tg_status", "tg_read", "tg_send", "tg_wait"):
            return INVALID
        waiting = action == "tg_wait"
        deadline = time.monotonic() + (
            min(body.get("wait_seconds", 20), 25) if waiting else 0
        )
        room = None
        while True:
            # Serialize auth with consumption and sends, but release between
            # wait polls so a revocation can immediately stop a pending call.
            with self.lock:
                if not self.matches(scope, digest):
                    return DENIED
                box = self.stores[scope]
                if not waiting:
                    return box.web({**body, "op": scope})
                current = self.state(scope)[0]
                if room and current != room:
                    return {"error": "stale_room"}
                room = current
                page = box.web(
                    {"op": scope, "action": "tg_read", "limit": body["limit"]}
                )
                if (
                    page.get("error")
                    or page.get("messages")
                    or time.monotonic() >= deadline
                ):
                    if "messages" in page:
                        page["timed_out"] = not page["messages"]
                    return page
            time.sleep(0.25)

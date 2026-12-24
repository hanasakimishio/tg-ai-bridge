"""SQLite mailbox and Unix socket server. Run with python3 -m bridge.store."""

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import pwd
import re
import socket
import socketserver
import sqlite3
import struct
import threading
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from .common import Bot, mentions, owner_and_exclusion, required, scopes, socket_path

GROUP_PARTICIPATION = (
    "仅在用户邀请的群聊时段内参与。只要求收信或等待时不要发言。"
    "无需 @，不用轮流。根据上下文决定要不要接话，被点名也可以跳过。"
    "跳过时不要发送任何文字或标记，避免复读、催答和互相接龙。"
)
DEFAULT_BOT_LIMIT = 3


@dataclass(frozen=True)
class Config:
    state: Path
    owner: int
    peer: int
    excluded: int = 0
    mode: str = "paired"
    bot_reply_limit: int = DEFAULT_BOT_LIMIT
    scope: str = "group"


class Mailbox:
    def __init__(self, cfg, tg):
        self.cfg, self.tg = cfg, tg
        if cfg.mode not in ("chat", "frontend", "paired", "muse"):
            raise ValueError("Unknown mode")
        if min(cfg.owner, cfg.peer, tg.id) < 1 or cfg.owner in (cfg.peer, tg.id):
            raise ValueError("Invalid local account settings")
        if (cfg.mode == "paired") != (cfg.peer != tg.id) or cfg.bot_reply_limit < 0:
            raise ValueError("Check bot settings")
        self.listener_name = ""
        self.listener_policy = "mention"  # Older paired listeners may omit policy.
        if cfg.scope not in ("group", "dm") or (
            cfg.scope == "dm" and cfg.mode == "paired"
        ):
            raise ValueError("Invalid scope")
        self.path = cfg.state / (cfg.scope + ".sqlite3")
        self.last_peer = 0
        self.peer_busy_until = 0
        self.guard = threading.RLock()
        with self.db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS binding(slot INTEGER PRIMARY KEY CHECK(slot=1),
                chat INTEGER, room TEXT, peer INTEGER, owner INTEGER, bot INTEGER,
                mode TEXT, salt BLOB, bot_budget INTEGER DEFAULT 0);
              CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, mid INTEGER UNIQUE,
                speaker TEXT, body TEXT, received INTEGER DEFAULT 0, ask INTEGER DEFAULT 0);
              CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY, digest TEXT, status TEXT, mid INTEGER);
              UPDATE receipts SET status='uncertain' WHERE status='sending';
            """)
            row = db.execute("SELECT * FROM binding").fetchone()
            if row and (
                row["owner"] != cfg.owner
                or row["mode"] != cfg.mode
                or row["peer"] != cfg.peer
                or row["bot"] != tg.id
                or not self.accepts(row["chat"])
            ):
                raise ValueError("Use separate state when switching participants")

    def accepts(self, chat):
        if type(chat) is not int:
            return False
        if self.cfg.scope == "dm":
            return chat == self.cfg.owner
        return chat < 0 and chat != self.cfg.excluded

    @contextlib.contextmanager
    def db(self):
        with (
            self.guard,
            contextlib.closing(sqlite3.connect(self.path, timeout=4)) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            yield db

    def online(self):
        return self.last_peer > 0 and time.monotonic() < max(
            self.last_peer + 20, self.peer_busy_until
        )

    def _receive(self, db, binding, body):
        sender, bot = body["sender"], body["bot"]
        if (
            type(sender) is not int
            or sender <= 0
            or type(bot) is not bool
            or sender in (self.tg.id, self.cfg.peer)
            or (self.cfg.scope == "dm" and (sender != self.cfg.owner or bot))
        ):
            return {"status": "ignored"}
        if sender == self.cfg.owner and not bot:
            speaker = "owner"
        else:
            # Stable inside one binding. No username, profile, roster or guest ID stored.
            kind = "bot" if bot else "human"
            tag = hmac.new(binding["salt"], str(sender).encode(), "sha256").hexdigest()[
                :12
            ]
            speaker = f"{kind}-{tag}"
        ask = self.cfg.mode not in ("chat", "muse") and bool(body["ask"])
        if bot:
            ask = ask and self.cfg.bot_reply_limit > 0 and binding["bot_budget"] > 0
        inserted = db.execute(
            "INSERT OR IGNORE INTO events(mid,speaker,body,ask) VALUES(?,?,?,?)",
            (body["mid"], speaker, body["text"][:4096], int(ask)),
        ).rowcount
        if inserted and not bot:
            db.execute("UPDATE binding SET bot_budget=?", (self.cfg.bot_reply_limit,))
        return {"status": "saved" if inserted else "duplicate"}

    def peer(self, body):
        if body.get("peer") != self.cfg.peer:
            return {"status": "denied"}
        op = body["op"]
        with self.db() as db:
            b = db.execute("SELECT * FROM binding").fetchone()
            if op == "bind":
                chat = body["chat"]
                if body["owner"] != self.cfg.owner or not self.accepts(chat):
                    return {"status": "denied"}
                if b and b["chat"] != chat:
                    return {"status": "occupied"}
                if not b:
                    db.execute(
                        "INSERT INTO binding(slot,chat,room,peer,owner,bot,mode,salt,bot_budget) "
                        "VALUES(1,?,?,?,?,?,?,?,?)",
                        (
                            chat,
                            str(uuid.uuid4()),
                            self.cfg.peer,
                            self.cfg.owner,
                            self.tg.id,
                            self.cfg.mode,
                            os.urandom(32),
                            self.cfg.bot_reply_limit,
                        ),
                    )
                self.last_peer = time.monotonic()
                self.listener_name = body["listener"].casefold()
                self.listener_policy = body.get("policy", "mention")
                return {"status": "bound", "mode": self.cfg.mode}
            if op == "pull":
                self.last_peer = time.monotonic()
                self.listener_name = body["listener"].casefold()
                self.listener_policy = body.get("policy", "mention")
                self.peer_busy_until = 0
                if not b or self.cfg.mode in ("chat", "muse"):
                    return {}
                # Include context only through the newest eligible group message.
                # Owner DMs go to the frontend in order, even when several arrive at once.
                order = "ASC" if self.cfg.scope == "dm" else "DESC"
                trigger = db.execute(
                    "SELECT seq,mid,speaker FROM events WHERE ask=1 ORDER BY seq "
                    + order
                    + " LIMIT 1"
                ).fetchone()
                if not trigger:
                    return {}
                # Charge one evaluation for a burst, even if the model stays quiet.
                # Neither duplicates nor a full queue of bot posts can renew the cap.
                if trigger["speaker"].startswith("bot-"):
                    budget = min(b["bot_budget"], self.cfg.bot_reply_limit)
                    if not budget:
                        db.execute(
                            "UPDATE events SET ask=0 WHERE seq<=?", (trigger["seq"],)
                        )
                        return {}
                    db.execute("UPDATE binding SET bot_budget=?", (budget - 1,))
                self.peer_busy_until = time.monotonic() + 180
                rows = db.execute(
                    "SELECT speaker,body FROM events WHERE seq<=? ORDER BY seq DESC LIMIT 18",
                    (trigger["seq"],),
                ).fetchall()
                db.execute("UPDATE events SET ask=0 WHERE seq<=?", (trigger["seq"],))
                return {
                    "room": b["room"],
                    "chat": b["chat"],
                    "reply_to": trigger["mid"],
                    "history": [dict(r) for r in reversed(rows)],
                }
            if not b or body.get("chat") != b["chat"]:
                return {"status": "unbound"}
            if op == "unbind":
                if body.get("owner") != self.cfg.owner:
                    return {"status": "denied"}
                for table in ("events", "receipts", "binding"):
                    db.execute("DELETE FROM " + table)
                self.peer_busy_until = 0
                return {"status": "closed"}
            if op == "scope":
                return {"status": "bound", "room": b["room"]}
            if body.get("room") != b["room"]:
                return {"status": "stale"}
            if op == "confirm":
                return {"current": True}
            if op == "input":
                return self._receive(db, b, body)
            if op == "frontend" and self.cfg.mode not in ("chat", "muse"):
                db.execute(
                    "INSERT OR IGNORE INTO events(mid,speaker,body) VALUES(?,?,?)",
                    (body["mid"], "frontend", body["text"][:4096]),
                )
                return {"status": "saved"}
            return {"status": "denied"}

    def send(self, body):
        text = body["message"].strip()
        key, reply = body["request_id"], body.get("reply_to")
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", key) or not 1 <= len(text) <= 2000:
            return {"error": "invalid_arguments"}
        digest = hashlib.sha256(json.dumps([text, reply]).encode()).hexdigest()
        # Serialize with unbind and reserve the request before the remote effect.
        with self.guard:
            with self.db() as db:
                b = db.execute("SELECT * FROM binding").fetchone()
                if not b or b["room"] != body["room"]:
                    return {"error": "stale_room"}
                old = db.execute("SELECT * FROM receipts WHERE id=?", (key,)).fetchone()
                if old:
                    if old["digest"] != digest:
                        return {"error": "request_conflict"}
                    return {
                        "status": old["status"],
                        "message_id": old["mid"],
                        "repeated": True,
                    }
                data = {
                    "chat_id": b["chat"],
                    "text": text,
                    "link_preview_options": {"is_disabled": True},
                }
                if reply is not None:
                    if not db.execute(
                        "SELECT 1 FROM events WHERE mid=?", (reply,)
                    ).fetchone():
                        return {"error": "invalid_reply"}
                    data["reply_parameters"] = {"message_id": reply}
                if not self.online():
                    return {"error": "listener_offline"}
                db.execute(
                    "INSERT INTO receipts VALUES(?,?,'sending',NULL)", (key, digest)
                )
            try:
                mid = self.tg("sendMessage", data, timeout=8)["message_id"]
            except Exception:  # noqa: BLE001 - delivery may already have happened
                with self.db() as db:
                    db.execute(
                        "UPDATE receipts SET status='uncertain' WHERE id=?", (key,)
                    )
                return {"status": "uncertain"}
            with self.db() as db:
                ask = False
                if self.cfg.mode == "paired":
                    ask = self._invite_paired(db, text, reply)
                db.execute(
                    "INSERT INTO events(mid,speaker,body,received,ask) VALUES(?,?,?,1,?)",
                    (
                        mid,
                        "muse" if self.cfg.mode == "muse" else "chat",
                        text,
                        int(ask),
                    ),
                )
                db.execute(
                    "UPDATE receipts SET status='sent',mid=? WHERE id=?", (mid, key)
                )
            return {"status": "sent", "message_id": mid}

    def _invite_paired(self, db, text, reply):
        # Locally confirmed MCP posts are already part of a user-invited chat.
        if self.listener_policy == "conversation":
            return True
        handles = mentions(text)
        if handles:
            return self.listener_name in handles
        return (
            reply is not None
            and db.execute(
                "SELECT 1 FROM events WHERE mid=? AND speaker='frontend'", (reply,)
            ).fetchone()
            is not None
        )

    def web(self, body):
        action = body["action"]
        if self.cfg.mode == "frontend":
            return {"error": "disabled"}
        if body.get("op") != self.cfg.scope:
            return {"error": "invalid_arguments"}
        if action == "tg_send":
            return self.send(body)
        deadline = time.monotonic() + (
            min(body["wait_seconds"], 25) if action == "tg_wait" else 0
        )
        room = None
        while True:
            with self.db() as db:
                b = db.execute("SELECT * FROM binding").fetchone()
                if action == "tg_status":
                    result = {
                        "scope": self.cfg.scope,
                        "online": self.online(),
                        "mode": self.cfg.mode,
                        "self": "@" + self.tg.username,
                        "bound": bool(b),
                        "unread": db.execute(
                            "SELECT count(*) FROM events WHERE received=0"
                        ).fetchone()[0],
                    }
                    if b:
                        result["room"] = b["room"]
                        if self.cfg.mode == "paired" and self.listener_name:
                            result["frontend"] = "@" + self.listener_name
                    if "request_id" in body:
                        receipt = db.execute(
                            "SELECT status,mid AS message_id FROM receipts WHERE id=?",
                            (body["request_id"],),
                        ).fetchone()
                        result["receipt"] = dict(receipt) if receipt else None
                    return result
                if action not in ("tg_read", "tg_wait"):
                    return {"error": "invalid_arguments"}
                if not b or (room and room != b["room"]):
                    return {"error": "stale_room"}
                room = b["room"]
                recent = action == "tg_read" and body.get("mode") == "recent"
                limit = max(1, min(body["limit"], 20))
                rows = db.execute(
                    "SELECT seq,mid AS message_id,speaker,body AS text FROM events "
                    + (
                        "ORDER BY seq DESC"
                        if recent
                        else "WHERE received=0 ORDER BY seq"
                    )
                    + " LIMIT ?",
                    (limit + 1,),
                ).fetchall()
                if rows or time.monotonic() >= deadline:
                    page = rows[:limit]
                    if recent:
                        page.reverse()
                    else:
                        db.executemany(
                            "UPDATE events SET received=1 WHERE seq=?",
                            [(r["seq"],) for r in page],
                        )
                    result = {
                        "room": room,
                        "messages": [
                            {k: r[k] for k in ("message_id", "speaker", "text")}
                            for r in page
                        ],
                        "has_more": len(rows) > limit,
                        "timed_out": not rows and action == "tg_wait",
                    }
                    if self.cfg.scope == "group":
                        result["participation"] = GROUP_PARTICIPATION
                    return result
            time.sleep(0.35)


class Mailboxes:
    """One standalone Chat bot. The gateway selects a mailbox using a scoped key."""

    def __init__(self, stores):
        self.stores = stores
        self.cfg = next(iter(stores.values())).cfg

    def web(self, body):
        store = self.stores.get(body.get("op"))
        return store.web(body) if store else {"error": "disabled"}


def peer_uid(connection):
    credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    return struct.unpack("iII", credentials)[1]


def server(store, path, web_uid, relay_uid=None):
    if web_uid == os.getuid() or relay_uid in (web_uid, os.getuid()):
        raise ValueError("Use different local accounts for socket clients and server")

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(5)
            uid = peer_uid(self.request)
            if uid not in (web_uid, relay_uid):
                return
            # Only the kernel identifies the caller. Ignore any claimed role.
            try:
                raw = self.rfile.read(32769)
                if len(raw) > 32768:
                    raise ValueError()
                body = json.loads(raw)
                result = store.web(body) if uid == web_uid else store.peer(body)
            except Exception:  # noqa: BLE001 - keep RPC errors free of request data
                result = {"error": "unavailable"}
            with contextlib.suppress(OSError):
                self.wfile.write(
                    json.dumps(result, ensure_ascii=False).encode() + b"\n"
                )

    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

        def handle_error(self, *args):
            pass

    return Server(str(path), Handler)


@contextlib.contextmanager
def gateway_socket(store):
    if not hasattr(socket, "SO_PEERCRED"):
        raise RuntimeError("Gateway requires Linux SO_PEERCRED")
    path = socket_path()
    web = pwd.getpwnam(required("GATEWAY_USER")).pw_uid
    relay = (
        pwd.getpwnam(required("RELAY_USER")).pw_uid
        if store.cfg.mode == "paired"
        else None
    )
    if path.parent == store.cfg.state or path.parent.stat().st_mode & 0o022:
        raise ValueError("Use a separate, protected socket directory")
    # Another instance with a different database may have the same path by mistake.
    with path.with_name(path.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.is_socket():
            path.unlink()
        with server(store, path, web, relay) as listener:
            path.chmod(0o660)
            try:
                yield listener
            finally:
                path.unlink(missing_ok=True)


def main():
    from .frontend import Frontend
    from .relay import Relay

    os.umask(0o077)
    state = Path(required("BRIDGE_STATE"))
    owner, excluded = owner_and_exclusion()
    mode = required("MODE")
    if mode not in ("chat", "frontend", "paired", "muse") or not state.is_absolute():
        raise ValueError("Check MODE and BRIDGE_STATE")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state.stat().st_mode & 0o077:
        raise ValueError("Protect the state directory")
    with (state / "store.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        role = "chat" if mode == "paired" else mode
        bot = Bot(required(role.upper() + "_BOT_TOKEN"))
        peer = int(required("FRONTEND_BOT_ID")) if mode == "paired" else bot.id
        cfg = Config(
            state,
            owner,
            peer,
            excluded,
            mode,
            int(os.getenv("BOT_REPLY_LIMIT", str(DEFAULT_BOT_LIMIT))),
        )
        active = scopes(os.environ)
        if mode == "paired":
            if active != ("group",):
                raise ValueError("Use standalone mode for DMs")
            store = Mailbox(cfg, bot)
            with gateway_socket(store) as listener:
                listener.serve_forever()
            return
        stores = {s: Mailbox(replace(cfg, scope=s), bot) for s in active}
        if mode == "muse":
            from .muse import Muse

            store = Muse(stores)
            relays = store.listeners
        else:
            store = Mailboxes(stores)
            relays = [
                Relay(
                    owner,
                    bot,
                    Frontend(scope=s) if mode == "frontend" else None,
                    excluded,
                    local=box.peer,
                    policy=os.getenv("REPLY_MODE", "conversation"),
                    scope=s,
                )
                for s, box in stores.items()
            ]
        if mode == "frontend":
            relays[0].poll(*relays[1:])
            return
        with gateway_socket(store) as listener:
            threading.Thread(target=listener.serve_forever, daemon=True).start()
            try:
                relays[0].poll(*relays[1:])
            finally:
                listener.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - an exception message can contain a bot URL
        raise SystemExit("Store stopped: " + type(exc).__name__) from None

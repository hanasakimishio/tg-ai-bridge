"""Owner consent and isolation tests. All identities, messages and credentials are synthetic."""

import hashlib
import importlib.util
import secrets
import sqlite3
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from bridge.muse import Muse
from bridge.start import settings
from bridge.store import Config, Mailbox
from tests.fakes import CHAT, FRONTEND, GROUP, OWNER, FakeTelegram, message
from tests.test_dm import dm


class MuseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tg = FakeTelegram((OWNER, GROUP))
        self.bot = self.tg.bot(CHAT)
        self.bind = "/bind@" + self.bot.username
        self.new_keys()
        self.start()

    def new_keys(self):
        self.keys = {s: secrets.token_hex(32) for s in ("dm", "group")}
        self.hashes = {
            s: hashlib.sha256(k.encode()).hexdigest() for s, k in self.keys.items()
        }

    def start(self, active=("group", "dm")):
        self.bridge = Muse(
            {
                s: Mailbox(
                    Config(self.root, OWNER, CHAT, mode="muse", scope=s), self.bot
                )
                for s in active
            }
        )
        for listener in self.bridge.listeners:
            listener.call(op="pull")

    def push(self, item):
        for listener in self.bridge.listeners:
            listener.update({"message": item})

    def request(self, action="pair", **kwargs):
        body = {
            "op": "muse_setup",
            "action": action,
            "bot": self.bot.username,
            "hashes": {s: self.hashes[s] for s in self.bridge.stores},
        }
        return self.bridge.web({**body, **kwargs})

    def web(self, scope="dm", action="tg_status", **kwargs):
        return self.bridge.web(
            {
                "op": "muse",
                "scope": scope,
                "action": action,
                "limit": 10,
                "fingerprint": self.hashes[scope],
                **kwargs,
            }
        )

    def approve(self):
        if "group" in self.bridge.stores:
            self.push(message(self.bind))
        result = self.request()
        self.assertEqual(set(result), {"command", "expires_in_seconds"})
        self.assertEqual(result["expires_in_seconds"], 600)
        self.push(dm(result["command"]))
        self.assertTrue(all(self.request("check").values()))

    @unittest.skipUnless(
        importlib.util.find_spec("PIL"), "install requirements.txt for images"
    )
    def test_media_is_fetched_only_by_an_authorized_reader(self):
        from tests.fakes import download

        calls = []

        def revoke_in_flight(file_id):
            calls.append(file_id)
            self.push(dm("/revoke dm", mid=90))
            return download(file_id)

        self.bot.download = revoke_in_flight
        self.push(dm("", mid=50, sticker={"file_id": "before"}))
        self.approve()
        self.push(dm("", mid=52, sticker={"file_id": "sample-sticker"}))
        self.assertEqual(self.web()["unread"], 1)
        msg = self.web("dm", "tg_read", mode="recent")["messages"][0]
        self.assertNotIn("sample-sticker", repr(msg))
        req = msg["image"]["request"]
        self.assertEqual(
            self.web(**req, fingerprint=self.hashes["group"])["error"], "unauthorized"
        )
        self.assertFalse(calls)
        self.assertEqual(self.web(**req)["error"], "unauthorized")
        self.assertEqual(calls, ["sample-sticker"])
        self.assertEqual(self.web(**req)["error"], "unauthorized")
        self.assertEqual(len(calls), 1)

    def test_approval_no_prior_messages_and_no_raw_secrets(self):
        self.assertEqual(self.request()["error"], "bind_group_first")
        self.push(message(self.bind, who=71))
        self.push(message(self.bind, forward_origin={}))
        self.assertEqual(self.request()["error"], "bind_group_first")
        self.push(message(self.bind))
        self.assertIn("私聊批准", self.tg.sent[-1].text)
        self.push(dm("before"))
        self.push(message("before"))
        cmd = self.request()["command"]
        for bad in [
            dm(cmd, who=81),
            dm(cmd, bot=True),
            dm(cmd, via_bot={}),
            dm(cmd, forward_origin={}),
            dm(cmd, forward_from_message_id=5),
            dm(cmd, chat={"id": 81, "type": "private"}),
            dm(cmd, business_connection_id="test"),
            message(cmd),
            dm("", caption=cmd),
            dm("/start"),
            dm("/allow"),
        ]:
            self.push(bad)
            self.assertFalse(any(self.request("check").values()))
        self.assertFalse(
            any(k in repr(self.bridge.pending) for k in [cmd, *self.keys.values()])
        )
        self.push(dm(cmd))
        self.assertTrue(self.tg.sent[-1].protect_content)
        self.assertTrue(all(self.request("check").values()))
        for s in self.hashes:
            self.assertEqual(self.web(s)["unread"], 0)
            self.assertNotIn("fingerprint", self.web(s))
        for path in self.root.glob("*.sqlite3"):
            self.assertFalse(
                any(k.encode() in path.read_bytes() for k in [cmd, *self.keys.values()])
            )

    def test_different_scopes_receipts_and_revocation(self):
        self.approve()
        self.push(dm("private", mid=5))
        self.push(message("public", mid=5))
        self.push(message("another bot", mid=6, who=FRONTEND))
        self.push(message("guest", mid=7, who=88))
        self.push(dm("stranger", who=88, mid=6))
        self.start()
        self.assertEqual(
            self.web("group", fingerprint=self.hashes["dm"])["error"], "unauthorized"
        )
        self.assertEqual(
            self.web("dm", fingerprint=self.hashes["group"])["error"], "unauthorized"
        )
        self.assertEqual(self.web("dm", "tg_read")["messages"][0]["text"], "private")
        self.assertEqual(self.web("group")["unread"], 3)
        items = self.web("group", "tg_wait", wait_seconds=1)["messages"]
        self.assertEqual([m["text"] for m in items], ["public", "another bot", "guest"])
        self.assertTrue(items[1]["speaker"].startswith("bot-"))
        self.assertTrue(items[2]["speaker"].startswith("human-"))
        req = dict(
            room=self.web()["room"], request_id=str(uuid.uuid4()), message="reply"
        )
        self.assertEqual(self.web("group", "tg_send", **req)["error"], "stale_room")
        self.assertEqual(self.web("dm", "tg_send", **req)["status"], "sent")
        self.assertTrue(self.web("dm", "tg_send", **req)["repeated"])
        recent = self.web("dm", "tg_read", mode="recent")["messages"]
        self.assertEqual([m["speaker"] for m in recent], ["owner", "muse"])
        self.assertIsNone(self.web("group", request_id=req["request_id"])["receipt"])
        self.push(dm("/revoke dm"))
        self.assertEqual(self.web()["error"], "unauthorized")
        self.assertEqual(
            self.web("group", "tg_send", **{**req, "room": self.web("group")["room"]})[
                "status"
            ],
            "sent",
        )
        self.assertEqual(self.tg.sent[-1].chat_id, GROUP)
        self.push(dm("/stop"))
        self.assertEqual(self.web("group")["error"], "unauthorized")

    def test_expiry_cancellation_replay_and_rebind(self):
        self.approve()
        active = self.hashes.copy()
        self.new_keys()
        with patch("bridge.muse.time.monotonic", return_value=1):
            old = self.request()["command"]
        with patch("bridge.muse.time.monotonic", return_value=602):
            self.push(dm(old))
        self.assertFalse(any(self.request("check").values()))
        cmd = self.request()["command"]
        self.push(dm("/cancel"))
        self.push(dm(cmd))
        self.assertTrue(all(self.request("check", hashes=active).values()))
        old_room = self.web("dm", fingerprint=active["dm"])["room"]
        current = self.request()["command"]
        self.push(dm(current))
        self.push(dm("new", mid=7))
        self.push(dm(current))
        self.assertEqual(self.web()["unread"], 1)
        self.assertNotEqual(self.web()["room"], old_room)
        self.assertFalse(any(self.request("check", hashes=active).values()))
        self.new_keys()
        pending = self.request()["command"]
        self.push(message("/unbind@" + self.bot.username))
        self.push(message(self.bind))
        self.push(dm(pending))
        self.assertFalse(any(self.request("check").values()))

    def test_wait_stops_on_removal_and_dm_survives(self):
        self.approve()

        def event(uid):
            self.bridge.membership(
                {
                    "chat": {"id": GROUP},
                    "new_chat_member": {"status": "left", "user": {"id": uid}},
                }
            )

        event(FRONTEND)
        self.assertTrue(self.web("group")["bound"])
        timer = threading.Timer(0.1, event, args=[CHAT])
        timer.start()
        result = self.web("group", "tg_wait", wait_seconds=2)
        timer.join()
        self.assertEqual(result["error"], "unauthorized")
        self.assertTrue(self.web()["bound"])

    def test_single_poll_dispatch_and_own_departure(self):
        self.approve()
        calls = []

        class EndOfStream(BaseException):
            pass

        def telegram(op, data, timeout=0):
            if op == "getWebhookInfo":
                return {}
            calls.append((op, data))
            if len(calls) > 1:
                raise EndOfStream
            return [
                {"update_id": 4, "message": dm("first", mid=4)},
                {"update_id": 5, "message": message("second", mid=4)},
                {
                    "update_id": 6,
                    "my_chat_member": {
                        "chat": {"id": GROUP},
                        "new_chat_member": {"user": {"id": CHAT}, "status": "kicked"},
                    },
                },
            ]

        telegram.id, telegram.username = self.bot.id, self.bot.username
        first, *others = self.bridge.listeners
        for listener in self.bridge.listeners:
            listener.bot = telegram
        with patch("bridge.relay.threading.Thread"), self.assertRaises(EndOfStream):
            first.poll(*others)
        self.assertEqual([op for op, _ in calls], ["getUpdates", "getUpdates"])
        self.assertEqual([args["offset"] for _, args in calls], [0, 7])
        self.assertEqual(calls[0][1]["allowed_updates"], ["message", "my_chat_member"])
        self.assertEqual(self.web("dm")["unread"], 1)
        self.assertEqual(self.web("group")["error"], "unauthorized")

    def test_disabled_and_invalid_inputs(self):
        for bad in [
            {"hashes": {}},
            {"hashes": {"dm": "a" * 64, "group": "a" * 64}},
            {"hashes": {"dm": None, "group": "a" * 64}},
            {"bot": "wrong_bot"},
            {"op": "dm"},
            {"action": "tg_pair"},
            {"room": "other"},
        ]:
            self.assertIn("error", self.request(**bad))
        self.assertEqual(self.bridge.pending, {})
        self.start(("dm",))
        self.approve()
        self.push(message(self.bind))
        self.assertEqual(self.web("group")["error"], "unauthorized")
        self.assertTrue(self.web()["bound"])

    def test_group_only_and_multi_bot_launcher(self):
        self.start(("group",))
        self.approve()
        self.assertEqual(self.web()["error"], "unauthorized")
        self.assertTrue(self.web("group")["bound"])
        paths = []
        for uid in (CHAT, FRONTEND):
            path = self.root / str(uid)
            path.write_text(
                f"MODE=muse\nBRIDGE_SCOPE=both\nOWNER_ID={OWNER}\n"
                f"MUSE_BOT_TOKEN={uid}:fixture\nBRIDGE_STATE={self.root}/{uid}-state\n"
                f"BRIDGE_SOCKET={self.root}/{uid}.sock\nGATEWAY_USER=bridge-web\n"
            )
            paths.append(path)
        self.assertEqual(len(settings(paths)), 2)
        with self.assertRaises(ValueError):
            settings([paths[0], paths[0]])

    def test_dual_approval_rolls_back_if_one_mailbox_fails(self):
        self.approve()
        active = self.hashes.copy()
        self.push(message("retained", mid=22))
        self.new_keys()
        cmd = self.request()["command"]
        with self.bridge.stores["dm"].db() as db:
            db.execute(
                "CREATE TRIGGER fail BEFORE INSERT ON muse_grant BEGIN SELECT RAISE(ABORT,'test'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.push(dm(cmd))
        self.assertTrue(all(self.request("check", hashes=active).values()))
        self.assertEqual(self.web("group", fingerprint=active["group"])["unread"], 1)

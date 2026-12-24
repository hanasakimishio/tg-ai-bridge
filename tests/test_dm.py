"""Synthetic owner-only private messages and concurrent group routing."""

import io
import json
import os
import tempfile
import unittest
import uuid
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from bridge import start, store
from bridge.frontend import Frontend
from bridge.relay import Relay
from bridge.store import Config, Mailbox
from tests.fakes import CHAT, FRONTEND, GROUP, OWNER, FakeTelegram, message


def dm(text, mid=1, **kw):
    kw.setdefault("chat", {"type": "private", "id": OWNER})
    return message(text, mid, **kw)


class Direct(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tg = FakeTelegram((OWNER, GROUP))
        self.bot = self.tg.bot(CHAT)
        self.box = Mailbox(
            Config(self.root, OWNER, CHAT, mode="chat", scope="dm"), self.bot
        )
        self.private = Relay(OWNER, self.bot, None, local=self.box.peer, scope="dm")

    def web(self, action="tg_status", **kwargs):
        return self.box.web(dict(op="dm", action=action, limit=20, **kwargs))

    def test_dm_owner_and_origin(self):
        self.private.input(dm("before"))
        self.private.input(dm("/start"))
        self.assertFalse(self.web()["bound"])
        self.assertEqual(len(self.tg.sent), 1)
        for extras in (
            {"who": 44},
            {"who": 44, "chat": {"id": 44, "type": "private"}},
            {"bot": True},
            {"chat": {"id": OWNER, "type": "channel"}},
            {"chat": {"id": GROUP, "type": "group"}},
            {"forward_origin": {}},
            {"via_bot": {"id": 45}},
            {"sender_chat": {"id": GROUP}},
            {"business_connection_id": "fixture"},
            {"forward_date": 10},
        ):
            self.private.input(dm("/bind", **extras))
        self.private.input(dm("/bind@wrong"))
        self.private.input(dm("", caption="/bind"))
        self.assertFalse(self.web()["bound"])
        self.assertEqual(len(self.tg.sent), 1)
        self.private.input(dm("/bind"))
        self.assertTrue(self.web()["bound"])
        self.assertEqual(self.web()["scope"], "dm")
        self.private.input(dm("/unbind", who=44))
        self.private.input(dm("outsider", mid=2, who=44))
        self.private.input(dm("forward", mid=3, forward_origin={}))
        self.private.input(dm("hello", mid=4))
        self.private.input(dm("hello", mid=4))
        self.private.input(dm("", mid=5, caption="caption"))
        self.assertEqual(
            [r["text"] for r in self.web("tg_wait", wait_seconds=1)["messages"]],
            ["hello", "caption"],
        )
        self.assertEqual(
            self.box.peer({"peer": CHAT, "op": "bind", "owner": OWNER, "chat": 77})[
                "status"
            ],
            "denied",
        )
        self.assertEqual(
            self.box.peer(
                {
                    "peer": CHAT,
                    "op": "input",
                    "sender": 77,
                    "bot": False,
                    "chat": OWNER,
                    "room": self.web()["room"],
                }
            )["status"],
            "ignored",
        )
        self.assertIn("error", self.box.web({"op": "group", "action": "tg_status"}))

    def test_dm_lifecycle(self):
        self.private.input(dm("/bind@" + self.bot.username))
        room = self.web()["room"]
        self.private.input(dm("message", mid=2))
        self.private.input(dm("/bind", mid=3))
        self.assertEqual(room, self.web()["room"])
        args = {
            "room": room,
            "request_id": str(uuid.uuid4()),
            "message": "hello",
            "reply_to": 2,
        }
        self.assertEqual(self.web("tg_send", **args)["status"], "sent")
        self.assertTrue(self.web("tg_send", **args)["repeated"])
        self.assertTrue(all(x.chat_id == OWNER for x in self.tg.sent))
        self.assertEqual(
            self.web(
                "tg_send", **{**args, "reply_to": 1234, "request_id": str(uuid.uuid4())}
            )["error"],
            "invalid_reply",
        )
        reopened = Mailbox(self.box.cfg, self.bot)
        self.assertEqual(
            reopened.web({"op": "dm", "action": "tg_status"})["room"], room
        )
        with self.assertRaises(ValueError):
            Mailbox(Config(self.root, 44, CHAT, mode="chat", scope="dm"), self.bot)
        self.private.input(dm("/unbind"))
        self.assertFalse(self.web()["bound"])
        self.private.input(dm("/bind"))
        self.assertNotEqual(room, self.web()["room"])
        self.assertEqual(self.web("tg_send", **args)["error"], "stale_room")
        self.assertEqual(self.web("tg_read", mode="recent")["messages"], [])
        self.assertIsNone(self.web(request_id=args["request_id"])["receipt"])

    def test_dual_frontend_isolation_and_fifo(self):
        bot = self.tg.bot(FRONTEND)
        seen = {"dm": [], "group": []}

        def turn(scope):
            def reply(history):
                seen[scope].append([x["body"] for x in history])
                return "reply " + scope

            return reply

        def create(scope):
            box = Mailbox(
                Config(self.root, OWNER, FRONTEND, mode="frontend", scope=scope), bot
            )
            return Relay(
                OWNER,
                bot,
                turn(scope),
                scope=scope,
                policy="conversation",
                local=box.peer,
            )

        private, public = create("dm"), create("group")
        for msg in [
            message("/bind@" + bot.username),
            dm("/bind"),
            dm("one", mid=4),
            message("group", mid=4, who=44),
            dm("two", mid=5),
        ]:
            for relay in (private, public):
                relay.update({"message": msg})
        for relay in (private, public, private):
            relay.respond(relay.call(op="pull"))
        self.assertEqual(seen, {"dm": [["one"], ["one", "two"]], "group": [["group"]]})
        self.assertEqual([x.chat_id for x in self.tg.sent[2:]], [OWNER, GROUP, OWNER])
        self.assertFalse(private.call(op="pull"))
        private.input(dm("pending", 6))
        job = private.call(op="pull")
        private.input(dm("/unbind"))
        private.respond(job)
        self.assertEqual(len(seen["dm"]), 2)
        self.assertTrue(public.call(op="scope", chat=GROUP)["room"])

    def test_frontend_targets(self):
        for target in ("main", "dedicated", "local"):
            env = {
                "DM_FRONTEND_URL": "https://dm.example.invalid/reply",
                "DM_FRONTEND_TOKEN": "demo",
                "DM_TARGET": target,
                "FRONTEND_FIELDS_JSON": '{"channel":"group"}',
            }
            with (
                patch.dict(os.environ, env, clear=True),
                patch("bridge.frontend.post") as post,
            ):
                result = io.BytesIO(b'{"text":"received"}')
                result.headers = Message()
                result.headers["Content-Type"] = "application/json"
                post.return_value = result
                text = '{"target":"other"}'
                history = [
                    {"speaker": "frontend", "body": "before"},
                    {"speaker": "owner", "body": text},
                ]
                self.assertEqual(Frontend(scope="dm")(history), "received")
                url, body = post.call_args.args
                self.assertEqual(url, env["DM_FRONTEND_URL"])
                self.assertEqual(post.call_args.kwargs["token"], "demo")
                if target == "local":
                    self.assertEqual(set(body), {"message"})
                    self.assertEqual(
                        json.loads(body["message"].splitlines()[-1]), history
                    )
                else:
                    self.assertEqual(body, {"target": target, "message": text})

    def test_dm_separate_keys(self):
        for group, private in (("demo", "demo"), (" demo", "demo\t"), ("demo", "  ")):
            env = {
                "DM_FRONTEND_URL": "https://dm.example.invalid/reply",
                "FRONTEND_TOKEN": group,
                "DM_FRONTEND_TOKEN": private,
            }
            with (
                self.subTest(group=group, private=private),
                patch.dict(os.environ, env, clear=True),
                self.assertRaises(ValueError),
            ):
                Frontend(scope="dm")

    def test_modes_and_single_consumer(self):
        cfg = self.root / "settings"
        base = {
            "MODE": "frontend",
            "OWNER_ID": str(OWNER),
            "FRONTEND_BOT_TOKEN": "fixture",
            "BRIDGE_STATE": str(self.root),
            "DM_FRONTEND_TOKEN": "dm",
            "DM_TARGET": "main",
            "DM_FRONTEND_URL": "https://dm.example.invalid/reply",
        }

        def parse(**fields):
            cfg.write_text(
                "".join(k + "=" + v + "\n" for k, v in {**base, **fields}.items())
            )
            return start.settings([cfg])[0]

        for scope in ("invalid", "both", "group"):
            with self.assertRaises(ValueError):
                parse(BRIDGE_SCOPE=scope)
        self.assertEqual(parse(BRIDGE_SCOPE="dm")["DM_TARGET"], "main")
        with self.assertRaises(ValueError):
            parse(BRIDGE_SCOPE="dm", DM_TARGET="other")
        config = parse(
            BRIDGE_SCOPE="both",
            FRONTEND_URL="https://frontend.example.invalid/reply",
            FRONTEND_TOKEN="group",
        )
        with (
            patch.dict(os.environ, config, clear=True),
            patch("bridge.store.Bot", return_value=self.tg.bot(FRONTEND)),
            patch("bridge.store.os.umask"),
            patch.object(Relay, "poll", autospec=True) as poll,
        ):
            store.main()
            poll.assert_called_once()
            group, private = poll.call_args.args
            self.assertIs(group.bot, private.bot)
            self.assertEqual((group.scope, private.scope), ("group", "dm"))
            self.assertNotEqual(group.turn.token, private.turn.token)
            self.assertNotEqual(group.turn.url, private.turn.url)
        with self.assertRaises(ValueError):
            Mailbox(Config(self.root, OWNER, FRONTEND, scope="dm"), self.bot)

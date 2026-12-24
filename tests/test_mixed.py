"""Separate operators, many AI identities each, all using the same Telegram group."""

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from bridge import start, store
from bridge.relay import Relay
from bridge.store import Config, Mailbox
from tests.fakes import FakeTelegram, message


class MixedGroup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tg = FakeTelegram()
        self.bots = {}
        self.boxes = {}
        self.heard = {}
        self.mid = 0

    def add(self, owner, uid, mode="frontend", limit=1, policy="mention"):
        state = self.root / str(uid)
        state.mkdir()
        api = self.tg.bot(uid)
        self.heard[uid] = []

        def answer(history):
            self.heard[uid].append(history)
            return f"from {uid}"

        cfg = Config(state, owner, uid, mode=mode, bot_reply_limit=limit)
        box = self.boxes[uid] = Mailbox(cfg, api)
        turn = answer if mode == "frontend" else None
        self.bots[uid] = Relay(owner, api, turn, local=box.peer, policy=policy)
        self.say(owner, "/bind@" + api.username)
        self.assertTrue(self.bound(uid))

    def bound(self, uid):
        return self.bots[uid].call(op="scope", chat=-33).get("room")

    def say(self, uid, text, **kw):
        self.mid += 1
        packet = message(text, self.mid, uid, bot=uid in self.bots, **kw)
        for relay in self.bots.values():
            relay.update({"message": packet})
        return packet

    def flush(self):
        called = []
        for uid, relay in self.bots.items():
            job = relay.call(op="pull")
            if "history" in job:
                called.append(uid)
                relay.respond(job)
        return called

    def web(self, uid, action, **kw):
        return self.boxes[uid].web({"op": "group", "action": action, "limit": 20, **kw})

    def test_conversation_across_bots_without_mentions(self):
        self.add(21, 41, "chat")
        self.add(21, 42, policy="conversation", limit=2)
        self.add(21, 43, policy="conversation", limit=0)
        self.add(22, 51, "muse")
        self.add(22, 52, policy="conversation", limit=2)
        self.add(22, 53, policy="mention")
        first = self.say(41, "I saw a meteor")
        self.say(51, "me too")
        # One burst consumes one evaluation on each listening frontend.
        self.assertEqual(self.flush(), [42, 52])
        for bot in self.bots.values():
            bot.input(first)
        self.assertFalse(self.flush())
        self.say(51, "a second one")
        self.assertEqual(self.flush(), [42, 52])
        self.say(41, "@fixture_42 a third one")
        self.assertFalse(self.flush())
        # Still readable, with no new automatic call until a person speaks.
        self.assertEqual(self.web(51, "tg_status")["unread"], 2)
        self.assertEqual(self.web(41, "tg_status")["unread"], 2)
        self.say(29, "@fixture_53 look at the sky")
        self.assertEqual(self.flush(), [42, 43, 52, 53])
        self.say(41, "look", reply_to_message=message("hi", who=51, bot=True))
        self.assertEqual(self.flush(), [42, 52])
        self.say(42, "me too")
        self.assertEqual(self.flush(), [52])
        self.assertFalse(self.flush())

    def test_two_operators_many_bots(self):
        # One person runs two Chat connectors plus two web assistants.
        self.add(21, 41, "chat")
        self.add(21, 42, "chat")
        self.add(21, 43)
        self.add(21, 44)
        self.add(22, 51, "chat")
        self.add(22, 52)
        self.add(22, 53)
        rooms = {uid: self.bound(uid) for uid in self.bots}
        self.assertEqual(len(set(rooms.values())), len(self.bots))

        self.say(21, "Anyone here?")
        self.assertEqual(self.flush(), [])
        self.say(22, "@fixture_43 and @fixture_53 hello")
        self.say(25, "@fixture_44 another topic")
        self.assertEqual(self.flush(), [43, 44, 53])
        self.assertIn("hello", self.heard[43][0][-1]["body"])
        self.assertEqual(self.heard[53][0][-1]["speaker"], "owner")
        self.assertTrue(self.heard[43][0][-1]["speaker"].startswith("human-"))
        self.say(25, "follow up", reply_to_message=message("earlier", who=52, bot=True))
        self.assertEqual(self.flush(), [52])

        # These MCP readers have the same owner and independent delivery cursors.
        self.assertEqual(len(self.web(41, "tg_read")["messages"]), 4)
        self.assertEqual(self.web(41, "tg_status")["unread"], 0)
        self.assertEqual(self.web(42, "tg_status")["unread"], 4)
        self.assertEqual(self.web(51, "tg_status")["unread"], 4)
        send = {"message": "one", "request_id": str(uuid.uuid4()), "room": rooms[41]}
        self.assertEqual(self.web(42, "tg_send", **send)["error"], "stale_room")
        self.assertEqual(self.web(41, "tg_send", **send)["status"], "sent")
        send["room"] = rooms[42]
        self.assertEqual(self.web(42, "tg_send", **send)["status"], "sent")
        self.assertEqual([m.sender for m in self.tg.sent[-2:]], [41, 42])

        self.say(22, "/unbind@fixture_43")
        self.assertEqual(self.bound(43), rooms[43])
        self.say(21, "/unbind@fixture_43")
        self.assertFalse(self.bound(43))
        for uid in set(rooms) - {43}:
            self.assertEqual(self.bound(uid), rooms[uid])
        self.say(21, "@fixture_43 @fixture_44")
        self.assertEqual(self.flush(), [44])

    def test_loop_budget_and_dedup(self):
        self.add(21, 41)
        self.add(21, 42)
        self.add(22, 51)
        self.add(22, 52, limit=0)
        self.add(22, 53, limit=2)
        self.add(22, 54, mode="chat")
        human = self.say(25, "hi")
        self.say(42, "normal bot message")
        self.assertFalse(self.flush())
        first = self.say(42, "@fixture_41 @fixture_51 @fixture_52 @fixture_53")
        self.assertEqual(self.flush(), [41, 51, 53])
        for relay in self.bots.values():
            relay.input(human)
            relay.input(first)
        self.assertFalse(self.flush())
        self.say(41, "@fixture_51 @fixture_53")
        self.assertEqual(self.flush(), [53])
        self.say(51, "@fixture_41 @fixture_53")
        self.assertFalse(self.flush())
        self.say(25, "new human message")
        self.say(51, "reply", reply_to_message=message("", who=41, bot=True))
        self.assertEqual(self.flush(), [41])
        rows = self.web(54, "tg_read")["messages"]
        self.assertEqual(len(rows), 7)
        self.assertTrue(rows[1]["speaker"].startswith("bot-"))
        self.assertEqual(rows[1]["speaker"], rows[2]["speaker"])
        self.assertNotEqual(rows[1]["speaker"], rows[3]["speaker"])
        self.assertEqual(self.web(52, "tg_status")["error"], "disabled")

    def test_start_inputs(self):
        files = []
        for uid in (41, 42, 43, 44):
            path = self.root / f"{uid}.env"
            path.write_text(
                f"MODE=frontend\nOWNER_ID=21\nFRONTEND_BOT_TOKEN={uid}:fixture\n"
                f"BRIDGE_STATE={self.root / str(uid)}\nFRONTEND_TOKEN=test\n"
                "FRONTEND_URL=http://127.0.0.1:3000/reply\n"
                f'FRONTEND_FIELDS_JSON={{"profile":"test{uid}"}}\n'
                "FRONTEND_PARAGRAPH_MARKER=[PARA]\n"
            )
            files.append(path)
        configs = start.settings(files)
        self.assertEqual(len(configs), 4)
        self.assertEqual({c["OWNER_ID"] for c in configs}, {"21"})
        with self.assertRaises(ValueError):
            start.settings([*files, files[0]])
        with (
            patch("bridge.start.subprocess.Popen") as launch,
            patch("bridge.start.signal.signal"),
            patch("bridge.start.sys.stderr"),
        ):
            launch.return_value.poll.return_value = 0
            launch.return_value.returncode = 0
            self.assertEqual(start.main(files), 0)
            self.assertEqual(launch.call_count, len(files))
            for cfg, call in zip(configs, launch.call_args_list):
                for key in (
                    "FRONTEND_BOT_TOKEN",
                    "FRONTEND_FIELDS_JSON",
                    "FRONTEND_PARAGRAPH_MARKER",
                ):
                    self.assertEqual(call.kwargs["env"][key], cfg[key])
                    self.assertNotIn(cfg[key], str(call.args))

    def test_bad_settings_launch_no_processes(self):
        good = self.root / "good.env"
        bad = self.root / "bad.env"
        for uid, path in enumerate((good, bad), 1):
            path.write_text(
                f"MODE=frontend\nOWNER_ID=21\nFRONTEND_BOT_TOKEN={uid}:fixture\n"
                f"BRIDGE_STATE={self.root / str(uid)}\nFRONTEND_TOKEN=test\n"
                "FRONTEND_URL=https://frontend.example.invalid/reply\n"
            )
        with bad.open("a") as stream:
            stream.write('FRONTEND_FIELDS_JSON={"message":"must not appear"}\n')
        with patch("bridge.start.subprocess.Popen") as launch:
            with self.assertRaises(SystemExit) as exc:
                start.main([good, bad])
            self.assertIn("FRONTEND_FIELDS_JSON in config 2", str(exc.exception))
            self.assertNotIn("must not appear", str(exc.exception))
            launch.assert_not_called()

    def test_standalone_entrypoints(self):
        for uid, mode in ((41, "chat"), (42, "frontend")):
            api = self.tg.bot(uid)
            env = {
                "OWNER_ID": "21",
                "MODE": mode,
                "BRIDGE_STATE": str(self.root / str(uid)),
                f"{mode.upper()}_BOT_TOKEN": "fixture",
            }
            if mode == "frontend":
                env.update(
                    FRONTEND_URL="http://127.0.0.1:3000/reply",
                    FRONTEND_TOKEN="test",
                )
            with (
                patch.dict(os.environ, env, clear=True),
                patch("bridge.store.Bot", return_value=api),
                patch("bridge.store.os.umask"),
                patch("bridge.store.gateway_socket") as gateway,
                patch("bridge.store.threading.Thread.start"),
                patch.object(Relay, "poll", autospec=True) as poll,
            ):
                store.main()
                poll.assert_called_once()
                relay = poll.call_args.args[0]
                relay.input(message("/bind@" + api.username, who=21))
                relay.input(message("clear sky tonight", mid=2, who=24))
                self.assertEqual(bool(relay.call(op="pull")), mode == "frontend")
                self.assertEqual(gateway.call_count, int(mode == "chat"))

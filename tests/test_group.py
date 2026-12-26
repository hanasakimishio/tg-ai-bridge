import json
import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from bridge.frontend import request_body
from bridge.relay import Relay
from bridge.store import Config, Mailbox
from tests.fakes import BIND, CHAT, FRONTEND, GROUP, OFF, OWNER, FakeTelegram, message


class TestMailbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tg = FakeTelegram()
        self.cfg = Config(Path(tmp.name), OWNER, FRONTEND, excluded=-55)
        self.store = Mailbox(self.cfg, self.tg.bot(CHAT))
        self.turns = []
        self.relay = Relay(OWNER, self.tg.bot(FRONTEND), self.turn, excluded=-55)
        link = patch("bridge.relay.rpc", lambda **kw: self.store.peer(kw))
        link.start()
        self.addCleanup(link.stop)

    def turn(self, history):
        self.turns.append(history)
        return "前端回复"

    def web(self, action, **kw):
        return self.store.web({"op": "group", "action": action, "limit": 10, **kw})

    def pull(self):
        return self.relay.call(op="pull")

    def bind(self):
        self.relay.input(message(BIND))
        self.assertFalse(self.pull())
        return self.web("tg_status")["room"]

    def test_boundaries(self):
        self.relay.input(message(BIND, who=500))
        self.relay.input(message(BIND, group=-55))
        self.relay.input(message(BIND, sender_chat={"id": 91}))
        self.relay.input(message(BIND, chat={"id": OWNER, "type": "private"}))
        self.assertFalse(self.tg.sent)
        room = self.bind()
        for packet in (
            message("guest", who=42, sender_chat={"id": -4}),
            message("bot", who=CHAT),
            message("echo", who=FRONTEND),
            message("other", group=-99),
            message("topic", is_topic_message=True),
            message("/other"),
        ):
            self.relay.input(packet)
        self.assertFalse(self.web("tg_read")["messages"])
        self.relay.input(message("@demo_chat_bot，先说", mid=2))
        self.assertEqual(self.pull()["reply_to"], 2)
        self.assertFalse(self.pull())
        self.relay.input(message(OFF))
        self.assertNotEqual(self.bind(), room)
        self.assertEqual(
            self.web("tg_send", room=room, request_id=str(uuid.uuid4()), message="no")[
                "error"
            ],
            "stale_room",
        )
        self.assertFalse(self.web("tg_read")["messages"])

    def test_paired_unaddressed_chat_then_external_bot_can_pass(self):
        room = self.bind()
        args = {"room": room, "request_id": str(uuid.uuid4()), "message": "有流星！"}
        self.assertEqual(self.web("tg_send", **args)["status"], "sent")
        self.assertTrue(self.web("tg_send", **args)["repeated"])
        self.relay.respond(self.pull())
        self.assertFalse(hasattr(self.tg.sent[-1], "reply_parameters"))
        self.assertFalse(self.pull())
        self.relay.input(message("好像看到了", mid=4, who=61, bot=True))
        job = self.pull()
        self.assertTrue(job["history"][-1]["speaker"].startswith("bot-"))
        self.relay.turn = lambda history: "[NO_REPLY]"
        before = len(self.tg.sent)
        self.relay.respond(job)
        self.relay.input(message("@demo_front_bot 在吗", mid=5))
        self.relay.respond(self.pull())
        self.assertEqual(len(self.tg.sent), before)
        self.assertFalse(self.pull())
        page = self.web("tg_read", mode="recent")
        self.assertIn("无需 @", page["participation"])
        self.assertIn("跳过", page["participation"])
        self.assertEqual(len(page["messages"]), 4)
        self.assertEqual(self.web("tg_status")["unread"], 3)

    def test_external_bot_silence_is_bounded_until_a_new_human_message(self):
        self.bind()
        self.relay.turn = lambda history: ""
        human = message("sky", mid=2, who=90)
        self.relay.input(human)
        self.relay.respond(self.pull())
        for mid in (3, 4, 5):
            self.relay.input(message("same", mid=mid, who=61, bot=True))
            job = self.pull()
            self.assertEqual(job["reply_to"], mid)
            self.relay.respond(job)
        self.relay.input(human)  # A duplicate cannot reset the counter.
        self.store = Mailbox(self.cfg, self.tg.bot(CHAT))
        self.relay.input(message("pause", mid=6, who=61, bot=True))
        self.assertFalse(self.pull())
        self.assertEqual(self.web("tg_read")["messages"][-1]["text"], "pause")
        self.relay.input(message("again", mid=7, who=90))
        self.relay.respond(self.pull())
        self.relay.input(message("back", mid=8, who=61, bot=True))
        self.assertEqual(self.pull()["reply_to"], 8)
        self.assertEqual(len(self.tg.sent), 1)

    def test_paired_mention_mode_is_explicit(self):
        self.relay.policy = "mention"
        room = self.bind()
        for text in ["hello", "@demo_other_bot hello", "@demo_front_bot hello"]:
            args = {"room": room, "request_id": str(uuid.uuid4()), "message": text}
            self.assertEqual(self.web("tg_send", **args)["status"], "sent")
            self.assertEqual(bool(self.pull()), text.startswith("@demo_front_bot"))
        self.relay.policy = "conversation"
        self.assertFalse(self.pull())
        self.web("tg_send", room=room, request_id=str(uuid.uuid4()), message="new")
        self.assertEqual(self.pull()["history"][-1]["body"], "new")

    def test_mixed_group_continuity(self):
        room = self.bind()
        self.relay.input(message("one", mid=2, who=91))
        self.relay.input(message("two", mid=3, who=92))
        self.relay.input(message("ai", mid=4, who=93, bot=True))
        self.relay.input(message("more", mid=5, who=91))
        self.relay.input(message(OFF, mid=6, who=91))
        self.relay.input(message(OFF, mid=7, who=OWNER, bot=True))
        self.relay.input(message(OFF, mid=8, forward_origin={"type": "user"}))
        for service in ("new_chat_members", "left_chat_member"):
            self.relay.update({"message": message("", **{service: {"id": 91}})})
        self.relay.update({"chat_member": {"chat": {"id": GROUP}}})
        self.relay.update({"my_chat_member": {"chat": {"id": GROUP}}})
        self.assertEqual(self.web("tg_status")["room"], room)
        rows = self.web("tg_read")["messages"]
        self.assertEqual([r["text"] for r in rows], ["one", "two", "ai", "more"])
        a, b, c, d = (r["speaker"] for r in rows)
        self.assertEqual(a, d)
        self.assertNotEqual(a, b)
        self.assertRegex(a, r"^human-[a-f0-9]{12}$")
        self.assertRegex(c, r"^bot-[a-f0-9]{12}$")
        self.store = Mailbox(self.cfg, self.tg.bot(CHAT))
        self.relay.input(message("again", mid=9, who=91))
        self.assertEqual(self.web("tg_read")["messages"][0]["speaker"], a)
        self.relay.respond(self.pull())
        self.assertEqual(self.turns[-1][-1]["speaker"], a)
        self.assertEqual(
            self.web(
                "tg_send",
                room=room,
                request_id=str(uuid.uuid4()),
                message="yes",
            )["status"],
            "sent",
        )
        self.assertEqual(set(self.tg.calls) - {"sendChatAction", "sendMessage"}, set())
        self.relay.input(message(OFF))
        self.bind()
        self.relay.input(message("back", mid=10, who=91))
        self.assertNotEqual(self.web("tg_read")["messages"][0]["speaker"], a)

    def test_no_roster_or_size_cap(self):
        room = self.bind()
        for i in range(120):
            self.relay.input(message("in", mid=i + 2, who=i + 200, bot=(i % 2 == 0)))
        labels = set()
        while self.web("tg_status")["unread"]:
            page = self.web("tg_read", limit=20)
            self.assertEqual(page["room"], room)
            labels.update(r["speaker"] for r in page["messages"])
        self.assertEqual(len(labels), 120)
        self.assertEqual(self.tg.calls, ["sendMessage"])

    def test_wait_stops_on_rebind(self):
        self.bind()

        def switch_room(_delay):
            self.relay.input(message(OFF))
            self.bind()
            self.relay.input(message("new room"))

        with patch("bridge.store.time.sleep", switch_room):
            self.assertEqual(self.web("tg_wait", wait_seconds=1)["error"], "stale_room")
        self.assertEqual(self.web("tg_read")["messages"][0]["text"], "new room")

    def test_dialogue(self):
        room = self.bind()
        self.relay.input(message("大家好", mid=2))
        self.relay.input(message("大家好", mid=2))
        self.relay.respond(self.pull())
        self.assertEqual(
            [m["speaker"] for m in self.web("tg_read")["messages"]],
            ["owner", "frontend"],
        )
        self.assertFalse(self.pull())
        args = {
            "room": room,
            "message": "@demo_front_bot 接着说",
            "request_id": str(uuid.uuid4()),
        }
        self.assertEqual(
            self.web("tg_send", **args, reply_to=2)["error"], "invalid_reply"
        )
        self.assertEqual(self.web("tg_send", **args)["status"], "sent")
        self.assertFalse(hasattr(self.tg.sent[-1], "reply_parameters"))
        self.assertTrue(self.web("tg_send", **args)["repeated"])
        receipt = self.web("tg_status", request_id=args["request_id"])["receipt"]
        self.assertEqual(receipt["status"], "sent")
        self.relay.respond(self.pull())
        self.assertFalse(self.pull())
        self.assertEqual(
            self.turns[-1][-1], {"speaker": "chat", "body": args["message"]}
        )
        self.assertEqual(len(self.web("tg_read", mode="recent")["messages"]), 4)
        self.assertEqual(self.web("tg_status")["unread"], 1)
        self.store = Mailbox(self.cfg, self.tg.bot(CHAT))
        self.assertEqual(self.web("tg_read")["messages"][0]["text"], "前端回复")
        self.assertTrue(self.web("tg_wait", wait_seconds=1)["timed_out"])
        timer = threading.Timer(0.1, self.relay.input, args=[message("later", mid=3)])
        timer.start()
        self.assertEqual(
            self.web("tg_wait", wait_seconds=2)["messages"][0]["text"], "later"
        )
        timer.join()
        self.assertFalse(self.web("tg_read")["messages"])

    def test_paired_supergroup_uses_the_shared_reply_number(self):
        group = -1_000_000_000_033
        self.tg.chats = (group,)
        dest = {"type": "supergroup", "id": group}
        self.relay.input(message(BIND, chat=dest))
        self.relay.input(message("hi", mid=4, chat=dest))
        page = self.web("tg_read")
        self.assertTrue(page["messages"][0]["can_reply"])
        sent = self.web(
            "tg_send",
            room=page["room"],
            request_id=str(uuid.uuid4()),
            message="yes",
            reply_to=4,
        )
        self.assertEqual(sent["status"], "sent")
        self.assertEqual(self.tg.sent[-1].reply_parameters, {"message_id": 4})

    def test_paired_collision_survives_duplicate_and_restart(self):
        room = self.bind()
        # The binding reply was 101. The chat bot's next send will be 102.
        self.relay.input(message("listener", mid=102))
        args = dict(room=room, request_id=str(uuid.uuid4()), message="chat")
        sent = self.web("tg_send", **args)
        self.assertNotEqual(sent["message_id"], 102)
        self.store = Mailbox(self.cfg, self.tg.bot(CHAT))
        self.relay.input(message("listener", mid=102))
        self.relay.input(message("next", mid=sent["message_id"]))
        self.assertEqual(self.pull()["reply_to"], sent["message_id"])
        rows = self.web("tg_read", mode="recent")["messages"]
        self.assertEqual([m["text"] for m in rows], ["listener", "chat", "next"])
        self.assertEqual([m["can_reply"] for m in rows], [False, True, False])
        self.assertEqual(len({m["message_id"] for m in rows}), 3)
        self.assertEqual(self.web("tg_send", **args)["message_id"], sent["message_id"])
        self.web(
            "tg_send",
            room=room,
            request_id=str(uuid.uuid4()),
            message="follow-up",
            reply_to=sent["message_id"],
        )
        self.assertEqual(self.tg.sent[-1].reply_parameters, {"message_id": 102})

    def test_quiet_and_rebinding_during_turn(self):
        self.bind()
        self.relay.input(message("first"))
        self.relay.turn = lambda history: "[NO_REPLY]"
        self.relay.respond(self.pull())
        self.assertEqual(len(self.tg.sent), 1)
        self.relay.input(message("second", mid=2))
        job = self.pull()
        self.relay.input(message(OFF))
        self.bind()
        self.relay.turn = self.turn
        self.relay.respond(job)
        self.assertFalse(self.web("tg_read")["messages"])
        self.assertFalse(any(x.text == "前端回复" for x in self.tg.sent))

    def test_unread_recent_and_history(self):
        self.bind()
        for i in range(1, 23):
            self.relay.input(message(str(i), mid=i))
        page = self.web("tg_read", limit=2, mode="recent")
        self.assertEqual([r["text"] for r in page["messages"]], ["21", "22"])
        self.assertTrue(page["has_more"])
        self.assertEqual(self.web("tg_status")["unread"], 22)
        self.assertEqual(self.web("tg_read", limit=1)["messages"][0]["text"], "1")
        history = self.pull()["history"]
        self.assertEqual(len(history), 18)
        self.assertEqual(history[0]["body"], "5")
        self.assertNotIn("chat_id", json.dumps(request_body(history)))

    def test_uncertain_and_conflict(self):
        args = {"room": self.bind(), "message": "once", "request_id": str(uuid.uuid4())}
        self.tg.timeout = True
        self.assertEqual(self.web("tg_send", **args)["status"], "uncertain")
        self.assertTrue(self.web("tg_send", **args)["repeated"])
        args["message"] = "other"
        self.assertEqual(self.web("tg_send", **args)["error"], "request_conflict")
        self.assertEqual(len(self.tg.sent), 2)
        with self.store.db() as db:
            db.execute("UPDATE receipts SET status='sending'")
        self.store = Mailbox(self.cfg, self.tg.bot(CHAT))
        self.assertEqual(
            self.web("tg_status", request_id=args["request_id"])["receipt"]["status"],
            "uncertain",
        )

    def test_send_guards_and_concurrency(self):
        args = {"room": self.bind(), "message": "once", "request_id": str(uuid.uuid4())}
        self.assertEqual(
            self.web("tg_send", **args, reply_to=888)["error"], "invalid_reply"
        )
        self.store.last_peer = 0
        self.assertEqual(self.web("tg_send", **args)["error"], "listener_offline")
        self.pull()
        with ThreadPoolExecutor(max_workers=5) as pool:
            receipts = list(pool.map(lambda _: self.web("tg_send", **args), range(5)))
        self.assertEqual(sum(bool(r.get("repeated")) for r in receipts), 4)
        self.assertEqual(sum(s.text == "once" for s in self.tg.sent), 1)

    def test_store_identity(self):
        self.bind()
        with self.assertRaises(ValueError):
            Mailbox(Config(self.cfg.state, 34, FRONTEND), self.tg.bot(CHAT))
        self.assertEqual(
            self.store.peer({"op": "pull", "peer": 44})["status"], "denied"
        )
        self.assertEqual(
            self.store.peer(
                {"op": "unbind", "chat": GROUP, "peer": FRONTEND, "owner": 44}
            )["status"],
            "denied",
        )
        self.assertTrue(self.web("tg_status")["bound"])

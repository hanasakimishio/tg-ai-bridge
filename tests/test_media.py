"""Synthetic media only. No network or external bot credentials."""

import base64
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bridge.common import Bot, NoRedirect
from bridge.frontend import request_body
from bridge.relay import Relay
from bridge.store import Mailbox, Config
from tests.fakes import CHAT, OWNER, FakeTelegram, message


class TestMedia(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Config(Path(tmp.name), OWNER, CHAT, mode="chat")
        self.bot = FakeTelegram().bot(CHAT)
        self.box = Mailbox(self.cfg, self.bot)
        self.relay = Relay(OWNER, self.bot, None, local=self.box.peer)

    def bind(self):
        self.relay.input(message("/bind@" + self.bot.username))

    def read(self, mode="unread"):
        return self.box.web(dict(op="group", action="tg_read", mode=mode, limit=20))

    def test_bot_download_uses_local_identity_and_telegram_path(self):
        bot = Bot.__new__(Bot)
        bot._files = "https://example.invalid/files/"
        with (
            patch.object(Bot, "__call__") as api,
            patch("bridge.common.urllib.request.build_opener") as opener,
        ):
            api.return_value = {"file_path": "photos/sample.jpg"}
            opener.return_value.open.return_value = io.BytesIO(b"sample")
            self.assertEqual(bot.download("local"), b"sample")
            api.assert_called_once_with("getFile", {"file_id": "local"})
            self.assertIsInstance(opener.call_args.args[0], NoRedirect)
            opener.return_value.open.assert_called_once_with(
                bot._files + "photos/sample.jpg", timeout=15
            )
            for info in [
                {"file_path": "https://example.invalid/other"},
                {"file_path": "photos/x", "file_size": 21 * 1024 * 1024},
            ]:
                api.return_value = info
                with self.assertRaises(ValueError):
                    bot.download("other")
            self.assertEqual(opener.call_count, 1)

    def test_binding_before_download_and_caption_on_failure(self):
        self.bot.download = Mock(side_effect=ValueError("private file path"))
        msg = message("", mid=31, caption="view", sticker={"file_id": "x"})
        self.relay.input(msg)
        self.bind()
        self.relay.input({**msg, "is_topic_message": True})
        self.relay.input(message("quote", mid=32, reply_to_message=msg))
        self.bot.download.assert_not_called()
        self.relay.input(msg)
        rows = self.read()["messages"]
        self.assertNotIn("image", rows[0])
        self.assertEqual(rows[1]["text"], "view（贴纸，预览不可用）")
        self.assertNotIn("private file path", repr(rows))
        with patch("bridge.media.importlib.util.find_spec", return_value=None):
            self.bot.download.reset_mock()
            self.relay.input(message("", mid=33, sticker={"file_id": "x"}))
            self.bot.download.assert_not_called()
            self.assertIn("贴纸", self.read()["messages"][0]["text"])

    def test_pages_advance_only_for_returned_rows(self):
        self.bind()
        image = {"data": "x" * (190 * 1024), "kind": "photo", "mimeType": "image/jpeg"}
        with patch("bridge.relay.incoming", return_value=("caption", image)):
            for i in range(10):
                self.relay.input(message("", mid=i + 20))
        self.assertEqual(
            [r["message_id"] for r in self.read("recent")["messages"]],
            list(range(25, 30)),
        )
        first = self.read()
        self.assertTrue(first["has_more"])
        self.assertEqual(len(first["messages"]), 5)
        box = Mailbox(self.cfg, self.bot)
        last = box.web(dict(op="group", action="tg_wait", limit=20, wait_seconds=1))
        self.assertFalse(last["has_more"])
        self.assertEqual(
            [r["message_id"] for r in first["messages"] + last["messages"]],
            list(range(20, 30)),
        )
        self.relay.input(message("/unbind@" + self.bot.username))
        with box.db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM events").fetchone())

    def test_legacy_event_migration(self):
        with self.box.db() as db:
            db.executescript("""
            DROP TABLE events;
            CREATE TABLE events(seq INTEGER PRIMARY KEY,mid INTEGER UNIQUE,
               speaker TEXT,body TEXT,received INTEGER,ask INTEGER);
            INSERT INTO events VALUES(7,20,'owner','before',1,0);
            INSERT INTO events VALUES(9,25,'owner','last',0,1);
            PRAGMA user_version=0;
            """)
        box = Mailbox(self.cfg, self.bot)
        with box.db() as db:
            self.assertEqual(
                [
                    tuple(r)
                    for r in db.execute(
                        "SELECT seq,mid,tg_mid,received,ask,image FROM events ORDER BY seq"
                    )
                ],
                [(7, 20, 20, 1, 0, None), (9, 25, 25, 0, 1, None)],
            )

    @unittest.skipUnless(
        importlib.util.find_spec("PIL"), "install requirements.txt for images"
    )
    def test_album_transparency_and_motion_previews(self):
        from PIL import Image

        self.bind()
        self.relay.input(
            message(
                "",
                mid=2,
                media_group_id="album",
                caption="one",
                photo=[
                    dict(file_id="small", width=1, height=1),
                    dict(file_id="sample-photo", width=1280, height=960),
                ],
            )
        )
        self.relay.input(
            message(
                "",
                mid=3,
                media_group_id="album",
                document=dict(file_id="sample-sticker", mime_type="image/webp"),
            )
        )
        thumb = {"file_id": "sample-sticker"}
        for i, flag in enumerate(["is_video", "is_animated"], start=4):
            self.relay.input(
                message(
                    "",
                    mid=i,
                    sticker={flag: True, "file_id": "ignored", "thumbnail": thumb},
                )
            )
        self.relay.input(
            message("", mid=6, animation={"file_id": "movie", "thumbnail": thumb})
        )
        rows = self.read()["messages"]
        self.assertEqual(
            [r["image"]["kind"] for r in rows],
            ["photo", "photo", "sticker", "sticker", "animation"],
        )
        self.assertEqual(rows[0]["text"], "one")
        for r in rows[1:]:
            with Image.open(io.BytesIO(base64.b64decode(r["image"]["data"]))) as im:
                self.assertEqual((im.format, im.getpixel((0, 0))[3]), ("PNG", 113))
        history = [
            dict(speaker="owner", body=r["text"], image=r["image"]) for r in rows
        ]
        private = request_body(history, direct=True, target="main")
        self.assertEqual(len(private["attachments"]), 1)
        self.assertEqual(private["attachments"][0]["data"], rows[-1]["image"]["data"])
        self.assertNotIn(rows[0]["image"]["data"], repr(private))

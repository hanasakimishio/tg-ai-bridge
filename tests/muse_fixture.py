"""In-memory Telegram updates and an isolated, real Unix socket for HTTP tests."""

import importlib.util
import os
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from bridge.muse import Muse
from bridge.store import Config, Mailbox, server
from tests.fakes import CHAT, GROUP, OWNER, FakeTelegram, message
from tests.fixture import emit, listen
from tests.test_dm import dm


def run():
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        path = tmp / "m.sock"
        bot = FakeTelegram((OWNER, GROUP)).bot(CHAT)
        scopes = sys.argv[1:] or ["dm", "group"]
        service = Muse(
            {
                s: Mailbox(Config(tmp, OWNER, CHAT, mode="muse", scope=s), bot)
                for s in scopes
            }
        )

        def feed(item):
            for listener in service.listeners:
                listener.update({"message": item})

        for listener in service.listeners:
            listener.call(op="pull")
        feed(message("/bind@" + bot.username))
        uid = os.getuid() + 1
        stack.enter_context(patch("bridge.store.peer_uid", return_value=uid))
        listen(stack, server(service, path, uid))
        emit({"socket": str(path)})
        for index, line in enumerate(sys.stdin, start=2):
            command = line.strip()
            if command == "end":
                return
            if command == "messages":
                feed(dm("one", mid=index))
                feed(message("two", mid=index))
            elif command == "media":
                feed(
                    dm(
                        "",
                        mid=index,
                        caption="sample",
                        photo=[dict(width=1280, height=960, file_id="sample-photo")],
                    )
                )
                feed(message("", mid=index, sticker={"file_id": "sample-sticker"}))
            else:
                feed(dm(command, mid=index))
            emit({"ok": True, "images": bool(importlib.util.find_spec("PIL"))})


if __name__ == "__main__":
    run()

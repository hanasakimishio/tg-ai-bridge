"""Every ID is synthetic. Neither bot makes network requests."""

from types import SimpleNamespace

OWNER, CHAT, FRONTEND, GROUP = 23, 11, 12, -33
BIND, OFF = "/bind@demo_front_bot", "/unbind@demo_front_bot"


def message(text, mid=1, who=OWNER, group=GROUP, bot=None, **extra):
    return {
        "from": {"id": who, "is_bot": who in (CHAT, FRONTEND) if bot is None else bot},
        "chat": {"id": group, "type": "group"},
        "text": text,
        "message_id": mid,
        **extra,
    }


class FakeTelegram:
    def __init__(self, chats=(GROUP,)):
        self.chats = chats
        self.sent = []
        self.calls = []
        self.names = {CHAT: "demo_chat_bot", FRONTEND: "demo_front_bot"}
        self.timeout = False

    def bot(self, uid):
        def api(op, data, timeout=15):
            if data["chat_id"] not in self.chats:
                raise AssertionError("Unexpected group")
            self.calls.append(op)
            if op == "sendChatAction":
                return True
            if op != "sendMessage":
                raise AssertionError(op)
            self.sent.append(SimpleNamespace(sender=uid, **data))
            if self.timeout:
                raise TimeoutError()
            return {"message_id": 100 + len(self.sent), "text": data["text"]}

        api.id, api.username = uid, self.names.get(uid, f"fixture_{uid}")
        return api

import io
import json
import os
import unittest
from email.message import Message
from unittest.mock import patch

from bridge.common import post
from bridge.frontend import Frontend, clean, private_options, read_sse, request_body
from bridge.relay import Relay
from tests.fakes import FRONTEND, OWNER, FakeTelegram


def events(*frames):
    return io.BytesIO(
        "".join(
            f"event: {kind}\ndata: {json.dumps(data)}\n\n" for kind, data in frames
        ).encode()
    )


class TestFrontend(unittest.TestCase):
    def test_public_text_only(self):
        stream = events(
            ("init", {"metadata": "ignored"}),
            ("thinking", {"text": "not public"}),
            ("text", {"text": "早"}),
            ("text", {"text": "安"}),
            ("done", {}),
        )
        self.assertEqual(read_sse(stream), "早安")
        self.assertEqual(read_sse(events(("text", {"text": "partial"}))), "")
        self.assertEqual(
            read_sse(
                events(("text", {"text": "draft"}), ("done", {"result": "final"}))
            ),
            "final",
        )
        for kind in ("error", "tool_use", "tool_result", "cancel", "unknown"):
            self.assertFalse(
                read_sse(events((kind, {}), ("done", {"result": "unsafe"})))
            )
        for text in (
            "[NO_REPLY]",
            "<thinking>hidden</thinking>",
            "[NOTE: test",
            "server error: bad",
        ):
            self.assertFalse(clean(text))

    def test_no_private_context(self):
        body = request_body([{"speaker": "owner", "body": "hi", "id": "private-data"}])
        self.assertEqual(set(body), {"message"})
        self.assertNotIn("private-data", body["message"])
        self.assertEqual(
            json.loads(body["message"].split("\n")[-1]),
            [{"speaker": "owner", "body": "hi"}],
        )

    def test_per_bot_json_and_sse(self):
        config = {
            "FRONTEND_URL": "https://frontend.example.invalid/reply",
            "FRONTEND_TOKEN": "fixture",
        }
        with patch.dict(os.environ, config, clear=True):
            plain = Frontend()
            os.environ.update(
                FRONTEND_FIELDS_JSON='{"channel":"group","profile":"demo"}',
                FRONTEND_PARAGRAPH_MARKER="[PARA]",
            )
            custom = Frontend()
        lines = "甲[PARA]乙"
        history = [{"speaker": "owner", "body": "hello"}]
        for kind in ("application/json", "text/event-stream"):
            for adapter in (custom, plain):
                if kind == "application/json":
                    response = io.BytesIO(json.dumps({"text": lines}).encode())
                else:
                    response = events(
                        ("text", {"text": "甲[PA"}),
                        ("text", {"text": "RA]乙"}),
                        ("done", {}),
                    )
                response.headers = Message()
                response.headers["Content-Type"] = kind
                with patch("bridge.frontend.post", return_value=response) as send:
                    result = adapter(history)
                expected = request_body(history)
                if adapter is custom:
                    expected.update(channel="group", profile="demo")
                    self.assertEqual(result, "甲\n\n乙")
                else:
                    self.assertEqual(result, "")
                self.assertEqual(send.call_args.args, (config["FRONTEND_URL"], expected))
                self.assertEqual(send.call_args.kwargs["token"], "fixture")

    def test_invalid_private_fields(self):
        self.assertEqual(private_options({}), ({}, ""))
        self.assertEqual(private_options({"FRONTEND_FIELDS_JSON": "  "}), ({}, ""))
        for raw in (
            "not-json",
            "[]",
            '{"channel":null}',
            '{"channel":{"x":"y"}}',
            '{"channel":"group","channel":"other"}',
            '{"message":"override"}',
            '{"history":"private"}',
            '{"sessionId":"private"}',
            '{"api-key":"secret"}',
            '{"profile":"line\\nbreak"}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError) as caught:
                private_options({"FRONTEND_FIELDS_JSON": raw})
            self.assertEqual(str(caught.exception), "Check FRONTEND_FIELDS_JSON")
        for marker in ("x", "[NO_REPLY]", "[BAD]extra", "[BAD]\n[TAG]"):
            with self.assertRaises(ValueError):
                private_options({"FRONTEND_PARAGRAPH_MARKER": marker})

    def test_paragraph_marker_filters(self):
        self.assertEqual(clean("one\n\ntwo"), "one\n\ntwo")
        for text in ("[NO_REPLY]", "[PARA][HIDDEN]", "draft[PARA]<tool>"):
            self.assertFalse(clean(text, "[PARA]"))
        interrupted = events(
            ("text", {"text": "draft"}), ("cancel", {}), ("done", {})
        )
        self.assertEqual(read_sse(interrupted, "[PARA]"), "")

    def test_reject_insecure_frontend_url(self):
        for url in (
            "http://frontend.example.invalid",
            "https://example.invalid/?token=test",
            "file:///example",
            "https://demo@example.invalid",
        ):
            with self.assertRaises(ValueError):
                post(url, {}, timeout=1)

    def test_existing_webhook(self):
        def api(method, args):
            self.assertEqual(method, "getWebhookInfo")
            return {"url": "https://example.invalid"}

        with self.assertRaises(RuntimeError):
            Relay(OWNER, api, None).poll()

    def test_relay_polling(self):
        api = FakeTelegram().bot(FRONTEND)
        relay = Relay(OWNER, api, None)
        calls = []

        def poller(method, body, timeout=10):
            if method == "getWebhookInfo":
                return {}
            self.assertEqual(method, "getUpdates")
            self.assertEqual(body["allowed_updates"], ["message"])
            calls.append(body["offset"])
            if len(calls) == 1:
                return [{"update_id": 1, "message": {"chat": {"type": "private"}}}]
            raise KeyboardInterrupt()

        relay.bot = poller
        with (
            patch("bridge.relay.threading.Thread.start"),
            self.assertRaises(KeyboardInterrupt),
        ):
            relay.poll()
        self.assertEqual(calls, [0, 2])
        self.assertTrue(relay.connected())

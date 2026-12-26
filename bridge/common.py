"""Small shared HTTP adapters. No request bodies, URLs or tokens in diagnostics."""

import json
import os
import re
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


def required(key):
    value = os.environ.get(key, "").strip()
    if not value:
        raise ValueError("Missing " + key)
    return value


def socket_path():
    path = Path(required("BRIDGE_SOCKET"))
    if not path.is_absolute():
        raise ValueError("Use an absolute BRIDGE_SOCKET")
    return path


def owner_and_exclusion():
    owner = int(required("OWNER_ID"))
    excluded = int(os.environ.get("EXCLUDED_GROUP_ID") or 0)
    if owner <= 0 or excluded > 0:
        raise ValueError("Invalid OWNER_ID or EXCLUDED_GROUP_ID")
    return owner, excluded


def scopes(env):
    value = env.get("BRIDGE_SCOPE", "group")
    if value == "both":
        return ("group", "dm")
    if value not in ("group", "dm"):
        raise ValueError("BRIDGE_SCOPE must be group, dm or both")
    return (value,)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(url, body, timeout, token=None):
    target = urlsplit(url)
    local = target.scheme == "http" and target.hostname in ("127.0.0.1", "::1")
    if (
        not target.hostname
        or target.username
        or target.password
        or target.query
        or target.fragment
        or not (local or target.scheme == "https")
    ):
        raise ValueError("Expected HTTPS or a loopback URL")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(
        url, json.dumps(body, ensure_ascii=False).encode(), headers, method="POST"
    )
    handlers = [NoRedirect()]
    if local:
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    return opener.open(request, timeout=timeout)


class Bot:
    def __init__(self, token):
        if not re.fullmatch(r"[1-9]\d*:[A-Za-z0-9_-]+", token):
            raise ValueError("Invalid bot configuration")
        self._base = "https://api.telegram.org/bot" + token + "/"
        self._files = "https://api.telegram.org/file/bot" + token + "/"
        me = self("getMe", {}, timeout=10)
        self.id, self.username = me["id"], me["username"]
        if not me["is_bot"] or not re.fullmatch(r"[A-Za-z0-9_]+", self.username):
            raise ValueError("Invalid bot identity")

    def __call__(self, method, body, timeout=15):
        with post(self._base + method, body, timeout) as response:
            payload = json.load(response)
        if not payload.get("ok"):
            raise RuntimeError("Telegram request failed")
        return payload["result"]

    def download(self, file_id):
        info = self("getFile", {"file_id": file_id})
        path = info["file_path"]
        limit = 20 * 1024 * 1024
        if not re.fullmatch(r"[A-Za-z0-9_./-]+", path) or ".." in path.split("/"):
            raise ValueError("Invalid Telegram file path")
        if info.get("file_size", 0) > limit:
            raise ValueError("Image too large")
        opener = urllib.request.build_opener(NoRedirect())
        with opener.open(self._files + path, timeout=15) as response:
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Image too large")
        return raw


def mentions(text):
    """Return explicit handles, never look up people or bots in a group."""
    return {
        m.casefold() for m in re.findall(r"(?<![a-zA-Z0-9_])[@＠]([a-zA-Z0-9_]+)", text)
    }

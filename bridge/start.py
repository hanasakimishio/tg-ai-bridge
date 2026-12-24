"""Launch independent bots owned by the same operator, one private env file per bot."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .common import scopes
from .frontend import dm_options, private_options

COMMON = {"BRIDGE_SCOPE", "OWNER_ID", "BRIDGE_STATE", "MODE", "EXCLUDED_GROUP_ID"}
SOCKET = {"BRIDGE_SOCKET", "GATEWAY_USER"}
FRONTEND = {"FRONTEND_URL", "FRONTEND_TOKEN"}
DM = {"DM_FRONTEND_URL", "DM_FRONTEND_TOKEN"}
POLICY = {"REPLY_MODE", "BOT_REPLY_LIMIT"}
FRONTEND_OPTIONS = {"FRONTEND_FIELDS_JSON", "FRONTEND_PARAGRAPH_MARKER"}


def settings(files):
    configs = []
    states, sockets, bot_ids = set(), set(), set()
    for index, path in enumerate(files, start=1):
        cfg = {}
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, separator, value = line.partition("=")
            key = key.strip()
            if not separator or key in cfg:
                raise ValueError(f"Invalid syntax in config {index}")
            cfg[key] = value.strip()
        role = cfg.get("MODE")
        if role not in ("frontend", "chat", "muse"):
            raise ValueError(f"Choose chat, muse or frontend in config {index}")
        active = scopes(cfg)
        needed = {"BRIDGE_STATE", "OWNER_ID"}
        if role in ("chat", "muse"):
            needed |= SOCKET | {role.upper() + "_BOT_TOKEN"}
        else:
            needed.add("FRONTEND_BOT_TOKEN")
            if "group" in active:
                needed |= FRONTEND
            if "dm" in active:
                needed |= DM
        allowed = needed | COMMON
        if role == "frontend":
            allowed |= POLICY | FRONTEND_OPTIONS | FRONTEND | DM | {"DM_TARGET"}
        if set(cfg) - allowed or any(not cfg.get(key) for key in needed):
            raise ValueError(f"Unexpected or missing field in config {index}")
        if role == "frontend":
            try:
                if "group" in active:
                    private_options(cfg)
                if "dm" in active:
                    dm_options(cfg)
            except ValueError as exc:
                raise ValueError(f"{exc} in config {index}") from None
        # A user may own any number of bots. Only resources must be unique.
        bot_id = cfg[role.upper() + "_BOT_TOKEN"].partition(":")[0]
        state = Path(cfg["BRIDGE_STATE"])
        if not state.is_absolute() or state.resolve() in states or bot_id in bot_ids:
            raise ValueError(
                f"Check state directory or duplicate bot in config {index}"
            )
        bot_ids.add(bot_id)
        states.add(state.resolve())
        if role in ("chat", "muse"):
            socket = Path(cfg["BRIDGE_SOCKET"])
            if not socket.is_absolute() or socket.resolve() in sockets:
                raise ValueError(f"Check socket in config {index}")
            sockets.add(socket.resolve())
        configs.append(cfg)
    return configs


def main(files):
    if not files:
        raise SystemExit("Usage: python3 -m bridge.start first.env [more.env ...]")
    try:
        configs = settings(files)
    except (OSError, UnicodeError, ValueError) as exc:
        if type(exc) is ValueError:
            raise SystemExit(str(exc)) from None
        raise SystemExit("Could not read private configuration files") from None
    base = {
        k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "TZ")
    }
    children = {}
    failed = False

    def stop(_signal, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        for index, cfg in enumerate(configs, start=1):
            children[index] = subprocess.Popen(
                [sys.executable, "-B", "-m", "bridge.store"],
                env={**base, **cfg},
                cwd=Path(__file__).resolve().parents[1],
            )
        while children:
            for index, child in list(children.items()):
                if child.poll() is not None:
                    print(f"Bot process {index} stopped", file=sys.stderr)
                    failed |= child.returncode != 0
                    del children[index]
            if children:
                time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children.values():
            child.terminate()
        for child in children.values():
            child.wait()
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

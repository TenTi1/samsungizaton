"""TV capability test results ({"probe": ...} messages, Blue on the remote) end up in probe.log as one
JSON line each, are ignored before the hello, and don't disturb controller messages.

Runs anywhere (no virtual controller driver needed): python -I tests/probe_log.py
"""
import asyncio
import json
import os
import sys
import tempfile
import threading
import types

state_dir = tempfile.mkdtemp()
os.environ["XDG_STATE_HOME"] = state_dir
os.environ["LOCALAPPDATA"] = state_dir
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import padthru  # noqa: E402
import websockets  # noqa: E402

PORT = 47899
failures = 0


def check(name, ok, detail=""):
    global failures
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    failures += 0 if ok else 1


class FakePad:
    pressed = []  # every button set any fake controller received

    def __init__(self, on_rumble, kind="xbox", on_light=None):
        pass

    def name(self):
        return "fake"

    def set_state(self, buttons, *rest):
        FakePad.pressed.append(set(buttons))

    def close(self):
        pass


backend = types.SimpleNamespace(VirtualPad=FakePad, describe=lambda: "fake")
bridge = padthru.Bridge(backend, PORT, False, step_aside=False, allow_unpaired=True)  # acts as an old, unpaired TV app
started = {"event": threading.Event(), "error": None}
thread = threading.Thread(target=lambda: asyncio.run(bridge.main(started)), daemon=True)
thread.start()
started["event"].wait(10)


async def tv():
    async with websockets.connect(f"ws://127.0.0.1:{PORT}/") as ws:
        await ws.send(json.dumps({"probe": {"test": "before hello", "data": 1}}))
        await ws.send(json.dumps({"hello": {"app": "padthru-tv", "v": "test"}}))
        await ws.recv()
        await ws.send(json.dumps({"probe": {"test": "features", "t": 1, "data": {"pointerLock": True}}}))
        await ws.send(json.dumps({"probe": {"test": "keydown", "data": {"key": "a", "code": "KeyA"}}}))
        await ws.send(json.dumps({"probe": {"test": "big", "data": "x" * 50000}}))
        await ws.send(json.dumps({"probe": "not a dict"}))
        await ws.send(json.dumps({"i": 0, "b": [1.0] + [0.0] * 16, "a": [0, 0, 0, 0], "id": "pad", "m": "standard"}))
        await asyncio.sleep(0.5)

asyncio.run(tv())
bridge.stop()
thread.join(3)

try:
    with open(padthru.PROBE_PATH, encoding="utf-8") as f:
        lines = [json.loads(line) for line in f]
except (OSError, ValueError) as e:
    lines = []
    check("probe.log is readable JSON lines", False, e)

tests = [e["test"] for e in lines]
check("results after the hello are written, in order", tests == ["features", "keydown", "big"], tests)
check("nothing before the hello", "before hello" not in tests, tests)
check("data is kept", lines and lines[0]["data"] == {"pointerLock": True}, lines[:1])
check("an oversized result stays one valid, shorter line", len(lines) > 2 and len(lines[2]["data"]) <= 19000,
      len(lines[2]["data"]) if len(lines) > 2 else "missing")
check("controller messages still work", any("A" in s for s in FakePad.pressed), FakePad.pressed)

print(f"{'all passed' if not failures else f'{failures} failed'}")
sys.exit(1 if failures else 0)

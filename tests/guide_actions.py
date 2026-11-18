"""Guide/PS button actions (settings "guide_tap" / "guide_hold"): a short press runs the tap command, holding
runs the hold command once (and no tap), the button isn't passed to the virtual controller while an action is
set, other buttons still are, Share + Options counts as Guide, and with no actions the button passes as before.

Runs anywhere (no virtual controller driver needed): python -I tests/guide_actions.py
"""
import os
import sys
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import padthru  # noqa: E402

calls = []
padthru.run_hook = lambda name, cmd: calls.append((name, cmd))


class FakeDevice:
    def __init__(self):
        self.states = []

    def set_state(self, buttons, *rest):
        self.states.append(set(buttons))


bridge = types.SimpleNamespace(guide={"guide_tap": "tap-cmd", "guide_hold": "hold-cmd", "guide_hold_seconds": 0.3})
pad = padthru.Pad(0, bridge)
pad.device = FakeDevice()
failures = 0


def check(name, ok, detail=""):
    global failures
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    failures += 0 if ok else 1


def send(guide=False, cross=False, share_options=False):
    b = [0.0] * 17
    if cross:
        b[0] = 1.0
    if guide:
        b[16] = 1.0
    if share_options:
        b[8] = b[9] = 1.0
    pad.apply(b, [0, 0, 0, 0])


send(guide=True)
send()
check("tap runs the tap command", calls == [("guide_tap", "tap-cmd")], calls)
check("Guide never reaches the virtual controller", all("GUIDE" not in s for s in pad.device.states), pad.device.states)

calls.clear()
send(guide=True)
time.sleep(0.5)  # no messages while held: the hold fires from a timer
send()
check("hold runs the hold command once, no tap", calls == [("guide_hold", "hold-cmd")], calls)

calls.clear()
send(guide=True, cross=True)
check("other buttons pass while Guide is down", "A" in pad.device.states[-1], pad.device.states[-1])
send()

calls.clear()
send(share_options=True)
send()
check("Share + Options counts as Guide", calls == [("guide_tap", "tap-cmd")], calls)

calls.clear()
send(guide=True)
pad.release()  # controller went silent mid-press
send()
check("a release() mid-press doesn't fire a tap later", calls == [], calls)

bridge.guide = {}
pad.device.states.clear()
send(guide=True)
check("no actions set: Guide passes through", "GUIDE" in pad.device.states[-1], pad.device.states[-1])
send()

bridge.guide = {"guide_tap": "x", "guide_passthrough": True}
calls.clear()
send(guide=True)
check("guide_passthrough: Guide passes and the action runs", "GUIDE" in pad.device.states[-1], pad.device.states[-1])
send()
check("guide_passthrough: tap ran", calls == [("guide_tap", "x")], calls)

print(f"{'all passed' if not failures else f'{failures} failed'}")
sys.exit(1 if failures else 0)

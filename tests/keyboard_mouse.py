"""Keyboard and mouse plugged into the TV: the PC turns {"kb"}, {"mm"}, {"mb"}, {"mw"} and {"kr"}
messages into virtual keyboard/mouse input, clamps what the TV sends, releases everything when
the TV leaves, and can be switched off. On Linux with a writable /dev/uinput it also creates the
real uinput keyboard/mouse and types through it.

Runs anywhere: python -I tests/keyboard_mouse.py
"""
import os
import sys
import tempfile
import types

state_dir = tempfile.mkdtemp()
os.environ["XDG_STATE_HOME"] = state_dir
os.environ["LOCALAPPDATA"] = state_dir
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import padthru  # noqa: E402
from keymap import KEYS  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    failures += 0 if ok else 1


class FakeKbm:
    def __init__(self):
        self.calls = []

    def key(self, code, down): self.calls.append(("key", code, down))
    def move(self, dx, dy): self.calls.append(("move", dx, dy))
    def button(self, b, down): self.calls.append(("button", b, down))
    def wheel(self, dy, dx=0): self.calls.append(("wheel", dy, dx))
    def release_all(self): self.calls.append(("release",))


fake = FakeKbm()
backend = types.SimpleNamespace(VirtualPad=None, describe=lambda: "fake")
bridge = padthru.Bridge(backend, 47898, False)
check("the mouse speed starts at the default", bridge.mouse_speed == padthru.DEFAULT_MOUSE_SPEED, bridge.mouse_speed)
bridge.set_mouse_speed(1.0)
bridge.kbm_factory = lambda: fake
tv = object()

bridge.keyboard_mouse(tv, {"kb": ["KeyW", 1]})
bridge.keyboard_mouse(tv, {"kb": ["KeyW", 0]})
bridge.keyboard_mouse(tv, {"mm": [12, -7]})
bridge.keyboard_mouse(tv, {"mb": [2, 1]})
bridge.keyboard_mouse(tv, {"mw": [1, 0]})
check("keys, movement, buttons and wheel reach the virtual keyboard/mouse",
      fake.calls == [("key", "KeyW", True), ("key", "KeyW", False), ("move", 12, -7), ("button", 2, True),
                     ("wheel", 1, 0)], fake.calls)

fake.calls.clear()
bridge.keyboard_mouse(tv, {"mm": [10 ** 9, "x"]})
bridge.keyboard_mouse(tv, {"mb": [True, 1]})
bridge.keyboard_mouse(tv, {"kb": [5, 1]})
check("odd values are clamped or ignored", fake.calls == [("move", 4000, 0), ("button", 0, True)], fake.calls)

# mouse speed: movement is scaled and the fractions carry over, so slow moves still move
fake.calls.clear()
bridge.set_mouse_speed(0.5)
for _ in range(4):
    bridge.keyboard_mouse(tv, {"mm": [1, -3]})
moved = [c for c in fake.calls if c[0] == "move"]
check("at half speed, 4 moves of (1, -3) add up to (2, -6)",
      sum(c[1] for c in moved) == 2 and sum(c[2] for c in moved) == -6, moved)
check("odd speeds are clamped", padthru.clamp_speed("x") == padthru.DEFAULT_MOUSE_SPEED and padthru.clamp_speed(99) == 3.0
      and padthru.clamp_speed(float("nan")) == padthru.DEFAULT_MOUSE_SPEED)
bridge.set_mouse_speed(1.0)
fake.calls.clear()

fake.calls.clear()
bridge.keyboard_mouse(tv, {"kr": 1})
check("kr releases everything", fake.calls == [("release",)], fake.calls)

fake.calls.clear()
bridge.kbm_owner = tv
bridge.release_kbm()
check("the TV leaving releases everything", fake.calls == [("release",)] and bridge.kbm_owner is None, fake.calls)

fake.calls.clear()
bridge.kbm_enabled = False
bridge.keyboard_mouse(tv, {"kb": ["KeyA", 1]})
check("switched off: nothing is typed", fake.calls == [], fake.calls)
bridge.kbm_enabled = True

fake.calls.clear()
bridge.desk_pads = ["Wireless Controller"]
bridge.keyboard_mouse(tv, {"kb": ["KeyA", 1]})
check("stepped aside for a controller on the PC: nothing is typed", fake.calls == [], fake.calls)
bridge.desk_pads = []

check("key map covers letters, digits, F1-F12, arrows, modifiers",
      all(c in KEYS for c in ["KeyA", "KeyZ", "Digit0", "F1", "F12", "ArrowUp", "ShiftLeft", "ControlRight",
                              "AltLeft", "MetaLeft", "Space", "Escape", "Enter", "Tab"]), "missing keys")
check("Linux codes are unique", len({v[2] for v in KEYS.values()}) == len(KEYS), "duplicate evdev codes")

if sys.platform.startswith("linux") and os.access("/dev/uinput", os.W_OK):
    import kbm_linux
    dev = kbm_linux.KeyboardMouse()
    try:
        dev.key("KeyA", True); dev.key("KeyA", False)
        dev.move(5, -5); dev.button(0, True); dev.wheel(1); dev.release_all()
        check("uinput keyboard/mouse: created and typed", not dev.down, dev.down)
    finally:
        dev.close()
else:
    print("skip uinput keyboard/mouse (no writable /dev/uinput)")

print(f"{'all passed' if not failures else f'{failures} failed'}")
sys.exit(1 if failures else 0)

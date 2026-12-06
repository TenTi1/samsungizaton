"""Keyboard and mouse input on Windows through SendInput: keys go in as scan codes (what
games read), mouse movement as relative motion (what raw-input games read).

Windows doesn't let a normal program type into a program running as administrator; run
Izaton as administrator too if a game needs that."""
import ctypes
import threading
import time
from ctypes import wintypes

from keymap import KEYS

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8
MOUSEEVENTF_MOVE, MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x1, 0x800, 0x1000
WHEEL_DELTA = 120
# Typematic repeat, like a real keyboard: Windows doesn't repeat keys that SendInput holds down,
# so a held Backspace or arrow deleted or moved only once. The last key pressed repeats.
REPEAT_DELAY, REPEAT_EVERY = 0.5, 1 / 30
NO_REPEAT = {"ShiftLeft", "ShiftRight", "ControlLeft", "ControlRight", "AltLeft", "AltRight", "MetaLeft",
             "MetaRight", "CapsLock", "NumLock", "ScrollLock", "Pause", "PrintScreen"}
# MouseEvent.button -> (down flag, up flag, mouseData)
MOUSE_BUTTONS = {0: (0x2, 0x4, 0), 2: (0x8, 0x10, 0), 1: (0x20, 0x40, 0), 3: (0x80, 0x100, 1), 4: (0x80, 0x100, 2)}

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


class KeyboardMouse:
    def __init__(self):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.user32.SendInput.restype = wintypes.UINT
        self.down_keys, self.down_buttons = set(), set()
        self.failures, self.last_error = 0, 0   # SendInput calls Windows refused (see Bridge.kbm_summary)
        self.lock = threading.Lock()
        self.repeat = None      # (key name, next time) of the key that repeats
        self.closed = False
        threading.Thread(target=self._repeater, name="key-repeat", daemon=True).start()

    def _send(self, *inputs):
        arr = (INPUT * len(inputs))(*inputs)
        if self.user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
            # 5 = access denied: the window in front runs as administrator, or the lock screen / UAC is up
            self.failures += 1
            self.last_error = ctypes.get_last_error()

    def _key_input(self, name, down):
        scan, extended, _ = KEYS[name]
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if extended else 0) | (0 if down else KEYEVENTF_KEYUP)
        i = INPUT(type=INPUT_KEYBOARD)
        i.u.ki = KEYBDINPUT(0, scan, flags, 0, 0)
        self._send(i)

    def key(self, name, down):
        entry = KEYS.get(name)
        if not entry or down == (name in self.down_keys):
            return
        with self.lock:
            (self.down_keys.add if down else self.down_keys.discard)(name)
            self._key_input(name, down)
            if down and name not in NO_REPEAT:
                self.repeat = (name, time.monotonic() + REPEAT_DELAY)
            elif not down and self.repeat and self.repeat[0] == name:
                self.repeat = None

    def _repeater(self):
        while not self.closed:
            time.sleep(0.01)
            with self.lock:
                if self.repeat and time.monotonic() >= self.repeat[1]:
                    name = self.repeat[0]
                    if name in self.down_keys:
                        self._key_input(name, True)     # a repeat is another key down, as from a keyboard
                        self.repeat = (name, self.repeat[1] + REPEAT_EVERY)
                    else:
                        self.repeat = None

    def _mouse(self, flags, dx=0, dy=0, data=0):
        i = INPUT(type=INPUT_MOUSE)
        i.u.mi = MOUSEINPUT(dx, dy, ctypes.c_uint32(data).value, flags, 0, 0)
        self._send(i)

    def button(self, number, down):
        if number not in MOUSE_BUTTONS or down == (number in self.down_buttons):
            return
        (self.down_buttons.add if down else self.down_buttons.discard)(number)
        on, off, data = MOUSE_BUTTONS[number]
        self._mouse(on if down else off, data=data)

    def move(self, dx, dy):
        if dx or dy:
            self._mouse(MOUSEEVENTF_MOVE, dx, dy)

    def wheel(self, dy, dx=0):
        if dy:
            self._mouse(MOUSEEVENTF_WHEEL, data=-dy * WHEEL_DELTA)   # browser +y = down, Windows + = up
        if dx:
            self._mouse(MOUSEEVENTF_HWHEEL, data=dx * WHEEL_DELTA)

    def release_all(self):
        for name in list(self.down_keys):
            self.key(name, False)
        for number in list(self.down_buttons):
            self.button(number, False)

    def close(self):
        self.closed = True
        self.release_all()

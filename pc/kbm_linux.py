"""Virtual keyboard and mouse on Linux: one uinput device with every key in keymap.KEYS,
five mouse buttons, relative X/Y and both wheels."""
import fcntl
import os

import vpad_linux as u
from keymap import KEYS

EV_REL = 0x02
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0x00, 0x01, 0x06, 0x08
UI_SET_RELBIT = u._ioc(u._W, 102, u.ctypes.sizeof(u.ctypes.c_int))
# MouseEvent.button -> BTN_LEFT, BTN_MIDDLE, BTN_RIGHT, BTN_SIDE (back), BTN_EXTRA (forward)
MOUSE_BUTTONS = {0: 0x110, 1: 0x112, 2: 0x111, 3: 0x113, 4: 0x114}


class KeyboardMouse:
    def __init__(self):
        self.fd = os.open(u.DEVICE, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            fcntl.ioctl(self.fd, u.UI_SET_EVBIT, u.EV_KEY)
            for code in sorted({lin for _, _, lin in KEYS.values()} | set(MOUSE_BUTTONS.values())):
                fcntl.ioctl(self.fd, u.UI_SET_KEYBIT, code)
            fcntl.ioctl(self.fd, u.UI_SET_EVBIT, EV_REL)
            for code in (REL_X, REL_Y, REL_WHEEL, REL_HWHEEL):
                fcntl.ioctl(self.fd, UI_SET_RELBIT, code)
            setup = u.uinput_setup(u.input_id(u.BUS_USB, 0x1209, 0x1A70, 1), b"Izaton keyboard and mouse", 0)
            fcntl.ioctl(self.fd, u.UI_DEV_SETUP, bytes(setup))
            fcntl.ioctl(self.fd, u.UI_DEV_CREATE)
        except Exception:
            os.close(self.fd)
            raise
        self.down = set()  # evdev codes held down

    def _emit(self, events):
        data = b"".join(bytes(u.input_event(u.timeval(0, 0), t, c, v)) for t, c, v in events)
        os.write(self.fd, data + bytes(u.input_event(u.timeval(0, 0), u.EV_SYN, u.SYN_REPORT, 0)))

    def _press(self, code, down):
        if down == (code in self.down):
            return
        (self.down.add if down else self.down.discard)(code)
        self._emit([(u.EV_KEY, code, 1 if down else 0)])

    def key(self, name, down):
        entry = KEYS.get(name)
        if entry:
            self._press(entry[2], down)

    def button(self, number, down):
        if number in MOUSE_BUTTONS:
            self._press(MOUSE_BUTTONS[number], down)

    def move(self, dx, dy):
        ev = [(EV_REL, REL_X, dx)] if dx else []
        ev += [(EV_REL, REL_Y, dy)] if dy else []
        if ev:
            self._emit(ev)

    def wheel(self, dy, dx=0):
        ev = [(EV_REL, REL_WHEEL, -dy)] if dy else []      # browser: +y = down; evdev: +1 = up
        ev += [(EV_REL, REL_HWHEEL, dx)] if dx else []
        if ev:
            self._emit(ev)

    def release_all(self):
        for code in list(self.down):
            self._press(code, False)

    def close(self):
        try:
            self.release_all()
            fcntl.ioctl(self.fd, u.UI_DEV_DESTROY)
        except OSError:
            pass
        os.close(self.fd)

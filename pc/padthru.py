"""Padthru PC app.

Receives controller state from the Padthru TV app over the local network and
feeds it to a virtual controller, so games on this PC see the controller that
is paired to your Samsung TV. A PlayStation controller becomes a virtual
DualShock 4, anything else a virtual Xbox 360 controller (changeable).

  Windows: ViGEmBus driver, tray app.     Linux: uinput, background service.

    Izaton.exe / padthru             start (Windows: tray icon; Linux: runs in the foreground)
    --pad auto|xbox|playstation      which controller the PC sees (default: auto, saved from the tray)
    --step-aside on|off              while a controller is plugged into this PC itself, unplug the
                                     virtual ones and ignore the TV (default: on, saved from the tray)
    --forget-tvs                     forget every paired TV (each has to pair again with a new code)
    --require-pairing                pair each TV with a code and encrypt the link (off for now while the
                                     app is being developed; "require_pairing": true in settings.json)
    --allow-unpaired                 also accept TV/box apps that can't pair (old versions): unencrypted,
                                     anyone on the network can send input. For testing only.
    --console                        Windows: no tray, log to the console
    --debug                          also log every button and stick change
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser

APP = "Izaton"  # product name: Windows tray, exe, data folder (started from Padthru)
VERSION = "0.6.0"
PORT = 47811
REPO_URL = "https://github.com/TenTi1/samsungizaton"
MIC_HELP_URL = "https://vb-audio.com/Cable/"  # the free virtual cable the TV microphone plays into (docs/microphone.md)
PAD_HELP_URL = "https://github.com/nefarius/ViGEmBus/releases/latest"  # the free driver for virtual controllers (Windows)
STALE_AFTER = 0.6  # seconds without a packet from the TV -> release all inputs
DESK_CHECK_EVERY = 2.0  # seconds between looks for a controller plugged into this PC

IS_WINDOWS = sys.platform == "win32"
HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLE = getattr(sys, "_MEIPASS", HERE)
if not getattr(sys, "frozen", False):
    # explicit, because `python -I` leaves the script's own folder off sys.path
    sys.path[:0] = [p for p in (HERE, os.path.join(HERE, "vendor")) if p not in sys.path]

if IS_WINDOWS:
    DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP)
else:
    DATA_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), APP.lower())
LOG_PATH = os.path.join(DATA_DIR, "padthru.log")
FIRST_RUN_FLAG = os.path.join(DATA_DIR, "first-run-done")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
PROBE_PATH = os.path.join(DATA_DIR, "probe.log")  # TV capability test results (Blue on the remote)
PAIRED_PATH = os.path.join(DATA_DIR, "paired.json")   # pairing keys of the TVs paired with this PC
PAIRING_VALID = 300.0      # seconds a pairing code stays valid
PIN_TRIES = 3              # wrong codes before the PC shows a new one
PAIR_FAILS_PER_HOUR = 10   # after this many wrong codes in an hour, pairing stops until the hour is over

# Which virtual controller the PC sees. "auto": a DualShock 4 for PlayStation
# controllers, an Xbox 360 controller for everything else.
PAD_MODES = {
    "auto": "Automatic (matches the controller)",
    "xbox": "Xbox 360 controller",
    "playstation": "PlayStation 4 controller (DualShock 4)",
}
KIND_NAMES = {"xbox": "Xbox 360", "playstation": "PlayStation 4"}
# apps that send controllers: the Samsung TV app and the Android TV box app
CONTROLLER_APPS = {"padthru-tv": "TV", "padthru-android": "Android TV box"}

import securelink  # noqa: E402  (after the sys.path setup above)

# The TV app's files, which this PC sends to a paired TV that runs another version (tv/boot.js):
# next to the exe (PyInstaller), inside the .pyz, or the repository's tv/ folder.
TV_APP_DIRS = [os.path.join(BUNDLE, "tv"), os.path.join(HERE, "tv"), os.path.join(os.path.dirname(HERE), "tv")]

log = logging.getLogger("padthru")


# ---------------------------------------------------------------- utilities

def setup_logging(console):
    log.setLevel(logging.INFO)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        log.addHandler(fh)
    except OSError as e:
        print(f"{APP}: cannot write the log file {LOG_PATH}: {e}", file=sys.stderr)
    if console:
        # systemd's journal adds its own timestamps
        fmt = "%(message)s" if os.environ.get("INVOCATION_ID") else "%(asctime)s %(message)s"
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(logging.Formatter(fmt))
        log.addHandler(sh)


def message_box(text, yes_no=False, error=False):
    """Native Windows message box (Yes/OK -> True). Elsewhere: print it."""
    if not IS_WINDOWS:
        print(text, file=sys.stderr)
        return False
    try:
        import ctypes
        flags = (0x4 if yes_no else 0x0) | (0x10 if error else 0x40) | 0x10000  # MB_SETFOREGROUND
        return ctypes.windll.user32.MessageBoxW(None, text, APP, flags) in (1, 6)
    except Exception:  # noqa: BLE001
        print(text)
        return False


def local_addresses():
    """IPv4 addresses the TV can reach, best guess first."""
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.254.254.254", 1))  # no packet is sent; this just picks the default interface
        found.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith("127."):
                found.append(ip)
    except OSError:
        pass
    return found


def clamp(v, lo=-1.0, hi=1.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return lo if v < lo else hi if v > hi else v


def load_settings():
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    data = load_settings()
    data.update(changes)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, SETTINGS_PATH)
    except OSError as e:
        log.error("cannot save settings to %s: %s", SETTINGS_PATH, e)


def load_paired():
    try:
        with open(PAIRED_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)
            and securelink.unhex(k, securelink.ID_LEN) and securelink.unhex(v.get("key"), securelink.KEY_LEN)} \
        if isinstance(data, dict) else {}


def save_paired(paired):
    """Writes paired.json readable by this user only: it holds the TVs' pairing keys."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = PAIRED_PATH + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(paired, f, indent=2)
        os.replace(tmp, PAIRED_PATH)
    except OSError as e:
        log.error("cannot save paired TVs to %s: %s", PAIRED_PATH, e)


def is_playstation(tv_id):
    """True for Sony controllers. The TV describes a controller like Chrome does:
    'Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 09cc)'."""
    tv_id = tv_id or ""
    return bool(re.search(r"vendor:?\s*0*54c\b", tv_id, re.I)
                or re.search(r"\b054c-[0-9a-f]{4}\b", tv_id, re.I)
                or re.search(r"sony|dualshock|dualsense|playstation", tv_id, re.I))


def pad_kind(mode, tv_id):
    """The kind of virtual controller ("xbox" or "playstation") for a TV controller."""
    if mode in ("xbox", "playstation"):
        return mode
    return "playstation" if is_playstation(tv_id) else "xbox"


def load_kbm():
    """Factory for this OS's virtual keyboard and mouse (keyboard and mouse plugged into the TV)."""
    if IS_WINDOWS:
        from kbm_windows import KeyboardMouse
    else:
        from kbm_linux import KeyboardMouse
    return KeyboardMouse


MOUSE_SPEEDS = (0.25, 0.5, 0.75, 1.0, 1.5)
DEFAULT_MOUSE_SPEED = 0.5


def clamp_speed(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return DEFAULT_MOUSE_SPEED
    return min(3.0, max(0.1, v)) if v == v else DEFAULT_MOUSE_SPEED


def as_int(v, limit):
    """A whole number from the TV, clamped to +-limit (0 for anything else)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return 0
    return int(max(-limit, min(limit, v)))


def load_backend():
    """The module that creates virtual controllers on this OS."""
    if IS_WINDOWS:
        import vpad_windows as backend
    elif sys.platform.startswith("linux"):
        import vpad_linux as backend
    else:
        raise RuntimeError(f"{APP} runs on Windows and Linux, not on {sys.platform}.")
    return backend


# ---------------------------------------------------------------- autostart (Windows)

# A shortcut in the Startup folder (pc/autostart_win.py), not the Run registry key: antivirus
# software (Kaspersky) deleted the unsigned exe as soon as it wrote itself to the Run key.

def autostart_enabled():
    if not IS_WINDOWS:
        return False
    try:
        import autostart_win
        return autostart_win.enabled(APP)
    except Exception:  # noqa: BLE001
        return False


def set_autostart(on):
    import autostart_win
    autostart_win.set_enabled(on, APP)
    log.info("start with Windows: %s (Startup folder shortcut)", "on" if on else "off")


def migrate_autostart():
    """Move an older build's Run key entry to a Startup shortcut."""
    if not IS_WINDOWS:
        return
    try:
        import autostart_win
        if autostart_win.migrate(APP):
            log.info("start with Windows: moved from the Run registry key to a Startup folder shortcut")
    except Exception as e:  # noqa: BLE001
        log.warning("start with Windows: could not move the Run key entry: %s", e)


# ---------------------------------------------------------------- controllers

# W3C "standard" gamepad button index -> Padthru button name (Xbox names; the
# PlayStation backends map A/B/X/Y to Cross/Circle/Square/Triangle, BACK/START to
# Share/Options, GUIDE to PS). 17 is the DualShock touchpad click, when the TV has it.
BUTTONS = {
    0: "A", 1: "B", 2: "X", 3: "Y", 4: "LB", 5: "RB", 8: "BACK", 9: "START",
    10: "LS", 11: "RS", 12: "UP", 13: "DOWN", 14: "LEFT", 15: "RIGHT", 16: "GUIDE", 17: "TOUCHPAD",
}


def parse_extra(msg):
    """Motion, touchpad and battery, sent by controller apps that can read them (the Android
    box app): "g" gyro [deg/s x3], "ac" accel [g x3], "t" up to two fingers [x, y] 0..1 or
    null, "bat" battery percent, "usb" cable connected."""
    extra = {}
    for key, name, limit in (("g", "gyro", 2000.0), ("ac", "accel", 4.0)):
        v = msg.get(key)
        if isinstance(v, list) and len(v) == 3:
            extra[name] = [clamp(x, -limit, limit) for x in v]
    t = msg.get("t")
    if isinstance(t, list):
        fingers = [(clamp(f[0], 0, 1), clamp(f[1], 0, 1)) if isinstance(f, list) and len(f) >= 2 else None
                   for f in t[:2]]
        extra["touch"] = fingers + [None] * (2 - len(fingers))
    if isinstance(msg.get("bat"), (int, float)) and not isinstance(msg.get("bat"), bool):
        extra["battery"] = int(clamp(msg["bat"], 0, 100))
    if isinstance(msg.get("usb"), bool):
        extra["usb"] = msg["usb"]
    return extra or None


def write_probe(peer, probe):
    """One result of the TV's capability test (keyboard, mouse, microphone): a JSON line in
    probe.log, so a whole test run can be shared as one file, plus a short line in the log."""
    if not isinstance(probe, dict):
        return
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "tv": peer, "test": str(probe.get("test"))[:80],
             "t": probe.get("t"), "data": probe.get("data")}
    line = json.dumps(entry, ensure_ascii=False)
    if len(line) > 20000:  # keep each line valid JSON, just shorter
        entry["data"] = json.dumps(entry["data"], ensure_ascii=False)[:19000]
        line = json.dumps(entry, ensure_ascii=False)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(PROBE_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError as e:
        log.error("cannot write %s: %s", PROBE_PATH, e)
    log.info("tv test: %s", line[:300])


def run_hook(name, cmd):
    """Run a user command for a Guide/PS button action (settings "guide_tap" / "guide_hold")."""
    log.info("%s: running %s", name, cmd)
    try:
        subprocess.Popen(cmd, shell=True, creationflags=0x08000000 if IS_WINDOWS else 0)  # CREATE_NO_WINDOW
    except Exception as e:  # noqa: BLE001
        log.error("%s failed: %s", name, e)


class Pad:
    """One TV controller, mirrored by one virtual controller (Xbox 360 or DualShock 4)."""

    def __init__(self, idx, bridge):
        self.guide_down = None   # when the Guide/PS button went down (Guide button actions)
        self.guide_fired = False
        self.idx = idx
        self.bridge = bridge
        self.ws = None
        self.last = 0.0
        self.active = False
        self.debug_state = None
        self.tv_id = ""
        self.device = None
        self.kind = None
        self.light = None  # last light bar color a game set (DualShock 4)

    def ensure_device(self):
        """Create the virtual controller, or replace it when the wanted kind changed.
        Raises if the backend can't create one."""
        kind = pad_kind(self.bridge.pad_mode, self.tv_id)
        if self.device is not None and kind == self.kind:
            return
        if self.device is not None:
            self.close()
            log.info("virtual controller %d: switching to %s", self.idx, KIND_NAMES[kind])
        self.light = None
        self.device = self.bridge.backend.VirtualPad(self._rumble, kind, on_light=self._light)
        self.kind = kind
        self.active = False
        log.info("virtual controller %d created: %s (%s)", self.idx, KIND_NAMES[kind], self.device.name())
        self.tell_tv()

    def _send(self, obj):
        """Send to the TV/box app that owns this controller (any thread)."""
        if self.ws is not None:
            self.bridge.send_threadsafe(self.ws, obj)

    def tell_tv(self):
        """Let the TV show which controller the PC sees (and restore a game's light bar color)."""
        if self.kind:
            self._send({"k": [self.idx, KIND_NAMES[self.kind]]})
        if self.light is not None:
            self._send({"l": [self.idx] + list(self.light)})

    def _rumble(self, large_motor, small_motor):
        """Called by the backend, from any thread, when a game changes the rumble (0-255 each)."""
        self._send({"r": [self.idx, int(large_motor), int(small_motor)]})

    def _light(self, red, green, blue):
        """Called by the backend when a game sets the DualShock 4 light bar color."""
        light = (int(red) & 0xFF, int(green) & 0xFF, int(blue) & 0xFF)
        if light != self.light:
            self.light = light
            self._send({"l": [self.idx] + list(light)})

    def close(self):
        device, self.device, self.kind, self.active = self.device, None, None, False
        if device is not None:
            try:
                device.close()
            except Exception:  # noqa: BLE001
                pass

    def apply(self, b, a, extra=None):
        down = {i for i in BUTTONS if i < len(b) and clamp(b[i], 0, 1) > 0.5}
        # Samsung TVs keep the PS/Home button for their own menu, so Share + Options = Guide.
        if 8 in down and 9 in down:
            down -= {8, 9}
            down.add(16)
        if self._guide_actions(16 in down) and not self.bridge.guide.get("guide_passthrough"):
            down.discard(16)   # the action owns the button: Steam / Game Bar don't see it
        ax = list(a[:4]) + [0, 0, 0, 0]
        self.device.set_state(
            {BUTTONS[i] for i in down},
            clamp(b[6], 0, 1) if len(b) > 6 else 0.0,
            clamp(b[7], 0, 1) if len(b) > 7 else 0.0,
            clamp(ax[0]), clamp(ax[1]), clamp(ax[2]), clamp(ax[3]),
            extra,
        )
        self.last = time.monotonic()
        self.active = True

    def _guide_actions(self, pressed):
        """Guide/PS button actions from settings.json: "guide_tap" runs on a short press, "guide_hold"
        once the button is held "guide_hold_seconds" (default 1.5). Returns True when any is set."""
        g = self.bridge.guide
        tap, hold = g.get("guide_tap"), g.get("guide_hold")
        if not tap and not hold:
            return False
        if pressed and self.guide_down is None:
            started = self.guide_down = time.monotonic()
            self.guide_fired = False
            if hold:
                try:
                    secs = float(g.get("guide_hold_seconds") or 1.5)
                except (TypeError, ValueError):
                    secs = 1.5
                timer = threading.Timer(secs, self._guide_hold, args=(started,))
                timer.daemon = True
                timer.start()
        elif not pressed and self.guide_down is not None:
            if not self.guide_fired and tap:
                run_hook("guide_tap", tap)
            self.guide_down = None
        return True

    def _guide_hold(self, started):
        if self.guide_down == started and not self.guide_fired:
            self.guide_fired = True
            run_hook("guide_hold", self.bridge.guide.get("guide_hold"))

    def release(self):
        if self.active and self.device is not None:
            self.device.set_state(set(), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self.active = False
        self.guide_down = None


# ---------------------------------------------------------------- TV app updates

def read_tv_file(folder, name):
    """Text of a TV app file; works inside the .pyz too, where open() can't reach."""
    path = os.path.join(folder, name)
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()
    except OSError:
        loader = globals().get("__loader__")
        if loader is None or not hasattr(loader, "get_data"):
            raise
        return loader.get_data(path).decode("utf-8")


APP_MARKUP = re.compile(r"<!-- izaton:app -->\n?([\s\S]*?)<!-- /izaton:app -->")


def app_hash(html, styles, scripts):
    """The TV app's fingerprint; the same as appHash() in tv/main.js."""
    parts = ["izaton-app1", "html", html]
    for name, text in styles:
        parts += ["css", name, text]
    for name, text in scripts:
        parts += ["js", name, text]
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def app_bundle(folder=None):
    """The TV app as the TV keeps it: {v, h, html, styles, scripts}, or None if it isn't here.

    index.html names everything: the markup between the izaton:app markers, the stylesheet
    (link id="app-style") and the scripts (boot.js's data-scripts).
    """
    for d in [folder] if folder else TV_APP_DIRS:
        try:
            index = read_tv_file(d, "index.html")
        except (OSError, KeyError):
            continue
        try:
            html = APP_MARKUP.search(index).group(1)
            style = re.search(r'<link id="app-style"[^>]*href="([^"]+)"', index).group(1)
            names = re.search(r'<script src="boot.js" data-scripts="([^"]+)"', index).group(1).split()
            styles = [[style, read_tv_file(d, style)]]
            scripts = [[n, read_tv_file(d, n)] for n in names]
            version = re.search(r"var VERSION = '([^']+)'", dict(scripts).get("main.js", "")).group(1)
        except (AttributeError, OSError, KeyError, UnicodeDecodeError) as e:
            log.warning("TV app files in %s are incomplete (%s): no TV updates", d, e)
            return None
        return {"v": version, "h": app_hash(html, styles, scripts), "html": html, "styles": styles, "scripts": scripts}
    return None


# ---------------------------------------------------------------- network bridge

class Link:
    """One TV connection: where it is in the pairing / sign-in handshake, and its encryption."""

    def __init__(self, peer):
        self.peer = peer
        self.app = None        # the hello's "app", once it said hello
        self.tv_id = None      # the TV's id (bytes) for TV apps that can pair
        self.sid = None        # TV nonce + PC nonce: ties every key to this connection
        self.pake = None       # (confirm_tv, pairing_key) while a pairing attempt waits for the TV's confirmation
        self.channel = None    # securelink.Channel once signed in; None for an unpaired (allowed) legacy app
        self.ready = False     # controller input accepted
        self.hello = {}


class Pairing:
    """The code the PC shows while a TV pairs."""

    def __init__(self):
        self.pin = securelink.random_pin()
        self.started = time.monotonic()
        self.tries = 0

    def expired(self):
        return time.monotonic() - self.started > PAIRING_VALID or self.tries >= PIN_TRIES


class Bridge:
    def __init__(self, backend, port, debug, pad_mode="auto", step_aside=True, guide=None, allow_unpaired=False,
                 tv_app=None, require_pairing=True):
        # require_pairing off: TVs connect without a code, unencrypted, unless they are already paired
        # (those keep signing in, encrypted). The app turns it off by default during development.
        self.require_pairing = require_pairing
        self.tv_app = tv_app       # folder with the TV app files to send to TVs (None: the bundled ones)
        self.guide = guide or {}   # Guide/PS button actions (see Pad._guide_actions)
        # Pairing: a TV that isn't paired yet gets a code shown on this PC (on_pin), which
        # the user types on the TV. allow_unpaired also accepts old apps that can't pair.
        self.allow_unpaired = allow_unpaired
        self.paired = load_paired()
        settings = load_settings()
        pc_id = securelink.unhex(settings.get("pc_id"), securelink.ID_LEN)
        if pc_id is None:
            pc_id = os.urandom(securelink.ID_LEN)
            save_settings(pc_id=pc_id.hex())
        self.pc_id = pc_id
        self.pairing = None
        self.pair_fails = []   # times of wrong codes, for PAIR_FAILS_PER_HOUR
        self.on_pin = self.show_pin_in_log
        self.links = {}  # websocket -> Link
        self.backend = backend
        # Keyboard and mouse plugged into the TV: one virtual keyboard/mouse, made on first use.
        self.kbm_enabled = settings.get("keyboard_mouse", True) is not False
        self.kbm_factory = None   # set to load_kbm() by main(); tests set their own
        self.kbm = None
        self.kbm_owner = None     # the TV websocket that last sent keyboard/mouse input
        self.kbm_stats = {"keys": 0, "moves": 0, "clicks": 0, "wheel": 0}   # this session, for the log
        self.kbm_ignored_at = 0.0
        # Mouse speed: TV mouse movement is multiplied by this (the TV counts its own screen's
        # pixels, so 1.0 felt far too fast on a PC); the remainder carries over, so slow moves still move.
        self.mouse_speed = clamp_speed(settings.get("mouse_speed", DEFAULT_MOUSE_SPEED))
        self.mouse_rest = [0.0, 0.0]
        self.kbm_error_at = 0.0
        # Microphone: the headset plugged into the TV plays into a virtual cable here (mic.py).
        self.mic_enabled = settings.get("mic") is True
        self.mic_device = settings.get("mic_device") if isinstance(settings.get("mic_device"), str) else None
        self.mic_factory = None   # tests set their own; else mic.MicSink
        self.mic = None
        self.mic_owner = None     # the TV websocket whose microphone plays
        self.mic_live = False
        self.mic_tv = {}          # what that TV last said about its microphone ({"on", "rate", "dev", "err"})
        self.port = port
        self.debug = debug
        self.pad_mode = pad_mode
        self.pads = {}
        self.tvs = {}  # websocket -> peer address
        self.loop = None
        self.stop_event = None
        self.on_change = lambda: None
        self.seen_ids = set()
        self.pad_error_at = 0.0
        # Step aside: while a controller is plugged into this PC itself, the virtual
        # controllers are unplugged and the TV's input is ignored, so games see only
        # the real one. desk_pads holds the names of those controllers.
        self.step_aside = step_aside
        self.desk_pads = []
        self.desk_error_at = 0.0

    # ------------------------------------------------ pairing and encryption

    @staticmethod
    def show_pin_in_log(pin):
        if pin:
            log.info("PAIRING CODE for the TV: %s %s (valid %d minutes)", pin[:3], pin[3:], PAIRING_VALID // 60)
            if not IS_WINDOWS and shutil.which("notify-send"):
                try:
                    subprocess.Popen(["notify-send", "-a", APP, "Izaton pairing code", f"Type {pin[:3]} {pin[3:]} on your TV"])
                except OSError:
                    pass

    def pairing_pin(self):
        """The code to show while a TV is pairing, else None (for the tray)."""
        p = self.pairing
        return p.pin if p is not None and not p.expired() else None

    def pairing_locked(self):
        now = time.monotonic()
        self.pair_fails = [t for t in self.pair_fails if now - t < 3600]
        return len(self.pair_fails) >= PAIR_FAILS_PER_HOUR

    def start_pairing(self):
        """Show a pairing code (a new one if the last ran out). False while pairing is locked."""
        if self.pairing_locked():
            return False
        if self.pairing is None or self.pairing.expired():
            self.pairing = Pairing()
            self.on_pin(self.pairing.pin)
            self.on_change()
        return True

    def end_pairing(self):
        if self.pairing is not None:
            self.pairing = None
            self.on_pin(None)
            self.on_change()

    def forget_tvs(self):
        """Forget every paired TV and drop their connections (any thread)."""
        self.paired = {}
        save_paired({})
        log.info("forgot all paired TVs")
        if self.loop is not None:
            def drop():
                for ws, link in list(self.links.items()):
                    if link.tv_id is not None:
                        asyncio.ensure_future(ws.close())
            self.loop.call_soon_threadsafe(drop)

    def encode(self, ws, obj):
        link = self.links.get(ws)
        text = json.dumps(obj)
        return link.channel.seal(text) if link is not None and link.channel is not None else text

    async def send(self, ws, obj):
        """Send a message to a TV (event loop thread), encrypted once it's signed in."""
        await ws.send(self.encode(ws, obj))

    def send_threadsafe(self, ws, obj):
        loop = self.loop
        if loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self.send(ws, obj), loop)
        except Exception:  # noqa: BLE001
            pass

    async def handshake(self, ws, link, msg):
        """Handles a plain-text message before the TV is signed in."""
        if "hello" in msg:
            hello = msg.get("hello") if isinstance(msg.get("hello"), dict) else {}
            reply = {"padthru": 1, "v": VERSION, "name": socket.gethostname()}
            app = hello.get("app")
            if app not in CONTROLLER_APPS or link.app is not None:
                await ws.send(json.dumps(reply))
                return
            link.app = app
            tv_id = securelink.unhex(hello.get("tv"), securelink.ID_LEN)
            n_tv = securelink.unhex(hello.get("n"), securelink.NONCE_LEN)
            what = f"{CONTROLLER_APPS[app]} at {link.peer} ({app} {hello.get('v')})"
            if tv_id is None or n_tv is None:
                if self.allow_unpaired or not self.require_pairing:
                    reply["sec"] = "off"
                    await ws.send(json.dumps(reply))
                    log.warning("%s can't pair: accepting it UNENCRYPTED", what)
                    self.signed_in(ws, link, hello)
                else:
                    reply["sec"] = "required"
                    await ws.send(json.dumps(reply))
                    log.warning("%s is an old version that can't pair; ignoring it. Update the app.", what)
                return
            n_pc = os.urandom(securelink.NONCE_LEN)
            link.tv_id, link.sid, link.hello = tv_id, n_tv + n_pc, hello
            reply.update(id=self.pc_id.hex(), n=n_pc.hex())
            if tv_id.hex() in self.paired:
                reply["sec"] = "auth"
            elif not self.require_pairing:
                reply["sec"] = "off"
                await ws.send(json.dumps(reply))
                self.signed_in(ws, link, hello)
                return
            else:
                reply["sec"] = "pair" if self.start_pairing() else "locked"
                log.info("%s wants to pair%s", what, "" if reply["sec"] == "pair" else
                         ": refused, too many wrong codes in the last hour")
            await ws.send(json.dumps(reply))
            return
        if link.sid is None:
            return
        if "pair" in msg and not self.require_pairing:  # lost its key, but no pairing needed now
            await ws.send(json.dumps({"sec": "off"}))
            self.signed_in(ws, link, link.hello)
        elif "pair" in msg:  # the TV lost its key: pair again (the old key stays until the new one works)
            ok = self.start_pairing()
            await ws.send(json.dumps({"sec": "pair" if ok else "locked"}))
        elif "pake" in msg:
            their = securelink.unhex(msg["pake"], 32)
            if their is None or not self.start_pairing():
                await ws.send(json.dumps({"sec": "locked"}))
                return
            pairing = self.pairing
            pairing.tries += 1
            self.pair_fails.append(time.monotonic())  # taken back when the code turns out right
            try:
                x = securelink.PinExchange(pairing.pin, link.sid, link.tv_id, self.pc_id)
                confirm_tv, confirm_pc, key = x.finish(their, i_am_tv=False)
            except ValueError:
                return
            link.pake = (confirm_tv, key, self.pair_fails[-1])
            await ws.send(json.dumps({"pake": x.public.hex(), "ok": confirm_pc.hex()}))
            if pairing.expired():  # last try used up: the next attempt gets a new code
                self.pairing = None
        elif "ok" in msg and link.pake is not None:
            confirm_tv, key, attempt = link.pake
            link.pake = None
            if not hmac.compare_digest(securelink.unhex(msg["ok"], 32) or b"", confirm_tv):
                return
            if attempt in self.pair_fails:
                self.pair_fails.remove(attempt)
            self.paired[link.tv_id.hex()] = {"key": key.hex(), "address": link.peer,
                                             "paired": time.strftime("%Y-%m-%d %H:%M:%S")}
            save_paired(self.paired)
            log.info("paired with the TV at %s", link.peer)
            self.end_pairing()
        elif "auth" in msg:
            entry = self.paired.get(link.tv_id.hex())
            if entry is None:
                return
            base = securelink.session_base(bytes.fromhex(entry["key"]), link.sid)
            if not hmac.compare_digest(securelink.unhex(msg["auth"], 32) or b"",
                                                  securelink.proof(base, "tv")):
                log.warning("TV at %s failed to sign in (wrong pairing key)", link.peer)
                await ws.send(json.dumps({"sec": "pair" if self.start_pairing() else "locked"}))
                return
            await ws.send(json.dumps({"auth": securelink.proof(base, "pc").hex()}))
            link.channel = securelink.Channel(base, i_am_tv=False)
            if entry.get("address") != link.peer:
                entry["address"] = link.peer
                save_paired(self.paired)
            self.signed_in(ws, link, link.hello)

    def signed_in(self, ws, link, hello):
        link.ready = True
        self.tvs[ws] = link.peer
        app = hello.get("app")
        log.info("%s connected from %s (%s %s%s, %s)", CONTROLLER_APPS[app], link.peer, app, hello.get("v"),
                 f", {hello['ua']}" if hello.get("ua") and app != "padthru-tv" else "",
                 "paired, encrypted" if link.channel else "NOT encrypted")
        self.on_change()
        if app == "padthru-tv" and (link.channel is not None or not self.require_pairing):
            asyncio.ensure_future(self.offer_app(ws))
        if app == "padthru-tv":
            asyncio.ensure_future(self.send(ws, {"mic": int(self.mic_enabled)}))

    async def offer_app(self, ws):
        """Tells a signed-in TV which TV app version this PC has; it asks for it if it runs another."""
        bundle = app_bundle(self.tv_app)
        if bundle is not None and ws in self.links:
            await self.send(ws, {"app": {"v": bundle["v"], "h": bundle["h"]}})

    async def send_app(self, ws, link):
        bundle = app_bundle(self.tv_app)
        if bundle is None:
            return
        log.info("sending TV app %s (%s, %d KB) to %s", bundle["v"], bundle["h"][:12],
                 len(json.dumps(bundle)) // 1024, link.peer)
        await self.send(ws, {"appb": bundle})

    # status for the tray
    def status_text(self):
        if self.pairing_pin():
            return f"Pairing: type {self.pairing.pin[:3]} {self.pairing.pin[3:]} on the TV"
        if self.desk_pads:
            return (f"Paused: {', '.join(self.desk_pads)} {'are' if len(self.desk_pads) > 1 else 'is'} "
                    "plugged into this PC")
        if not self.tvs:
            return "Waiting for the TV app"
        live = [p for p in self.pads.values() if p.ws is not None]
        tv = next(iter(self.tvs.values()))
        kinds = sorted({KIND_NAMES[p.kind] for p in live if p.kind})
        return (f"TV connected ({tv}), {len(live)} controller{'s' if len(live) != 1 else ''}"
                + (f" ({', '.join(kinds)})" if kinds else ""))

    def pad_driver_ok(self):
        """False on Windows while the ViGEmBus driver is missing (controllers can't be created)."""
        ok = getattr(self.backend, "available", None)
        return True if ok is None else bool(ok())

    def get_pad(self, idx):
        if idx not in self.pads:
            self.pads[idx] = Pad(idx, self)
        return self.pads[idx]

    def ready(self, pad):
        """Make sure the pad has the right virtual controller; False if it can't be created now."""
        try:
            pad.ensure_device()
            return True
        except Exception as e:  # noqa: BLE001
            now = time.monotonic()
            if now - self.pad_error_at > 5:
                self.pad_error_at = now
                log.error("cannot create virtual controller %d: %s", pad.idx, e)
            return False

    def set_pad_mode(self, mode):
        """Change which controller the PC sees (any thread). Existing controllers are replaced."""
        if mode not in PAD_MODES:
            return
        self.pad_mode = mode
        log.info("controller type: %s", PAD_MODES[mode])

        def apply():
            for p in self.pads.values():
                if p.device is not None:
                    self.ready(p)
            self.on_change()

        if self.loop is not None:
            self.loop.call_soon_threadsafe(apply)

    def set_step_aside(self, on):
        """Turn stepping aside for controllers plugged into this PC on or off (any thread)."""
        self.step_aside = bool(on)
        log.info("step aside when a controller is plugged into this PC: %s", "on" if on else "off")
        if self.loop is not None and not on:
            self.loop.call_soon_threadsafe(self.set_desk_pads, [])

    def set_desk_pads(self, names):
        """Record which controllers are plugged into this PC (event loop thread). When the
        first one appears, the virtual controllers are unplugged; the TV's next input
        creates them again once the last one is gone."""
        names = sorted(set(names))
        if names == self.desk_pads:
            return
        before, self.desk_pads = self.desk_pads, names
        if names and not before:
            log.info("%s plugged into this PC: virtual controllers unplugged, TV input ignored until it's gone",
                     ", ".join(names))
            for p in self.pads.values():
                p.close()
        elif not names:
            log.info("%s: the TV's controllers work again", "no controller plugged into this PC any more"
                     if self.step_aside else "stepping aside turned off")
        self.on_change()

    async def desk_watch(self):
        """Look for controllers plugged into this PC every few seconds."""
        find = getattr(self.backend, "real_controllers", None)
        if find is None:
            return
        while not self.stop_event.is_set():
            names = []
            if self.step_aside:
                try:
                    names = await self.loop.run_in_executor(None, find)
                except Exception as e:  # noqa: BLE001
                    now = time.monotonic()
                    if now - self.desk_error_at > 300:
                        self.desk_error_at = now
                        log.error("cannot look for controllers plugged into this PC: %s", e)
            if self.step_aside:  # it may have been switched off while looking
                self.set_desk_pads(names)
            try:
                await asyncio.wait_for(self.stop_event.wait(), DESK_CHECK_EVERY)
            except asyncio.TimeoutError:
                pass

    async def handler(self, ws):
        import websockets
        peer = ws.remote_address[0] if getattr(ws, "remote_address", None) else "?"
        link = self.links[ws] = Link(peer)
        try:
            async for raw in ws:
                if isinstance(raw, (bytes, bytearray)):
                    if link.channel is not None:
                        raw = link.channel.open(raw)
                        if raw is None:
                            continue  # forged, damaged or replayed
                    elif not link.ready:
                        continue
                    if raw[:1] == b"\x01":
                        self.mic_frame(ws, raw)
                        continue
                    if link.channel is None:
                        continue  # plain JSON comes as text
                elif link.channel is not None:
                    continue      # signed in: only encrypted messages count
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if not link.ready:
                    await self.handshake(ws, link, msg)
                    continue
                if "hello" in msg:
                    continue
                if "ping" in msg:
                    await self.send(ws, {"pong": msg["ping"]})
                    continue
                if "log" in msg:
                    log.info("tv: %s", str(msg["log"])[:500])
                    continue
                if "probe" in msg:
                    write_probe(peer, msg["probe"])
                    continue
                if "getapp" in msg:
                    # the TV runs what it gets: only over the encrypted link, unless pairing is off
                    if link.app == "padthru-tv" and (link.channel is not None or not self.require_pairing):
                        await self.send_app(ws, link)
                    continue
                if "micst" in msg:
                    if isinstance(msg["micst"], dict):
                        self.mic_tv = {k: msg["micst"].get(k) for k in ("on", "rate", "dev", "err")}
                        if not self.mic_tv.get("on") and self.mic_owner is ws:
                            self.stop_mic()
                        self.on_change()
                    continue
                if "micset" in msg:
                    self.set_mic_enabled(bool(msg["micset"]), save=True)
                    continue
                if any(k in msg for k in ("kb", "mm", "mb", "mw", "kr")):
                    self.keyboard_mouse(ws, msg)
                    continue
                idx = msg.get("i")
                if not isinstance(idx, int) or not 0 <= idx <= 3:
                    continue
                pad = self.get_pad(idx)
                if msg.get("gone"):
                    pad.release()
                    if pad.ws is ws:
                        pad.ws = None
                    self.on_change()
                    continue
                if isinstance(msg.get("id"), str) and msg["id"]:
                    pad.tv_id = msg["id"][:200]
                    if (idx, pad.tv_id) not in self.seen_ids:
                        self.seen_ids.add((idx, pad.tv_id))
                        log.info("controller %d: %s (mapping %s)", idx, pad.tv_id, msg.get("m"))
                if self.desk_pads:
                    continue  # a controller is plugged into this PC: stay out of its way
                if not self.ready(pad):
                    continue
                if pad.ws is not ws:
                    pad.ws = ws
                    pad.tell_tv()
                    self.on_change()
                b, a = msg.get("b") or [], msg.get("a") or []
                if not isinstance(b, list) or not isinstance(a, list):
                    continue
                if self.debug:
                    state = (tuple(i for i, v in enumerate(b) if clamp(v, 0, 1) > 0.5),
                             tuple(round(clamp(v), 1) for v in a[:4]))
                    if state != pad.debug_state:
                        pad.debug_state = state
                        log.info("controller %d buttons=%s sticks=%s", idx, state[0], state[1])
                pad.apply(b, a, parse_extra(msg))
        except websockets.ConnectionClosed:
            pass
        finally:
            self.links.pop(ws, None)
            if self.tvs.pop(ws, None) is not None:
                log.info("TV disconnected (%s)", peer)
            for p in self.pads.values():
                if p.ws is ws:
                    p.ws = None
                    p.release()
            if self.kbm_owner is ws:
                self.release_kbm()
            if self.mic_owner is ws:
                self.stop_mic()
                self.mic_tv = {}
            self.on_change()

    def keyboard_mouse(self, ws, msg):
        """Keyboard and mouse plugged into the TV:
        {"kb": [code, 1|0]}   a key (KeyboardEvent.code) went down / up
        {"mm": [dx, dy]}      relative mouse movement in pixels
        {"mb": [button, 1|0]} mouse button (MouseEvent.button) down / up
        {"mw": [dy, dx]}      wheel, in notches (+dy = towards the user)
        {"kr": 1}             release every key and button (the TV left keyboard/mouse mode)"""
        if not self.kbm_enabled or self.desk_pads:
            now = time.monotonic()
            if now - self.kbm_ignored_at > 30:
                self.kbm_ignored_at = now
                log.info("keyboard/mouse from the TV ignored: %s", "turned off in the control panel" if not self.kbm_enabled
                         else "paused for the controller plugged into this PC")
            return
        if self.kbm is None:
            try:
                self.kbm = (self.kbm_factory or load_kbm())()
                log.info("virtual keyboard and mouse created")
            except Exception as e:  # noqa: BLE001
                now = time.monotonic()
                if now - self.kbm_error_at > 5:
                    self.kbm_error_at = now
                    log.error("cannot create the virtual keyboard and mouse: %s", e)
                return
        self.kbm_owner = ws
        kbm = self.kbm
        st = self.kbm_stats
        if not any(st.values()):
            log.info("keyboard/mouse: input from the TV is arriving")
        try:
            kb = msg.get("kb")
            if isinstance(kb, list) and len(kb) == 2 and isinstance(kb[0], str):
                kbm.key(kb[0][:32], bool(kb[1]))
                st["keys"] += bool(kb[1])
                if self.debug:
                    log.info("key %s %s", kb[0][:32], "down" if kb[1] else "up")
            mm = msg.get("mm")
            if isinstance(mm, list) and len(mm) == 2:
                kbm.move(*self.scale_move(as_int(mm[0], 4000), as_int(mm[1], 4000)))
                st["moves"] += 1
            mb = msg.get("mb")
            if isinstance(mb, list) and len(mb) == 2:
                kbm.button(as_int(mb[0], 9), bool(mb[1]))
                st["clicks"] += bool(mb[1])
            mw = msg.get("mw")
            if isinstance(mw, list) and mw:
                kbm.wheel(as_int(mw[0], 20), as_int(mw[1], 20) if len(mw) > 1 else 0)
                st["wheel"] += 1
            if msg.get("kr"):
                kbm.release_all()
                self.kbm_summary()
        except Exception as e:  # noqa: BLE001
            log.error("keyboard/mouse input failed: %s", e)

    def scale_move(self, dx, dy):
        """TV mouse movement to PC movement at the chosen speed, keeping the fractions."""
        out = []
        for i, d in enumerate((dx, dy)):
            total = d * self.mouse_speed + self.mouse_rest[i]
            whole = int(total)            # toward zero
            self.mouse_rest[i] = total - whole
            out.append(whole)
        return out

    def set_mouse_speed(self, speed):
        self.mouse_speed = clamp_speed(speed)
        self.mouse_rest = [0.0, 0.0]
        log.info("mouse speed: %g", self.mouse_speed)

    def kbm_summary(self):
        """One log line per keyboard/mouse session: what arrived and whether Windows took it."""
        st = self.kbm_stats
        fails = getattr(self.kbm, "failures", 0)
        line = "keyboard/mouse session: %d keys, %d mouse moves, %d clicks, %d wheel" % (
            st["keys"], st["moves"], st["clicks"], st["wheel"])
        if fails:
            log.warning("%s; Windows refused %d inputs (error %s: a program running as administrator "
                        "is in front, or the lock screen)", line, fails, getattr(self.kbm, "last_error", "?"))
            self.kbm.failures = 0
        else:
            log.info(line)
        self.kbm_stats = dict.fromkeys(st, 0)

    def release_kbm(self):
        if self.kbm is not None:
            try:
                self.kbm.release_all()
            except Exception:  # noqa: BLE001
                pass
            if any(self.kbm_stats.values()):
                self.kbm_summary()
        self.kbm_owner = None

    def set_kbm_enabled(self, on):
        """Turn keyboard and mouse from the TV on or off (any thread)."""
        self.kbm_enabled = bool(on)
        log.info("keyboard and mouse from the TV: %s", "on" if on else "off")
        if self.loop is not None and not on:
            self.loop.call_soon_threadsafe(self.release_kbm)

    # ------------------------------------------------ microphone (mic.py)

    def mic_frame(self, ws, data):
        if not self.mic_enabled:
            return
        if self.mic is None:
            try:
                if self.mic_factory is not None:
                    self.mic = self.mic_factory()
                else:
                    import mic
                    self.mic = mic.MicSink(self.mic_device)
            except Exception as e:  # noqa: BLE001
                log.error("microphone unavailable: %s", e)
                self.mic_enabled = False
                return
        self.mic_owner = ws
        self.mic.feed(data)
        self.check_mic_live()

    def check_mic_live(self):
        live = self.mic is not None and self.mic.live()
        if live != self.mic_live:
            self.mic_live = live
            self.on_change()

    def stop_mic(self):
        self.mic_owner = None
        if self.mic is not None:
            self.mic.close()

    def mic_status(self):
        """(short text, ok) for the control panel."""
        m, tv = self.mic, self.mic_tv
        if not self.mic_enabled:
            return "Off. Turn on to use the headset plugged into the TV", None
        if not self.tvs:
            return "On. Waiting for the TV", None
        if tv.get("err"):
            return f"TV: {tv['err']}"[:80], False
        if m is not None and m.error:
            return ("Install VB-CABLE, then pick \"CABLE Output\" as your mic" if m.no_cable else m.error[:80]), False
        if m is not None and m.live():
            return "Live: pick \"CABLE Output\" as your mic" + (f" · {tv['dev']}" if tv.get("dev") else ""), True
        if tv.get("on"):
            return "Starting…", None
        return "On. Waiting for the TV's microphone", None

    def set_mic_enabled(self, on, save=True):
        """Turn the microphone from the TV on or off (any thread); tells every TV app."""
        on = bool(on)
        self.mic_enabled = on
        if save:
            save_settings(mic=on)
        log.info("microphone from the TV: %s", "on" if on else "off")

        def apply():
            if not on:
                self.stop_mic()
            for ws, link in list(self.links.items()):
                if link.ready and link.app == "padthru-tv":
                    asyncio.ensure_future(self.send(ws, {"mic": int(on)}))
            self.on_change()
        if self.loop is not None:
            try:
                if asyncio.get_running_loop() is self.loop:
                    apply()
                    return
            except RuntimeError:
                pass
            self.loop.call_soon_threadsafe(apply)

    async def watchdog(self):
        while not self.stop_event.is_set():
            try:
                await asyncio.wait_for(self.stop_event.wait(), 0.2)
            except asyncio.TimeoutError:
                pass
            now = time.monotonic()
            for p in self.pads.values():
                if p.active and now - p.last > STALE_AFTER:
                    p.release()
            self.check_mic_live()

    async def discovery(self, path, request_headers):
        """Plain HTTP GET /padthru answers the TV's network search.

        The TV searches with ordinary HTTP requests because its browser deliberately
        slows down WebSocket attempts after many failures (port-scan protection).
        """
        if path.split("?")[0] == "/padthru" and "upgrade" not in request_headers.get("Connection", "").lower():
            body = json.dumps({"padthru": 1, "v": VERSION, "name": socket.gethostname()}).encode()
            return (200, [("Content-Type", "application/json"), ("Access-Control-Allow-Origin", "*"),
                          ("Cache-Control", "no-store")], body)
        return None

    async def main(self, started):
        import websockets
        self.loop = asyncio.get_running_loop()
        self.stop_event = asyncio.Event()
        try:
            server = await websockets.serve(self.handler, "0.0.0.0", self.port, ping_interval=5,
                                            ping_timeout=5, max_size=65536, compression=None,
                                            process_request=self.discovery)
        except OSError as e:
            started["error"] = e
            started["event"].set()
            return
        log.info("%s %s listening on port %d (%s, controller type: %s), addresses: %s", APP, VERSION,
                 self.port, self.backend.describe(), self.pad_mode, ", ".join(local_addresses()) or "unknown")
        started["event"].set()
        desk = asyncio.ensure_future(self.desk_watch())
        await self.watchdog()
        desk.cancel()
        server.close()
        await server.wait_closed()
        for p in self.pads.values():
            p.close()
        self.stop_mic()
        log.info("%s stopped", APP)

    def stop(self):
        if self.loop and self.stop_event:
            self.loop.call_soon_threadsafe(self.stop_event.set)


# ---------------------------------------------------------------- tray (Windows)

PIN_WINDOW_TITLE = "Izaton pairing"


def _monitors():
    """Work areas (left, top, right, bottom) of every monitor, primary first. [] if unknown."""
    import ctypes
    from ctypes import wintypes
    found = []

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                   wintypes.LPARAM)

    def each(hmon, hdc, rect, data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcWork
            entry = (r.left, r.top, r.right, r.bottom)
            if info.dwFlags & 1:  # MONITORINFOF_PRIMARY
                found.insert(0, entry)
            else:
                found.append(entry)
        return True

    try:
        ctypes.windll.user32.EnumDisplayMonitors(None, None, proc_type(each), 0)
    except Exception:  # noqa: BLE001
        return []
    return found


def show_pin_windows(icon, pin):
    """Shows the pairing code in a message box on every monitor, on top of other windows (the TV
    may be any of them, and Windows often keeps a new box behind the window in front), or closes them."""
    Bridge.show_pin_in_log(pin)
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    # close the boxes of an earlier code (the code changed or the TV is paired)
    for i in range(16):
        hwnd = user32.FindWindowW(None, PIN_WINDOW_TITLE + ("" if i == 0 else f" ({i + 1})"))
        if hwnd:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    if not pin:
        return
    try:
        icon.notify(f"Type {pin[:3]} {pin[3:]} on your TV", "Izaton pairing code")
    except Exception:  # noqa: BLE001
        pass
    screens = _monitors() or [None]
    text = (f"A TV wants to pair with this PC.\n\nType this code on the TV:\n\n        {pin[:3]} {pin[3:]}\n\n"
            f"It's valid for {int(PAIRING_VALID // 60)} minutes. If you didn't start this, ignore it.")

    def box(i, screen):
        title = PIN_WINDOW_TITLE + ("" if i == 0 else f" ({i + 1})")
        time.sleep(0.3)  # let the old boxes close first

        def place():  # move the box to the middle of its monitor and keep it in front
            for _ in range(50):
                hwnd = user32.FindWindowW(None, title)
                if hwnd:
                    rect = wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    w, h = rect.right - rect.left, rect.bottom - rect.top
                    x, y = rect.left, rect.top
                    if screen is not None:
                        x = screen[0] + (screen[2] - screen[0] - w) // 2
                        y = screen[1] + (screen[3] - screen[1] - h) // 2
                    # HWND_TOPMOST, SWP_NOSIZE | SWP_SHOWWINDOW
                    user32.SetWindowPos(hwnd, wintypes.HWND(-1), x, y, 0, 0, 0x0001 | 0x0040)
                    user32.SetForegroundWindow(hwnd)
                    user32.FlashWindow(hwnd, True)
                    return
                time.sleep(0.05)

        threading.Thread(target=place, daemon=True).start()
        # MB_ICONINFORMATION | MB_SYSTEMMODAL | MB_TOPMOST | MB_SETFOREGROUND
        user32.MessageBoxW(None, text, title, 0x40 | 0x1000 | 0x40000 | 0x10000)

    for i, screen in enumerate(screens[:16]):
        threading.Thread(target=box, args=(i, screen), daemon=True).start()


def enable_dpi_awareness():
    """Windows: draw the tray menu, the control panel and message boxes at the screen's real
    resolution. Without this, Windows scales them up as bitmaps at 125 % and more, so they look blurry."""
    import ctypes
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # per monitor v2 (Win10 1703+)
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per monitor (Windows 8.1+)
        return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


PAD_MODES_SHORT = {"auto": "Automatic", "xbox": "Xbox 360", "playstation": "PS4"}


def status_tr(bridge):
    """(title, detail, level) for the tray and the control panel; level is ok, wait or warn."""
    if bridge.pairing_pin():
        pin = bridge.pairing.pin
        return f"Pairing code: {pin[:3]} {pin[3:]}", "Type this code in Izaton on the TV", "wait"
    if bridge.desk_pads:
        return "Paused", f"{', '.join(bridge.desk_pads)} plugged into this PC; the TV waits its turn", "warn"
    if not bridge.tvs:
        return "Waiting for the TV", "Open the Izaton app on the TV", "wait"
    live = [p for p in bridge.pads.values() if p.ws is not None]
    tv = next(iter(bridge.tvs.values()))
    kinds = sorted({KIND_NAMES[p.kind] for p in live if p.kind})
    pads = (f"{len(live)} controller" + ("s" if len(live) != 1 else "") + (f" ({', '.join(kinds)})" if kinds else "")
            if live else "no controller")
    return "TV connected", f"{tv} · {pads}", "ok"


def right_click_opens_panel(icon):
    """pystray (Windows) shows the menu on a right click and runs the default item on a left click.
    With an empty menu a right click does nothing, so treat it as a left click: one screen for both."""
    handlers = getattr(icon, "_message_handlers", None)
    if not isinstance(handlers, dict):
        return
    for msg, fn in list(handlers.items()):
        if getattr(fn, "__name__", "") != "_on_notify":
            continue

        def on_notify(wparam, lparam, fn=fn):
            if lparam == 0x0205:  # WM_RBUTTONUP -> WM_LBUTTONUP
                lparam = 0x0202
            return fn(wparam, lparam)

        handlers[msg] = on_notify
        return


def run_tray(bridge):
    """The tray icon: a left click opens the control panel (panel.py), a right click a short menu."""
    import pystray
    from PIL import Image
    import panel as panel_mod
    import updater

    logo = os.path.join(BUNDLE, "assets", "padthru.png")
    image = Image.open(logo)
    # phase: nokey, checking, latest, available, confirm, downloading, error (shown in the control panel)
    upd = {"rel": None, "busy": False, "phase": "checking", "error": ""}
    holder = {}

    def in_thread(fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def changed():
        title, _, _ = status_tr(bridge)
        try:
            icon.title = f"{APP}: {title}"[:127]
            icon.update_menu()
        except Exception:  # noqa: BLE001
            pass
        if "panel" in holder:
            holder["panel"].refresh()

    def notify(text, title=APP):
        try:
            icon.notify(text, title)
        except Exception:  # noqa: BLE001
            pass

    # ---- settings
    def toggle_autostart():
        try:
            set_autostart(not autostart_enabled())
        except OSError as e:
            message_box(f"Could not change the startup setting:\n{e}", error=True)

    def set_pad_mode(mode):
        save_settings(pad=mode)
        bridge.set_pad_mode(mode)

    def set_mouse_speed(speed):
        save_settings(mouse_speed=speed)
        bridge.set_mouse_speed(speed)

    def toggle_step_aside():
        on = not bridge.step_aside
        save_settings(step_aside=on)
        bridge.set_step_aside(on)

    def toggle_kbm():
        on = not bridge.kbm_enabled
        save_settings(keyboard_mouse=on)
        bridge.set_kbm_enabled(on)

    def toggle_mic():
        bridge.set_mic_enabled(not bridge.mic_enabled)

    def mic_help():
        webbrowser.open(MIC_HELP_URL)

    def pad_help():
        webbrowser.open(PAD_HELP_URL)

    def forget_tvs():
        if message_box("Forget every TV paired with this PC?\n\nWhile pairing is on, each TV then has to pair "
                       "again with a new code.", yes_no=True):
            bridge.forget_tvs()

    def open_log():
        try:
            os.startfile(LOG_PATH)
        except OSError:
            pass

    def open_probe():
        try:
            os.startfile(PROBE_PATH)
        except OSError:
            message_box(f"No TV test results yet. Open {APP} on the TV and run one of the Tests.")

    def quit_app():
        if "panel" in holder:
            holder["panel"].stop()
        bridge.stop()
        icon.stop()

    # ---- updates (updater.py)
    def set_token():
        """Asks for the GitHub key the private repository's downloads need. True if one was saved."""
        if not message_box(f"{APP} downloads its updates from your private GitHub repository, so it needs "
                           "a key that can only read it. This is needed once.\n\n"
                           "Yes opens GitHub with everything filled in: under 'Repository access' pick "
                           "'Only select repositories' and choose samsungizaton, then press 'Generate token' "
                           "and copy the key (github_pat_...).\n\nOpen GitHub now?", yes_no=True):
            return False
        webbrowser.open(updater.TOKEN_PAGE)
        token = updater.ask_token(APP)
        if not token:
            return False
        save_settings(update_token=token)
        log.info("update key saved")
        return True

    def set_phase(phase, error=""):
        upd["phase"], upd["error"] = phase, error
        changed()

    def check_updates(manual=False):
        """Asks GitHub for a newer build; the answer shows in the control panel (no dialogs)."""
        token = load_settings().get("update_token")
        if not token:
            set_phase("nokey")
            return
        if upd["busy"]:
            return
        set_phase("checking")
        try:
            rel = updater.check(token)
        except updater.UpdateError as e:
            log.warning("update check: %s", e)
            set_phase("error", f"Couldn't check: {e}")
            return
        new = rel is not None and (upd["rel"] or {}).get("build") != rel["build"]
        upd["rel"] = rel
        if rel is None:
            log.info("update check: build %d is the newest", updater.BUILD)
            set_phase("latest")
            return
        log.info("update available: %s (this is build %d)", rel["tag"], updater.BUILD)
        set_phase("available")
        if new and not manual:
            notify(f"Build {rel['build']} is ready. Click the Izaton icon to install it.", f"{APP} update")

    def install_update():
        rel = upd["rel"]
        if rel is None or upd["busy"]:
            return
        if not getattr(sys, "frozen", False):
            set_phase("error", f"Build {rel['build']} is out. This copy runs from source: use git pull.")
            return
        exe = sys.executable
        if updater.in_temp_dir(exe):
            set_phase("error", "Izaton runs from a ZIP/temp folder. Extract it first.")
            message_box(TEMP_COPY_TEXT, error=True)
            return
        upd["busy"] = True
        set_phase("downloading")
        try:
            new = updater.download(rel, load_settings().get("update_token") or "", os.path.splitext(exe)[0] + ".new.exe")
            updater.swap_in(new, exe)
            # Remembered so that a later start can tell when an old Izaton.exe runs instead:
            # another copy, or this file put back by antivirus (updater.startup_check).
            save_settings(installed={"path": exe, "build": rel["build"]})
            log.info("updated %s to %s, restarting", exe, rel["tag"])
            updater.relaunch(exe, ["--updated"])
        except (updater.UpdateError, OSError) as e:
            upd["busy"] = False
            log.error("update failed: %s", e)
            set_phase("error", f"Update failed: {e}")
            return
        quit_app()

    def update_ask():
        if upd["rel"] and not upd["busy"]:
            set_phase("confirm")

    def update_cancel():
        if upd["phase"] == "confirm":
            set_phase("available")

    def add_key():
        if set_token():
            check_updates(True)

    def update_clicked():  # the fallback right-click menu (no control panel)
        if upd["rel"]:
            install_update()
        else:
            check_updates(True)

    def update_menu_label(item=None):
        if upd["busy"]:
            return "Updating…"
        rel = upd["rel"]
        return f"Update to build {rel['build']}" if rel else "Check for updates"

    def auto_check():
        time.sleep(3)  # at start, then every 6 hours
        while True:
            if not upd["busy"]:
                check_updates(False)
            time.sleep(6 * 3600)

    def update_card():
        """(text, small line, buttons) for the panel's update card; buttons are (label, action, primary)."""
        rel, phase, build = upd["rel"], upd["phase"], updater.BUILD or "dev"
        n = rel["build"] if rel else "?"
        if phase == "nokey":
            return "Updates need a key", "A one-time read-only GitHub key", [("Add key", "add_key", True)]
        if phase == "checking":
            return "Checking for updates…", f"This is build {build}", []
        if phase == "latest":
            return "You're on the latest version", f"Build {build}", [("Check", "update_check", False)]
        if phase == "available":
            return f"Build {n} is available", f"You have build {build}", [("Update", "update_ask", True)]
        if phase == "confirm":
            return (f"Install build {n} now?", f"{APP} restarts by itself",
                    [("Cancel", "update_cancel", False), ("Install", "update_install", True)])
        if phase == "downloading":
            return f"Updating to build {n}…", f"{APP} restarts by itself in a moment", []
        err = upd["error"] or "Unknown error"
        return "Update problem", err if len(err) <= 44 else err[:43] + "…", [("Retry", "update_check", True)]

    # ---- the control panel (left click)
    def panel_state():
        title, detail, level = status_tr(bridge)
        mic_text, mic_ok = bridge.mic_status()
        pad_missing = not bridge.pad_driver_ok()
        build = updater.BUILD or "dev"
        update_text, update_sub, update_buttons = update_card()
        return {
            "version": f"Version {VERSION} · build {build}",
            "title": title, "detail": detail, "level": level,
            "ip": ", ".join(local_addresses()[:1]),
            "modes": [(m, PAD_MODES_SHORT.get(m, m)) for m in PAD_MODES], "pad_mode": bridge.pad_mode,
            "step_aside": bridge.step_aside, "kbm": bridge.kbm_enabled, "autostart": autostart_enabled(),
            "speeds": [(v, f"{v:g}×") for v in MOUSE_SPEEDS], "mouse_speed": bridge.mouse_speed,
            "mic": bridge.mic_enabled, "mic_text": mic_text, "mic_ok": mic_ok,
            "mic_help": bool(bridge.mic is not None and bridge.mic.no_cable) or not bridge.mic_enabled,
            "pad_missing": pad_missing,
            "pairing_required": bridge.require_pairing, "paired": len(bridge.paired),
            "update_text": update_text, "update_sub": update_sub, "update_buttons": update_buttons,
        }

    actions = {
        "set_pad_mode": set_pad_mode, "step_aside": toggle_step_aside, "kbm": toggle_kbm,
        "set_mouse_speed": set_mouse_speed,
        "mic": toggle_mic, "mic_help": mic_help, "pad_help": pad_help,
        "autostart": toggle_autostart, "forget_tvs": forget_tvs, "update_check": lambda: check_updates(True),
        "update_ask": update_ask, "update_cancel": update_cancel, "update_install": install_update, "add_key": add_key,
        "open_log": open_log, "open_probe": open_probe, "set_token": add_key,
        "help": lambda: webbrowser.open(REPO_URL), "quit": quit_app,
    }
    try:
        holder["panel"] = panel_mod.ControlPanel(panel_state, actions, logo)
        holder["panel"].start()
    except Exception as e:  # noqa: BLE001  (no tkinter: the right-click menu still has the essentials)
        log.warning("control panel unavailable: %s", e)

    def open_panel(icon, item):
        if "panel" in holder:
            holder["panel"].toggle()

    # ---- one screen: both clicks open the control panel. The menu only holds the (hidden) default
    # item a click runs. Without the panel (no tkinter) a small right-click menu is the fallback.
    if "panel" in holder:
        menu = pystray.Menu(pystray.MenuItem("Open control panel", open_panel, default=True, visible=False))
    else:
        menu = pystray.Menu(
            pystray.MenuItem(lambda item: "● " + status_tr(bridge)[0] + " · " + (", ".join(local_addresses()[:1]) or "no IP"),
                             None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Keyboard and mouse from the TV", lambda icon, item: toggle_kbm(), checked=lambda item: bridge.kbm_enabled),
            pystray.MenuItem("Microphone from the TV", lambda icon, item: toggle_mic(), checked=lambda item: bridge.mic_enabled),
            pystray.MenuItem(update_menu_label, lambda icon, item: in_thread(update_clicked), enabled=lambda item: not upd["busy"]),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Quit {APP}", lambda icon, item: quit_app()),
        )
    icon = pystray.Icon(APP, image, f"{APP}: waiting for the TV", menu)
    if "panel" in holder:
        right_click_opens_panel(icon)

    bridge.on_change = changed
    bridge.on_pin = lambda pin: show_pin_windows(icon, pin)

    def first_run():
        icon.visible = True
        if not os.path.exists(FIRST_RUN_FLAG):
            try:
                open(FIRST_RUN_FLAG, "w").close()
            except OSError:
                pass
            if message_box(f"{APP} is running in the system tray, next to the clock. Click its icon to open "
                           "the control panel.\n\nStart it automatically when you sign in to Windows?", yes_no=True):
                try:
                    set_autostart(True)
                except OSError:
                    pass
            changed()

    def setup(icon):
        migrate_autostart()
        first_run()
        threading.Thread(target=auto_check, daemon=True).start()

    icon.run(setup=setup)


# ---------------------------------------------------------------- entry point

def wait_for_port(port, secs=20.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        with socket.socket() as s:
            try:
                s.bind(("0.0.0.0", port))
                return
            except OSError:
                pass
        time.sleep(0.5)

TEMP_COPY_TEXT = (f"{APP} is running from a temporary folder, probably straight from inside the ZIP file. "
                  f"Windows deletes that copy, so updates made to it are lost and the old version opens again.\n\n"
                  f"Extract Izaton.exe to a normal folder (for example your Desktop or Documents), "
                  f"run it from there and update again.")


def check_exe_copy():
    """Run at start by the Windows exe. Logs which build runs from where and warns when an old
    Izaton.exe runs although a newer one exists (updater.startup_check). True if the newer one
    was started instead, and this one should quit."""
    import updater
    exe = sys.executable
    log.info("%s build %s started from %s", APP, updater.BUILD or "dev", exe)
    installed = load_settings().get("installed")
    what, newest = updater.startup_check(exe, updater.BUILD, installed)
    if what == "temp":
        log.warning("running from the temp folder (opened inside a ZIP?): updates won't stick")
        threading.Thread(target=message_box, args=(TEMP_COPY_TEXT,), name="temp-copy", daemon=True).start()
        return False
    if what == "reverted":
        log.warning("this file was updated to build %s but holds build %s again: antivirus rollback?",
                    newest["build"], updater.BUILD)
        text = (f"{APP} was updated to build {newest['build']}, but this file is build {updater.BUILD} again. "
                f"Something put the old file back, most likely your antivirus (Kaspersky can roll back "
                f"files it doesn't trust).\n\nAdd the folder\n{os.path.dirname(exe)}\nto your antivirus "
                f"exclusions (not just the file), then click Update again.")
        threading.Thread(target=message_box, args=(text,), name="reverted", daemon=True).start()
        return False
    if what == "other_copy":
        log.warning("a newer Izaton (build %s) is at %s; this old copy is build %s",
                    newest["build"], newest["path"], updater.BUILD)
        if message_box(f"This is an old copy of {APP} (build {updater.BUILD}):\n{exe}\n\n"
                       f"The updated one (build {newest['build']}) is here:\n{newest['path']}\n\n"
                       f"Open the updated one instead? (Then delete this old copy, or use the other "
                       f"one from now on.)", yes_no=True):
            try:
                updater.relaunch(newest["path"], [])
                return True
            except OSError as e:
                log.error("could not start %s: %s", newest["path"], e)
        return False
    if updater.BUILD and (not isinstance(installed, dict) or installed.get("path") != exe
                          or installed.get("build") != updater.BUILD):
        moved = isinstance(installed, dict) and installed.get("path") and not updater.same_path(installed["path"], exe)
        save_settings(installed={"path": exe, "build": updater.BUILD})  # the newest copy so far
        if moved and autostart_enabled():
            try:  # the Startup shortcut may still start the old copy: point it at this one
                set_autostart(True)
            except Exception as e:  # noqa: BLE001
                log.warning("start with Windows: could not update the shortcut: %s", e)
    return False


def main():
    ap = argparse.ArgumentParser(prog="padthru", description=f"{APP} {VERSION} PC app ({REPO_URL})")
    ap.add_argument("--console", action="store_true", help="Windows: no tray icon, log to the console")
    ap.add_argument("--debug", action="store_true", help="log every button and stick change")
    ap.add_argument("--pad", choices=list(PAD_MODES),
                    help="which controller the PC sees: auto (default: PlayStation controllers become a "
                         "DualShock 4, others an Xbox 360 controller), xbox or playstation")
    ap.add_argument("--step-aside", choices=["on", "off"],
                    help="while a controller is plugged into this PC itself, unplug the virtual controllers "
                         "and ignore the TV, so games see only that one (default: on)")
    ap.add_argument("--forget-tvs", action="store_true",
                    help="forget every paired TV and quit (each TV then pairs again with a new code)")
    ap.add_argument("--require-pairing", action="store_true",
                    help="pair each TV with a code shown on this PC and encrypt the link (off by default for now)")
    ap.add_argument("--allow-unpaired", action="store_true",
                    help="also accept old TV/box apps that can't pair. UNENCRYPTED: anyone on your network "
                         "could send controller input. For testing only")
    ap.add_argument("--tv-app", metavar="FOLDER",
                    help="send the TV app from this folder (a copy of tv/) to paired TVs instead of the built-in one")
    ap.add_argument("--port", type=int, default=PORT, help=f"TCP port (default {PORT}; the TV app expects {PORT})")
    ap.add_argument("--version", action="version", version=f"{APP} {VERSION}")
    ap.add_argument("--updated", action="store_true", help=argparse.SUPPRESS)  # started by the old exe after an update
    args = ap.parse_args()
    console = args.console or not IS_WINDOWS  # no tray on Linux: it runs as a service or in a terminal
    if IS_WINDOWS:
        enable_dpi_awareness()

    setup_logging(console=console)
    if args.forget_tvs:
        save_paired({})
        log.info("forgot all paired TVs (%s)", PAIRED_PATH)
        return 0
    if getattr(sys, "frozen", False) and IS_WINDOWS and not args.console and check_exe_copy():
        return 0  # the newer Izaton.exe was started instead of this old copy
    settings = load_settings()
    pad_mode = args.pad or settings.get("pad")
    if pad_mode not in PAD_MODES:
        pad_mode = "auto"
    step_aside = args.step_aside == "on" if args.step_aside else settings.get("step_aside", True) is not False

    try:
        backend = load_backend()
        backend.check()
    except Exception as e:  # noqa: BLE001
        log.error("%s", e)
        if not (IS_WINDOWS and hasattr(e, "help_url")):
            return 1
        # Windows without ViGEmBus: keep running (keyboard, mouse and microphone work); the control
        # panel shows a "Get ViGEmBus" link, the same way the microphone shows "Get VB-CABLE".
        if not args.console:
            text, url = f"{e}\n\nOpen the download page now?", e.help_url  # e is cleared after the except block
            threading.Thread(target=lambda: message_box(text, yes_no=True) and webbrowser.open(url),
                             name="vigem-help", daemon=True).start()

    guide = {k: settings.get(k) for k in ("guide_tap", "guide_hold", "guide_hold_seconds", "guide_passthrough")}
    if guide.get("guide_tap") or guide.get("guide_hold"):
        log.info("Guide/PS button actions: tap=%s hold=%s", guide.get("guide_tap") or "-", guide.get("guide_hold") or "-")
    allow_unpaired = args.allow_unpaired or settings.get("allow_unpaired") is True
    require_pairing = args.require_pairing or settings.get("require_pairing") is True
    if not require_pairing:
        log.info("pairing is OFF: TVs connect without a code, unencrypted (paired TVs stay encrypted). "
                 "Turn it on with --require-pairing or \"require_pairing\": true in %s", SETTINGS_PATH)
    bridge = Bridge(backend, args.port, args.debug, pad_mode, step_aside, guide, allow_unpaired, args.tv_app,
                    require_pairing)
    if args.updated:
        wait_for_port(args.port)  # the old exe may still be closing
    started = {"event": threading.Event(), "error": None}
    thread = threading.Thread(target=lambda: asyncio.run(bridge.main(started)), name="bridge", daemon=True)
    thread.start()
    started["event"].wait(10)
    if started["error"] is not None:
        log.error("cannot listen on port %d: %s", args.port, started["error"])
        message_box(f"{APP} could not start: port {args.port} is already in use.\n\n"
                    f"{APP} (or the original Padthru) is probably already running."
                    + (" Look for its icon next to the clock." if IS_WINDOWS else ""), error=True)
        return 1
    if getattr(sys, "frozen", False) and IS_WINDOWS:
        import updater
        updater.clean_up(sys.executable)
        if args.updated:
            log.info("%s updated: now build %s", APP, updater.BUILD)

    if console:
        if not IS_WINDOWS:
            signal.signal(signal.SIGTERM, lambda *_: bridge.stop())
        if sys.stdout is not None and sys.stdout.isatty():  # None in the windowed Izaton.exe
            print(f"{APP} {VERSION} is running. This PC: {', '.join(local_addresses()) or 'unknown'}. "
                  f"Open {APP} on the TV. Press Ctrl+C to quit.")
        try:
            while thread.is_alive():
                thread.join(0.5)
        except KeyboardInterrupt:
            bridge.stop()
            thread.join(3)
        return 0

    run_tray(bridge)
    thread.join(3)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Windows only: "Start with Windows" makes a Startup folder shortcut (pc/autostart_win.py),
removes it again, and moves an older build's Run registry entry to a shortcut.
APPDATA points at a temporary folder, so the real Startup folder is never touched.

    python -I tests/autostart_win.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pc"))

failures = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


if sys.platform != "win32":
    print("skipped: Windows only")
    sys.exit(0)

import winreg  # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
import autostart_win as aw  # noqa: E402

APP = "IzatonTest"
lnk = aw.link_path(APP + ".lnk")
check(aw.startup_dir().startswith(tmp), "Startup folder follows APPDATA")
check(not aw.enabled(APP), "off at first")

aw.set_enabled(True, APP)
check(os.path.isfile(lnk), "shortcut written")
data = open(lnk, "rb").read() if os.path.isfile(lnk) else b""
check(data[:4] == b"\x4c\x00\x00\x00", "it is a .lnk file")
check(aw.enabled(APP), "on after enabling")

# ask Windows where the shortcut points (the Shell, not our own code)
ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                     f"(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}').TargetPath"],
                    capture_output=True, text=True)
target, _ = aw.launch_target()
check(ps.stdout.strip().lower() == target.lower(), f"shortcut starts {target} (Windows says {ps.stdout.strip()!r})")

aw.set_enabled(False, APP)
check(not os.path.exists(lnk), "shortcut removed")
check(not aw.enabled(APP), "off after disabling")

# an older build's Run key entry moves to a shortcut
with winreg.CreateKey(winreg.HKEY_CURRENT_USER, aw.RUN_KEY) as k:
    winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, '"C:\\old\\Izaton.exe"')
check(aw.enabled(APP), "a Run key entry counts as on")
check(aw.migrate(APP), "migrate() moves it")
check(os.path.isfile(lnk), "shortcut written by migrate()")
check(aw._run_key_value(APP) is None, "Run key entry gone")
check(not aw.migrate(APP), "nothing more to move")
aw.set_enabled(False, APP)

# same from another thread with COM already set up (the tray's thread may have done that)
import ctypes  # noqa: E402
import threading  # noqa: E402

err = []


def other():
    ctypes.windll.ole32.CoInitializeEx(None, 0)  # multithreaded apartment
    try:
        aw.set_enabled(True, APP)
    except Exception as e:  # noqa: BLE001
        err.append(e)


t = threading.Thread(target=other)
t.start()
t.join()
check(not err and os.path.isfile(lnk), f"works on a thread with COM already set up {err or ''}")
aw.set_enabled(False, APP)

print("\n%d failure(s)" % len(failures) if failures else "\nall passed")
sys.exit(1 if failures else 0)

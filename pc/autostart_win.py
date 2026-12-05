"""Start with Windows, through a shortcut in the user's Startup folder.

Izaton used to write its path to HKCU\\...\\CurrentVersion\\Run. An unsigned program that adds
itself to the Run key is a classic persistence pattern, and Kaspersky deleted Izaton.exe the
moment it did (Dec 2026). A shortcut in
%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup is what installers and ordinary
apps use, it shows up in Task Manager's Startup tab the same way, and the user can see and
delete it in Explorer.

The shortcut is made with the Windows Shell's own ShellLink COM object, called through ctypes
(no pywin32, no PowerShell or script host started in the background, which antivirus software
dislikes even more). Only the Python standard library is used.
"""
import ctypes
import os
import sys
from ctypes import wintypes

LINK_NAME = "Izaton.lnk"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_dir():
    appdata = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def link_path(name=LINK_NAME):
    return os.path.join(startup_dir(), name)


class GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        h = text.strip("{}").replace("-", "")
        self.d1, self.d2, self.d3 = int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16)
        self.d4[:] = bytes.fromhex(h[16:32])


CLSID_ShellLink = "{00021401-0000-0000-C000-000000000046}"
IID_IShellLinkW = "{000214F9-0000-0000-C000-000000000046}"
IID_IPersistFile = "{0000010B-0000-0000-C000-000000000046}"
CLSCTX_INPROC_SERVER = 1
COINIT_APARTMENTTHREADED = 2
RPC_E_CHANGED_MODE = -2147417850  # 0x80010106: COM already set up on this thread another way

# vtable slots (IUnknown takes 0-2)
SL_SET_DESCRIPTION, SL_SET_WORKING_DIRECTORY, SL_SET_ARGUMENTS, SL_SET_ICON_LOCATION, SL_SET_PATH = 7, 9, 11, 17, 20
PF_SAVE = 6
UNK_QUERY_INTERFACE, UNK_RELEASE = 0, 2


def _method(obj, slot, *argtypes):
    """The COM method in `slot` of obj's vtable, as a callable that takes obj first."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)
    return proto(vtbl[slot])


def make_shortcut(path, target, args="", workdir=None, description="", icon=None):
    """Write a .lnk at `path` that starts `target`. Raises OSError on failure."""
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long  # not HRESULT: RPC_E_CHANGED_MODE is fine here
    hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    owns_com = hr >= 0
    if hr < 0 and hr != RPC_E_CHANGED_MODE:
        raise OSError(f"CoInitializeEx failed (0x{hr & 0xFFFFFFFF:08X})")
    link = ctypes.c_void_p()
    pfile = ctypes.c_void_p()
    try:
        ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.HRESULT
        ole32.CoCreateInstance(ctypes.byref(GUID(CLSID_ShellLink)), None, CLSCTX_INPROC_SERVER,
                               ctypes.byref(GUID(IID_IShellLinkW)), ctypes.byref(link))
        _method(link, SL_SET_PATH, wintypes.LPCWSTR)(link, target)
        if args:
            _method(link, SL_SET_ARGUMENTS, wintypes.LPCWSTR)(link, args)
        _method(link, SL_SET_WORKING_DIRECTORY, wintypes.LPCWSTR)(link, workdir or os.path.dirname(target))
        if description:
            _method(link, SL_SET_DESCRIPTION, wintypes.LPCWSTR)(link, description)
        if icon:
            _method(link, SL_SET_ICON_LOCATION, wintypes.LPCWSTR, ctypes.c_int)(link, icon, 0)
        _method(link, UNK_QUERY_INTERFACE, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
            link, ctypes.byref(GUID(IID_IPersistFile)), ctypes.byref(pfile))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _method(pfile, PF_SAVE, wintypes.LPCWSTR, wintypes.BOOL)(pfile, path, True)
    finally:
        for obj in (pfile, link):
            if obj:
                _method(obj, UNK_RELEASE)(obj)
        if owns_com:
            ole32.CoUninitialize()


def launch_target():
    """(program, arguments) that start this Izaton: the exe itself, or pythonw + this script."""
    if getattr(sys, "frozen", False):
        return sys.executable, ""
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "padthru.py")
    return (pyw if os.path.exists(pyw) else sys.executable), f'"{script}"'


def _run_key_value(app):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, app)[0]
    except OSError:
        return None


def _remove_run_key(app):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, app)
        return True
    except OSError:
        return False


def enabled(app="Izaton"):
    return os.path.exists(link_path(app + ".lnk")) or bool(_run_key_value(app))


def set_enabled(on, app="Izaton"):
    path = link_path(app + ".lnk")
    if on:
        target, args = launch_target()
        make_shortcut(path, target, args, description=f"{app}: game controller, keyboard and mouse from the TV",
                      icon=target if getattr(sys, "frozen", False) else None)
        _remove_run_key(app)  # the old way (only after the shortcut is there); never written again
    else:
        _remove_run_key(app)
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def migrate(app="Izaton"):
    """An older Izaton wrote itself to the Run key: move that to a Startup shortcut.
    Returns True when something was moved."""
    if not _run_key_value(app):
        return False
    try:
        set_enabled(True, app)
    except OSError:
        return False  # the Run key value stays, so the setting isn't lost
    return True

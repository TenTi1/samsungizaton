"""Izaton.exe updates itself from the repository's GitHub releases.

Every merge into main publishes a release named "build-N" (.github/workflows/release.yml)
with Izaton.exe, Izaton.wgt and SHA256SUMS.txt. The exe knows its own N (build_info.py,
written by tools/build.ps1). Updating: download the newer Izaton.exe, check its SHA-256
against SHA256SUMS.txt, rename the running exe to Izaton.old.exe (Windows allows renaming
a running exe, not overwriting it), put the new one in its place and start it.

The repository is private, so GitHub wants a token: a fine-grained personal access token
that can only read this repository's contents, saved in settings.json ("update_token").
The new exe also brings the new TV app, which the TV then picks up by itself (tv/boot.js).
"""
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

REPO = "TenTi1/samsungizaton"
API = "https://api.github.com/repos/" + REPO
ASSET = "Izaton.exe"
SUMS = "SHA256SUMS.txt"
# GitHub's page for a new token, filled in: read-only access to repository contents.
TOKEN_PAGE = ("https://github.com/settings/personal-access-tokens/new?" + urllib.parse.urlencode({
    "name": "Izaton updates", "description": "Izaton.exe downloads its updates (read-only)",
    "target_name": REPO.split("/")[0], "expires_in": "365", "contents": "read"}))
TIMEOUT = 30

try:
    from build_info import BUILD  # written by tools/build.ps1 (the release build's run number)
except ImportError:
    BUILD = 0  # a build from source: any release counts as newer


class UpdateError(Exception):
    pass


def build_of(tag):
    m = re.fullmatch(r"build-(\d+)", tag or "")
    return int(m.group(1)) if m else 0


def _get(url, token, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "Accept": accept,
                                               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Izaton-updater"})
    try:
        return urllib.request.urlopen(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise UpdateError("GitHub refused the update key (expired or wrong). Enter a new one.") from e
        if e.code == 404:
            raise UpdateError("No release found, or the update key can't read " + REPO + ".") from e
        raise UpdateError(f"GitHub answered {e.code}.") from e
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"Can't reach GitHub: {getattr(e, 'reason', e)}") from e


def latest(token):
    """The newest release: {"build", "tag", "exe": asset, "sums": asset, "url", "notes"}."""
    with _get(API + "/releases/latest", token) as r:
        rel = json.load(r)
    assets = {a.get("name"): a for a in rel.get("assets") or []}
    if ASSET not in assets or SUMS not in assets:
        raise UpdateError(f"The newest release ({rel.get('tag_name')}) has no {ASSET}.")
    return {"build": build_of(rel.get("tag_name")), "tag": rel.get("tag_name"), "exe": assets[ASSET],
            "sums": assets[SUMS], "url": rel.get("html_url"), "notes": (rel.get("body") or "")[:400]}


def check(token):
    """The newest release if it's newer than this exe, else None."""
    rel = latest(token)
    return rel if rel["build"] > BUILD else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _download(asset, token):
    """An asset's bytes. GitHub answers with a redirect to a signed URL, which must be
    fetched without the token (the storage server refuses requests that carry one)."""
    req = urllib.request.Request(asset["url"], headers={"Authorization": "Bearer " + token,
                                                         "Accept": "application/octet-stream",
                                                         "User-Agent": "Izaton-updater"})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=TIMEOUT) as r:  # no redirect: the bytes themselves
            return r.read()
    except urllib.error.HTTPError as e:
        location = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
        if not location:
            raise UpdateError(f"Download of {asset.get('name')} failed ({e.code}).") from e
    try:
        with urllib.request.urlopen(urllib.request.Request(location, headers={"User-Agent": "Izaton-updater"}),
                                    timeout=120) as r:
            return r.read()
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"Download of {asset.get('name')} failed: {getattr(e, 'reason', e)}") from e


def download(rel, token, dest):
    """Downloads the release's exe to dest and checks it against SHA256SUMS.txt."""
    sums = _download(rel["sums"], token).decode("utf-8", "replace")
    want = None
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == ASSET:
            want = parts[0].lower()
    if not want:
        raise UpdateError(f"{SUMS} doesn't list {ASSET}.")
    data = _download(rel["exe"], token)
    if hashlib.sha256(data).hexdigest() != want:
        raise UpdateError("The download is damaged (SHA-256 doesn't match). Try again.")
    tmp = dest + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    return dest


def old_path(exe):
    return os.path.splitext(exe)[0] + ".old.exe"


def swap_in(new, exe):
    """Puts the downloaded exe in place of the running one. The running one becomes
    Izaton.old.exe (deleted by the new one once it runs); on failure it's put back."""
    old = old_path(exe)
    try:
        if os.path.exists(old):
            os.remove(old)
    except OSError:
        pass  # an older Izaton.old.exe still running? replace() below fails then too
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        os.replace(old, exe)
        raise


def clean_up(exe):
    """Run by the new exe: remove Izaton.old.exe and a half-finished download."""
    for p in (old_path(exe), os.path.splitext(exe)[0] + ".new.exe", os.path.splitext(exe)[0] + ".new.exe.part"):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def in_temp_dir(exe, temp=None):
    """True when the exe runs from the temp folder: Explorer puts it there when Izaton.exe is
    double-clicked inside a ZIP, and that copy (with any update made to it) is gone afterwards."""
    temp = temp or os.environ.get("TEMP") or os.environ.get("TMP")
    if not temp:
        return False
    exe, temp = os.path.normcase(os.path.abspath(exe)), os.path.normcase(os.path.abspath(temp))
    return exe.startswith(temp.rstrip("\\/") + os.sep)


def startup_check(exe, build, installed, exists=os.path.exists, temp=None):
    """What to tell the user when Izaton starts, from settings.json's "installed" record
    ({"path", "build"}: the newest Izaton.exe this PC has run or updated to). One of:
      ("temp", None)          this copy runs from the temp folder (opened inside a ZIP)
      ("reverted", newest)    this same file was updated to a newer build but holds an older
                              one again: something put the old file back (antivirus rollback)
      ("other_copy", newest)  a newer Izaton.exe is in another folder: an old copy was opened
      ("ok", None)
    """
    if in_temp_dir(exe, temp):
        return "temp", None
    if isinstance(installed, dict) and build and isinstance(installed.get("build"), int) and installed["build"] > build:
        path = installed.get("path") or ""
        if path and same_path(path, exe):
            return "reverted", installed
        if path and exists(path):
            return "other_copy", installed
    return "ok", None


def relaunch(exe, args):
    """Starts the new exe as a fresh process (a PyInstaller one-file exe started from another
    one would otherwise reuse its unpacked files)."""
    import subprocess
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    for k in list(env):
        if k.startswith("_PYI") or k == "_MEIPASS2":
            env.pop(k, None)
    subprocess.Popen([exe] + list(args), env=env, close_fds=True,
                     creationflags=0x00000008 | 0x00000200 if sys.platform == "win32" else 0)  # DETACHED, NEW_GROUP


def ask_token(parent_title="Izaton"):
    """A small window to paste the update key into. None if cancelled."""
    try:
        import tkinter
        from tkinter import simpledialog
    except ImportError:
        return None
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        value = simpledialog.askstring(
            parent_title, "Paste the GitHub key (starts with github_pat_):", parent=root, show="*")
    finally:
        root.destroy()
    value = (value or "").strip()
    return value or None

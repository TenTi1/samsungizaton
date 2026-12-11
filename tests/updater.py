"""Tests for pc/updater.py against a fake GitHub on localhost: finding the newest release,
the download through GitHub's redirect (without the token), the SHA-256 check, and swapping
the exe files. No network, no Windows needed.

    python -I tests/updater.py
"""
import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pc"))
import updater  # noqa: E402

failures = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


EXE = b"MZ new izaton " * 1000
state = {"sums": hashlib.sha256(EXE).hexdigest() + "  Izaton.exe\n", "tag": "build-7", "seen": []}


class FakeGitHub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        auth = self.headers.get("Authorization")
        state["seen"].append((self.path, auth))
        base = f"http://127.0.0.1:{self.server.server_port}"
        if self.path.startswith("/storage/"):
            if auth:  # like GitHub's storage: a request carrying a token is refused
                return self.reply(400, b"token not allowed")
            return self.reply(200, EXE if self.path.endswith("exe") else state["sums"].encode())
        if auth != "Bearer good":
            return self.reply(401, b"{}")
        if self.path == "/repos/x/releases/latest":
            body = {"tag_name": state["tag"], "html_url": "u", "body": "notes", "assets": [
                {"name": "Izaton.exe", "url": base + "/repos/x/releases/assets/1"},
                {"name": "SHA256SUMS.txt", "url": base + "/repos/x/releases/assets/2"}]}
            return self.reply(200, json.dumps(body).encode())
        if self.path.startswith("/repos/x/releases/assets/"):
            target = "/storage/exe" if self.path.endswith("/1") else "/storage/sums"
            self.send_response(302)
            self.send_header("Location", base + target)
            self.end_headers()
            return
        self.reply(404, b"{}")

    def reply(self, code, body):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
threading.Thread(target=server.serve_forever, daemon=True).start()
updater.API = f"http://127.0.0.1:{server.server_port}/repos/x"

print("== release check")
updater.BUILD = 5
rel = updater.check("good")
check(rel is not None and rel["build"] == 7, "build 7 is newer than build 5")
updater.BUILD = 7
check(updater.check("good") is None, "build 7 is not newer than build 7")
try:
    updater.check("bad")
    check(False, "a wrong key is reported")
except updater.UpdateError as e:
    check("key" in str(e), "a wrong key is reported: " + str(e))
check(updater.build_of("build-12") == 12 and updater.build_of("v1.0") == 0, "tag names -> build numbers")
check("contents=read" in updater.TOKEN_PAGE and "target_name=TenTi1" in updater.TOKEN_PAGE,
      "the token page asks for read-only contents")

print("== download")
tmp = tempfile.mkdtemp(prefix="izaton-upd-")
exe = os.path.join(tmp, "Izaton.exe")
with open(exe, "wb") as f:
    f.write(b"MZ old izaton")
new = os.path.join(tmp, "Izaton.new.exe")
state["seen"].clear()
updater.download(rel, "good", new)
with open(new, "rb") as f:
    check(f.read() == EXE, "the exe arrives through GitHub's redirect")
check(all(auth is None for path, auth in state["seen"] if path.startswith("/storage/")),
      "the token isn't sent to the storage server")
state["sums"] = "0" * 64 + "  Izaton.exe\n"
try:
    updater.download(rel, "good", os.path.join(tmp, "x.exe"))
    check(False, "a damaged download is refused")
except updater.UpdateError as e:
    check("SHA-256" in str(e) and not os.path.exists(os.path.join(tmp, "x.exe")), "a damaged download is refused")

print("== swap")
updater.swap_in(new, exe)
with open(exe, "rb") as f:
    check(f.read() == EXE, "the new exe takes the old one's place")
check(os.path.exists(updater.old_path(exe)) and not os.path.exists(new), "the old one is kept as Izaton.old.exe")
updater.clean_up(exe)
check(not os.path.exists(updater.old_path(exe)), "the new exe removes Izaton.old.exe")

print("== start-up check (old copy, antivirus rollback, ZIP)")
desk = os.path.join(tmp, "Desktop", "Izaton.exe")
dl = os.path.join(tmp, "Downloads", "Izaton.exe")
temp = os.path.join(tmp, "Temp")
newest = {"path": desk, "build": 9}
only_desk = lambda p: updater.same_path(p, desk)  # noqa: E731
check(updater.startup_check(desk, 9, newest, only_desk, temp) == ("ok", None), "the updated exe starts quietly")
check(updater.startup_check(desk, 7, newest, only_desk, temp) == ("reverted", newest),
      "an updated file that holds an old build again is noticed (antivirus rollback)")
check(updater.startup_check(dl, 7, newest, only_desk, temp) == ("other_copy", newest),
      "an old copy in another folder points to the updated one")
check(updater.startup_check(dl, 7, {"path": os.path.join(tmp, "gone.exe"), "build": 9}, only_desk, temp)
      == ("ok", None), "a newer copy that was deleted is ignored")
check(updater.startup_check(dl, 9, newest, only_desk, temp) == ("ok", None), "the same build elsewhere is fine")
check(updater.startup_check(dl, 0, newest, only_desk, temp) == ("ok", None), "a local build (0) isn't warned")
check(updater.startup_check(dl, 7, None, only_desk, temp) == ("ok", None), "no record: nothing to say")
check(updater.startup_check(os.path.join(temp, "Temp1_izaton.zip", "Izaton.exe"), 9, newest, only_desk, temp)
      == ("temp", None), "an exe opened inside a ZIP (temp folder) is noticed")
check(not updater.in_temp_dir(os.path.join(tmp, "Temporary", "Izaton.exe"), temp), "a look-alike folder isn't temp")

server.shutdown()
print("\n%s" % ("all passed" if not failures else "%d FAILED" % len(failures)))
sys.exit(1 if failures else 0)

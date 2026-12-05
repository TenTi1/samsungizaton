"""Tests for the secure TV <-> PC link.

    python3 tests/securelink.py        (needs the websockets package; the JavaScript checks need Node.js
                                        and are skipped without it)

1. pc/securelink.py: RFC 7748 X25519 vectors, Elligator 2 lands on the curve, pairing with the
   right and the wrong PIN, encrypted frames (tamper, replay), speed.
2. tv/securelink.js (in Node.js) against pc/securelink.py: same X25519, Elligator 2, keys, and
   frames sealed on one side open on the other, byte for byte.
4. The real TV app (tv/main.js in Node.js, tests/tv_app_harness.js) against the real bridge: the
   pairing screen, a wrong code, the right code, encrypted input, and signing in again without a code.
3. The bridge: an unpaired TV pairs with the PIN the PC shows, a wrong PIN is refused, a paired TV
   reconnects without a PIN, plain JSON and forged frames are ignored, controller input arrives.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
PC = os.path.join(ROOT, "pc")
sys.path[:0] = [PC, os.path.join(PC, "vendor")]
try:
    import websockets  # noqa: F401
except ImportError:  # use the copy inside a built or installed Padthru pyz
    for pyz in (os.environ.get("PADTHRU_PYZ"), os.path.join(ROOT, "dist", "padthru-linux.pyz")):
        if pyz and os.path.exists(pyz):
            sys.path.append(pyz)
            break
    import websockets  # noqa: F401
import securelink as S  # noqa: E402

failures = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


# ---------------------------------------------------------------- 1. Python

def test_python():
    print("== pc/securelink.py", flush=True)
    vectors = [
        ("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4",
         "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c",
         "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552"),
        ("4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d",
         "e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493",
         "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957"),
    ]
    check(all(S.x25519(bytes.fromhex(k), bytes.fromhex(u)).hex() == out for k, u, out in vectors),
          "X25519 matches RFC 7748")
    on_curve = True
    for _ in range(64):
        x = int.from_bytes(S.elligator2(os.urandom(32)), "little")
        on_curve &= pow((x ** 3 + 486662 * x * x + x) % S.P, (S.P - 1) // 2, S.P) in (0, 1)
    check(on_curve, "Elligator 2 always lands on the curve")

    sid, tv, pc = os.urandom(32), os.urandom(16), os.urandom(16)
    a, b = S.PinExchange("012345", sid, tv, pc), S.PinExchange("012345", sid, tv, pc)
    ra, rb = a.finish(b.public, True), b.finish(a.public, False)
    check(ra == rb, "same PIN: both sides get the same keys")
    c = S.PinExchange("012346", sid, tv, pc)
    check(c.finish(b.public, True)[1] != b.finish(c.public, False)[1], "wrong PIN: confirmations differ")
    try:
        a.finish(bytes(32), True)
        check(False, "a low-order point is refused")
    except ValueError:
        check(True, "a low-order point is refused")

    base = S.session_base(ra[2], sid)
    t, p = S.Channel(base, True), S.Channel(base, False)
    msg = json.dumps({"i": 0, "b": [0.0] * 17, "a": [0.123, -0.5, 0, 0]}).encode()
    f = t.seal(msg)
    check(p.open(f) == msg, "a frame opens on the other side")
    check(p.open(f) is None, "a replayed frame is dropped")
    f2 = bytearray(t.seal(msg))
    f2[10] ^= 1
    check(p.open(bytes(f2)) is None, "a changed frame is dropped")
    check(S.Channel(base, False).open(S.Channel(base, False).seal(msg)) is None, "keys differ per direction")
    check(msg not in f and b'"i"' not in f, "frames don't carry the plaintext")
    n = 5000
    start = time.perf_counter()
    for _ in range(n):
        p.open(t.seal(msg))
    us = (time.perf_counter() - start) / n * 1e6
    check(us < 200, "seal + open of a controller message: %.0f microseconds" % us)


# ---------------------------------------------------------------- 2. JavaScript against Python

JS = r"""
var S = require(process.argv[2]);
var q = JSON.parse(require('fs').readFileSync(0, 'utf8'));
var h = S.fromHex, out = {};
function hx(s) { return h(s, s.length / 2); }
out.x25519 = S.toHex(S.x25519(hx(q.k), hx(q.u)));
out.ell = q.ell.map(function (r) { return S.toHex(S.elligator2(hx(r))); });
out.sha = S.toHex(S.sha256(S.utf8(q.text)));
out.mac = S.toHex(S.mac(hx(q.key), q.text));
var x = new S.PinExchange(q.pin, hx(q.sid), hx(q.tv), hx(q.pc), hx(q.secret));
out.pub = S.toHex(x.pub);
var r = x.finish(hx(q.pcPub));
out.confirmTv = S.toHex(r.confirmTv); out.confirmPc = S.toHex(r.confirmPc); out.key = S.toHex(r.pairingKey);
var base = S.sessionBase(r.pairingKey, hx(q.sid));
out.proofTv = S.toHex(S.proof(base, 'tv'));
var ch = new S.Channel(base);
out.sealed = q.msgs.map(function (m) { return S.toHex(new Uint8Array(ch.seal(m))); });
out.opened = q.frames.map(function (f) { return ch.open(hx(f).buffer); });
out.replay = ch.open(hx(q.frames[0]).buffer);
var t0 = Date.now(), n = 2000;
for (var i = 0; i < n; i++) ch.seal(q.msgs[0]);
out.sealUs = (Date.now() - t0) * 1000 / n;
t0 = Date.now();
for (i = 0; i < 5; i++) new S.PinExchange(q.pin, hx(q.sid), hx(q.tv), hx(q.pc)).finish(hx(q.pcPub));
out.pairMs = (Date.now() - t0) / 5;
process.stdout.write(JSON.stringify(out));
"""


def test_js():
    print("== tv/securelink.js against pc/securelink.py", flush=True)
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        print("skip Node.js isn't installed")
        return
    sid, tv, pc = os.urandom(32), os.urandom(16), os.urandom(16)
    pin, secret = "905172", os.urandom(32)
    pc_side = S.PinExchange(pin, sid, tv, pc)
    tv_ref = S.PinExchange(pin, sid, tv, pc, secret)
    confirm_tv, confirm_pc, key = pc_side.finish(tv_ref.public, False)
    base = S.session_base(key, sid)
    pc_ch = S.Channel(base, False)
    msgs = ['{"i":0,"b":[1,0,0.5],"a":[0.25,-1,0,0]}', '{"log":"Grüße, ğüşıöç ✓"}', "x" * 200]
    frames = [pc_ch.seal(m).hex() for m in ('{"r":[0,255,0]}', '{"k":[0,"Xbox 360"]}', "é" * 70)]
    ell_in = [os.urandom(32).hex() for _ in range(16)] + ["00" * 32, "ff" * 32]
    q = {"k": "a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4",
         "u": "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c",
         "ell": ell_in, "text": "padthru ✓" * 20, "key": os.urandom(32).hex(), "pin": pin, "sid": sid.hex(),
         "tv": tv.hex(), "pc": pc.hex(), "secret": secret.hex(), "pcPub": pc_side.public.hex(),
         "msgs": msgs, "frames": frames}
    with tempfile.TemporaryDirectory() as tmp:
        script = os.path.join(tmp, "check.js")
        with open(script, "w", encoding="utf-8") as f:
            f.write(JS)
        res = subprocess.run([node, script, os.path.abspath(os.path.join(ROOT, "tv", "securelink.js"))],
                             input=json.dumps(q).encode(), capture_output=True, timeout=120)
    if res.returncode != 0:
        check(False, "node ran: " + res.stderr.decode()[-800:])
        return
    out = json.loads(res.stdout)
    import hashlib
    import hmac
    check(out["x25519"] == "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552", "JS X25519 matches RFC 7748")
    check(out["ell"] == [S.elligator2(bytes.fromhex(r)).hex() for r in ell_in], "JS Elligator 2 matches Python")
    check(out["sha"] == hashlib.sha256(q["text"].encode()).hexdigest(), "JS SHA-256 matches")
    check(out["mac"] == hmac.new(bytes.fromhex(q["key"]), q["text"].encode(), "sha256").hexdigest(), "JS HMAC matches")
    check(out["pub"] == tv_ref.public.hex(), "JS pairing public value matches Python")
    check(out["confirmTv"] == confirm_tv.hex() and out["confirmPc"] == confirm_pc.hex() and out["key"] == key.hex(),
          "JS and Python agree on the pairing key")
    check(out["proofTv"] == S.proof(base, "tv").hex(), "JS session proof matches")
    opened = [pc_ch.open(bytes.fromhex(f)) for f in out["sealed"]]
    check([o.decode() if o else None for o in opened] == msgs, "frames sealed in JS open in Python")
    check(out["opened"] == ['{"r":[0,255,0]}', '{"k":[0,"Xbox 360"]}', "é" * 70], "frames sealed in Python open in JS")
    check(out["replay"] is None, "JS drops a replayed frame")
    print("     JS (Node, this PC): seal %.1f microseconds, pairing %.1f ms" % (out["sealUs"], out["pairMs"]))


# ---------------------------------------------------------------- 3. the bridge

class FakeDevice:
    made = []

    def __init__(self, on_rumble, kind="xbox", on_light=None):
        self.kind, self.closed, self.states = kind, False, 0
        FakeDevice.made.append(self)

    def name(self):
        return "fake " + self.kind

    def set_state(self, *args):
        self.states += 1

    def close(self):
        self.closed = True


class FakeBackend:
    VirtualPad = FakeDevice

    @staticmethod
    def describe():
        return "fake"


class TestTv:
    """The TV side of the handshake, as tv/main.js does it."""

    def __init__(self, tv_id):
        self.tv_id, self.key, self.ch = tv_id, None, None

    async def connect(self, port, pin_source=None, pin_override=None):
        """Returns "ok", "pair-failed" or "refused"."""
        self.ws = await websockets.connect(f"ws://127.0.0.1:{port}")
        n_tv = os.urandom(16)
        await self.ws.send(json.dumps({"hello": {"app": "padthru-tv", "v": "test", "tv": self.tv_id.hex(),
                                                 "n": n_tv.hex(), "sec": S.VERSION}}))
        hello = json.loads(await self.ws.recv())
        pc_id, n_pc = bytes.fromhex(hello["id"]), bytes.fromhex(hello["n"])
        sid = n_tv + n_pc
        if hello.get("sec") == "pair":
            self.key = None
            await asyncio.sleep(0.1)
            pin = pin_override or pin_source()
            x = S.PinExchange(pin, sid, self.tv_id, pc_id)
            await self.ws.send(json.dumps({"pake": x.public.hex()}))
            reply = json.loads(await self.ws.recv())
            if "pake" not in reply:
                return "refused"
            ctv, cpc, key = x.finish(bytes.fromhex(reply["pake"]), True)
            if S.unhex(reply.get("ok"), 32) != cpc:
                return "pair-failed"
            await self.ws.send(json.dumps({"ok": ctv.hex()}))
            self.key = key
        elif hello.get("sec") != "auth" or not self.key:
            return "refused"
        base = S.session_base(self.key, sid)
        await self.ws.send(json.dumps({"auth": S.proof(base, "tv").hex()}))
        reply = json.loads(await self.ws.recv())
        if S.unhex(reply.get("auth"), 32) != S.proof(base, "pc"):
            return "refused"
        self.ch = S.Channel(base, True)
        return "ok"

    async def send(self, obj):
        await self.ws.send(self.ch.seal(json.dumps(obj)))


def test_bridge():
    print("== bridge pairing", flush=True)
    FakeDevice.made = []
    import socket
    import padthru
    padthru.DATA_DIR = tempfile.mkdtemp(prefix="padthru-test-")
    padthru.PAIRED_PATH = os.path.join(padthru.DATA_DIR, "paired.json")
    padthru.SETTINGS_PATH = os.path.join(padthru.DATA_DIR, "settings.json")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    shown = []
    bridge = padthru.Bridge(FakeBackend, port, False, "auto")
    bridge.on_pin = lambda pin: pin and shown.append(pin)
    started = {"event": threading.Event(), "error": None}
    thread = threading.Thread(target=lambda: asyncio.run(bridge.main(started)), daemon=True)
    thread.start()
    started["event"].wait(5)
    pad = {"i": 0, "id": "Test pad", "b": [1] + [0] * 16, "a": [0, 0, 0, 0]}

    async def run():
        # plain, unpaired TV app (upstream): told to pair, its input is ignored
        async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(json.dumps({"hello": {"app": "padthru-tv", "v": "0.5.0"}}))
            reply = json.loads(await ws.recv())
            check(reply.get("sec") == "required", "an old TV app is told to update")
            for _ in range(5):
                await ws.send(json.dumps(pad))
            await asyncio.sleep(0.2)
            check(not FakeDevice.made, "an old TV app can't send input")

        tv = TestTv(os.urandom(16))
        result = await tv.connect(port, pin_source=lambda: "%06d" % ((int(shown[-1]) + 1) % 10 ** 6))
        check(result == "pair-failed", "a wrong PIN is refused")
        await tv.ws.close()

        result = await tv.connect(port, pin_source=lambda: shown[-1])
        check(result == "ok" and len(shown) >= 1, "the right PIN pairs (PIN %s)" % (shown[-1] if shown else "?"))
        for _ in range(5):
            await tv.send(pad)
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)
        check(len(FakeDevice.made) == 1 and FakeDevice.made[0].states >= 5, "encrypted controller input arrives")
        states = FakeDevice.made[0].states
        await tv.ws.send(json.dumps(pad))                         # plain JSON after the handshake
        frame = bytearray(tv.ch.seal(json.dumps(pad)))
        frame[12] ^= 0x40
        await tv.ws.send(bytes(frame))                            # forged
        await asyncio.sleep(0.1)
        check(FakeDevice.made[0].states == states, "plain and forged messages are ignored")
        await tv.ws.close()
        await asyncio.sleep(0.1)

        pins_before = len(shown)
        result = await tv.connect(port)
        check(result == "ok" and len(shown) == pins_before, "a paired TV reconnects without a PIN")
        await tv.ws.close()
        with open(padthru.PAIRED_PATH, encoding="utf-8") as f:
            check(tv.tv_id.hex() in json.load(f), "the pairing is saved")

        stranger = TestTv(os.urandom(16))
        stranger.key = tv.key                                     # knows nothing but claims a key
        res = await stranger.connect(port, pin_override="111111")
        check(res != "ok", "another TV without the PIN gets nowhere")

        bridge.forget_tvs()
        res = await tv.connect(port, pin_override="999999")
        check(res != "ok", "after forgetting, the TV has to pair again")
        await tv.ws.close()

        first = shown[-1]
        wrong = lambda: "%06d" % ((int(shown[-1]) + 1) % 10 ** 6)  # noqa: E731
        for _ in range(padthru.PIN_TRIES):
            await tv.connect(port, pin_source=wrong)
            await tv.ws.close()
        await tv.connect(port, pin_source=wrong)
        await tv.ws.close()
        check(shown[-1] != first, "after %d wrong codes the PC shows a new one" % padthru.PIN_TRIES)
        for _ in range(padthru.PAIR_FAILS_PER_HOUR):
            await tv.connect(port, pin_source=wrong)
            await tv.ws.close()
        res = await tv.connect(port, pin_source=lambda: shown[-1])
        check(res == "refused" and bridge.pairing_locked(), "too many wrong codes: pairing stops for a while")

    asyncio.run(run())
    bridge.stop()
    thread.join(3)


def test_tv_app():
    print("== the TV app (tv/main.js in Node.js) against the bridge", flush=True)
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        print("skip Node.js isn't installed")
        return
    import queue
    import socket
    import padthru
    padthru.DATA_DIR = tempfile.mkdtemp(prefix="padthru-test-")
    padthru.PAIRED_PATH = os.path.join(padthru.DATA_DIR, "paired.json")
    padthru.SETTINGS_PATH = os.path.join(padthru.DATA_DIR, "settings.json")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    shown = []
    states = []

    class RecordingDevice(FakeDevice):
        def set_state(self, *a):
            states.append(a)

    class RecordingBackend(FakeBackend):
        VirtualPad = RecordingDevice

    bridge = padthru.Bridge(RecordingBackend, port, False, "auto")
    bridge.on_pin = lambda pin: pin and shown.append(pin)
    started = {"event": threading.Event(), "error": None}
    thread = threading.Thread(target=lambda: asyncio.run(bridge.main(started)), daemon=True)
    thread.start()
    started["event"].wait(5)
    store = os.path.join(padthru.DATA_DIR, "tv-storage.json")

    def start_tv(boot=None):
        env = dict(os.environ, IZATON_BOOT=boot) if boot else None
        proc = subprocess.Popen([node, os.path.join(HERE, "tv_app_harness.js"), os.path.join(ROOT, "tv"), "127.0.0.1",
                                 str(port), store], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
                                env=env)
        lines = queue.Queue()
        threading.Thread(target=lambda: [lines.put(json.loads(x)) for x in proc.stdout], daemon=True).start()
        return proc, lines

    def wait_for(lines, key, contains, secs=10):
        end = time.time() + secs
        while time.time() < end:
            try:
                m = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            if contains in str(m.get(key, "")):
                return True
        return False

    def type_code(proc, code):
        for d in code:
            proc.stdin.write("key %d\n" % (48 + int(d)))
        proc.stdin.flush()

    def pick_code(proc, code):  # a remote without number keys: ▲ ▼ pick the digit, OK takes it
        for d in code:
            for _ in range(int(d) if int(d) <= 5 else 0):
                proc.stdin.write("key 38\n")
            for _ in range(10 - int(d) if int(d) > 5 else 0):
                proc.stdin.write("key 40\n")
            proc.stdin.write("key 13\n")
        proc.stdin.flush()

    proc, lines = start_tv()
    try:
        check(wait_for(lines, "pc", "Pairing with") and len(shown) == 1, "an unpaired TV opens the pairing screen, the PC shows a code")
        type_code(proc, "%06d" % ((int(shown[-1]) + 1) % 10 ** 6))
        check(wait_for(lines, "pairMsg", "Wrong code"), "a wrong code: the TV says so")
        pick_code(proc, shown[-1])
        check(wait_for(lines, "pc", "paired, encrypted"), "the right code, picked with the arrows and OK: connected, encrypted")
        proc.stdin.write("press\n")
        proc.stdin.flush()
        time.sleep(0.3)
        check(any("A" in a[0] for a in states), "button A from the TV app reaches the virtual controller")
        check(bridge.pairing_pin() is None, "the PC stops showing the code")
    finally:
        proc.kill()
        proc.wait()
    time.sleep(0.8)
    states.clear()
    pins = len(shown)
    proc, lines = start_tv()
    try:
        check(wait_for(lines, "pc", "paired, encrypted") and len(shown) == pins, "next start: signs in without a code")
        proc.stdin.write("press\n")
        proc.stdin.flush()
        time.sleep(0.3)
        check(any("A" in a[0] for a in states), "and the input arrives")
    finally:
        proc.kill()
        proc.wait()

    # updates (tv/boot.js): the PC offers its TV app version, a TV that runs another asks for it
    bundle = padthru.app_bundle()
    check(bundle is not None and bundle["v"] and len(bundle["h"]) == 64, "the PC finds the TV app files: %s" % (bundle or {}).get("v"))
    for boot, wants, what in (("pc:" + "0" * 64, True, "a TV running an older copy from the PC gets the PC's version"),
                              ("embedded", False, "a TV running the same files from its package (fingerprints match) is left alone"),
                              ("pc:" + bundle["h"], False, "a TV that already has the PC's copy is left alone")):
        time.sleep(0.8)
        proc, lines = start_tv(boot)
        try:
            seen = []
            end = time.time() + 6
            while time.time() < end and not any("reload" in m for m in seen):
                try:
                    seen.append(lines.get(timeout=0.2))
                except queue.Empty:
                    pass
            got = [m for m in seen if "installed" in m]
            if wants:
                check(got and got[0]["installed"] == bundle["v"] and got[0]["hash"] == bundle["h"]
                      and any("reload" in m for m in seen), what + " (the TV checks the fingerprint, keeps it, restarts)")
            else:
                check(not got and any("paired, encrypted" in str(m.get("pc", "")) for m in seen), what)
            check(any("bootOk" in m for m in seen), "  and tells boot.js it started")
        finally:
            proc.kill()
            proc.wait()

    # pairing off (the default for now): a new TV connects without a code, unencrypted, and still gets
    # updates; a TV that is already paired keeps signing in, encrypted
    bridge.require_pairing = False
    paired_store = store + ".paired"
    os.replace(store, paired_store)
    pins = len(shown)
    for fresh, expect, what in ((True, "Connected to", "pairing off: a new TV connects without a code"),
                                (False, "paired, encrypted", "pairing off: a paired TV still signs in, encrypted")):
        time.sleep(0.8)
        if not fresh:
            os.replace(paired_store, store)
        elif os.path.exists(store):
            os.remove(store)
        states.clear()
        proc, lines = start_tv("pc:" + "0" * 64 if fresh else None)
        try:
            seen = []
            end = time.time() + 6
            while time.time() < end and not any(expect in str(m.get("pc", "")) for m in seen):
                try:
                    seen.append(lines.get(timeout=0.2))
                except queue.Empty:
                    pass
            pcs = [str(m.get("pc", "")) for m in seen if "pc" in m]
            ok = any(expect in p for p in pcs) and len(shown) == pins and not any("Pairing with" in p for p in pcs)
            if fresh:
                ok = ok and not any("encrypted" in p for p in pcs)
            check(ok, what + " %r" % pcs[-1:])
            if fresh:
                end = time.time() + 6
                while time.time() < end and not any("installed" in m for m in seen):
                    try:
                        seen.append(lines.get(timeout=0.2))
                    except queue.Empty:
                        pass
                check(any("installed" in m for m in seen), "pairing off: updates from the PC still work")
            else:
                proc.stdin.write("press\n")
                proc.stdin.flush()
                time.sleep(0.3)
                check(any("A" in a[0] for a in states), "  and its input arrives")
        finally:
            proc.kill()
            proc.wait()
    time.sleep(0.8)
    os.remove(store)
    states.clear()
    proc, lines = start_tv()
    try:
        connected = wait_for(lines, "pc", "Connected to")
        proc.stdin.write("press\n")
        proc.stdin.flush()
        time.sleep(0.3)
        check(connected and any("A" in a[0] for a in states), "pairing off: input from a new TV arrives")
    finally:
        proc.kill()
        proc.wait()
    bridge.stop()
    thread.join(3)


test_python()
test_js()
if "--no-bridge" not in sys.argv:
    test_tv_app()
if "--no-bridge" not in sys.argv:
    test_bridge()
print("\n%s" % ("all passed" if not failures else "%d FAILED" % len(failures)))
sys.exit(1 if failures else 0)

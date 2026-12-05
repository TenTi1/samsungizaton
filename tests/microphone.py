"""Microphone from the TV: the TV app's binary sound frames reach the PC and play into the
virtual cable (VB-CABLE), smoothly, in order, and only while the microphone is switched on.

1. MicSink (pc/mic.py) with a fake sound card: picks "CABLE Input" (WASAPI first), waits for
   30 ms of sound before playing, plays the samples unchanged, plays silence when the TV's
   frames run dry, catches up when too much is buffered, says when VB-CABLE is missing.
2. The real TV app (tv/mic.js + tv/main.js in Node.js, tests/tv_app_harness.js, with a fake
   headset playing a 440 Hz tone) against the real bridge: plain (pairing off) and paired and
   encrypted. The PC's switch turns the TV's microphone on and off, the Mic tile on the TV
   switches the PC's setting, and the tone comes out of the fake cable.

Needs Node.js for part 2 (skipped without it). Runs anywhere: python -I tests/microphone.py
"""
import asyncio
import json
import math
import os
import queue
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types

state_dir = tempfile.mkdtemp()
os.environ["XDG_STATE_HOME"] = state_dir
os.environ["LOCALAPPDATA"] = state_dir
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pc"))
import mic  # noqa: E402
import padthru  # noqa: E402
import securelink  # noqa: E402

failures = 0


def check(ok, name, detail=""):
    global failures
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    failures += 0 if ok else 1


# ---------------------------------------------------------------- a fake sound card

class FakeStream:
    def __init__(self, sd, **kw):
        self.sd, self.kw = sd, kw
        self.latency = 0.012
        self.started = self.closed = False
        if kw["channels"] < sd.min_channels:
            raise RuntimeError("Invalid number of channels")
        sd.streams.append(self)

    def start(self): self.started = True
    def stop(self): pass
    def close(self): self.closed = True

    def pull(self, frames):
        """What the sound card would play next: `frames` samples (all channels), as bytes."""
        out = bytearray(frames * 2 * self.kw["channels"])
        self.kw["callback"](out, frames, None, None)
        return bytes(out)


def fake_sd(names=("Speakers (Realtek(R) Audio)", "CABLE Input (VB-Audio Virtual Cable)"), min_channels=1):
    sd = types.SimpleNamespace(streams=[], min_channels=min_channels)
    apis = [{"name": "MME"}, {"name": "Windows WASAPI"}]
    devs = []
    for n in names:
        devs.append({"name": n[:31], "hostapi": 0, "max_output_channels": 2})   # MME cuts names at 31 characters
        devs.append({"name": n, "hostapi": 1, "max_output_channels": 2})
    devs.append({"name": "CABLE Output (VB-Audio Virtual Cable)", "hostapi": 1, "max_output_channels": 0})
    sd.query_devices = lambda: devs
    sd.query_hostapis = lambda: apis
    sd.WasapiSettings = lambda auto_convert=False: {"auto_convert": auto_convert}
    sd.RawOutputStream = lambda **kw: FakeStream(sd, **kw)
    return sd


def tone(n, start=0, rate=48000, amp=0.5):
    return struct.pack(f"<{n}h", *(int(amp * 32767 * math.sin(2 * math.pi * 440 * (start + i) / rate)) for i in range(n)))


def wait(cond, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


# ---------------------------------------------------------------- 1. MicSink

check(mic.parse_frame(b"{\"log\": 1}") is None and mic.parse_frame(mic.make_frame(7, 48000, b"\x01\x00")) == (7, 48000, b"\x01\x00"),
      "frames: JSON is not sound, a sound frame parses")
check(mic.parse_frame(mic.make_frame(1, 1000, b"\0\0")) is None, "frames: a silly sample rate is refused")

sd = fake_sd()
sink = mic.MicSink(sd=sd)
pcm = tone(480 * 10)
frames = [pcm[i:i + 960] for i in range(0, len(pcm), 960)]
sink.feed(mic.make_frame(0, 48000, frames[0]))
check(wait(lambda: sink.stream is not None), "the first frame opens the output")
st = sd.streams[-1] if sd.streams else None
check(st is not None and st.kw["device"] == 3 and st.kw["extra_settings"] == {"auto_convert": True}
      and st.kw["samplerate"] == 48000 and st.kw["dtype"] == "int16",
      "it plays into CABLE Input through WASAPI (auto-convert), 48 kHz, 16-bit", st and st.kw)
check(sink.device == "CABLE Input (VB-Audio Virtual Cable)" and sink.error == "", "it names the cable", sink.device)
check(st.pull(240) == bytes(480), "under 30 ms buffered: silence while it fills")
for i, f in enumerate(frames[1:], 1):
    sink.feed(mic.make_frame(i, 48000, f))
played = b"".join(st.pull(240) for _ in range(18))
check(played == pcm[:len(played)], "then the samples come out unchanged and in order")
check(st.pull(240 * 4)[-480:] == bytes(480) and sink.stats["underruns"] == 1, "frames ran dry: silence (one underrun)",
      sink.stats)
check(sink.live(), "it counts as live right after a frame")

# too much buffered (the TV's clock is a bit fast, or Wi-Fi delivered a burst): it catches up
sink.close()
sink.feed(mic.make_frame(100, 48000, tone(480)))
check(wait(lambda: sink.stream is not None), "reopens after close")
st = sd.streams[-1]
for i in range(12):
    sink.feed(mic.make_frame(101 + i, 48000, tone(480)))
st.pull(240)  # starts playing
before = len(sink.buf)
for i in range(5):
    sink.feed(mic.make_frame(113 + i, 48000, tone(480)))
check(sink.stats["trimmed"] == 5 and len(sink.buf) == before + 5 * 958, "over 80 ms buffered: one sample less per frame",
      (sink.stats, before, len(sink.buf)))
for i in range(40):
    sink.feed(mic.make_frame(118 + i, 48000, tone(480)))
check(len(sink.buf) <= 48000 * 2 * mic.MAX_MS // 1000, "never more than 250 ms waits", len(sink.buf))
check(sink.stats["gaps"] == 0, "no sequence gaps counted for frames in order", sink.stats)
sink.feed(mic.make_frame(200, 48000, tone(480)))
check(sink.stats["gaps"] == 1, "a skipped sequence number counts as a gap", sink.stats)
sink.close()

# a cable that only takes stereo: the mono sound goes to both channels
sd2 = fake_sd(min_channels=2)
sink2 = mic.MicSink(sd=sd2)
for i in range(4):
    sink2.feed(mic.make_frame(i, 48000, struct.pack("<480h", *([1000] * 480))))
check(wait(lambda: sink2.stream is not None) and sink2.channels == 2, "stereo-only device: opened with 2 channels")
check(sd2.streams[-1].pull(240) == struct.pack("<480h", *([1000] * 480)), "stereo: each sample on both channels")
sink2.close()

# no VB-CABLE: a clear error, nothing played, the speakers are NOT used
sd3 = fake_sd(names=("Speakers (Realtek(R) Audio)",))
sink3 = mic.MicSink(sd=sd3)
sink3.feed(mic.make_frame(0, 48000, tone(480)))
check(wait(lambda: sink3.error != "") and sink3.no_cable and not sd3.streams,
      "no VB-CABLE: says so and does not play into the speakers", sink3.error)
sink4 = mic.MicSink("Speakers", sd=sd3)
sink4.feed(mic.make_frame(0, 48000, tone(480)))
check(wait(lambda: sink4.stream is not None) and "Speakers" in sink4.device, "mic_device in settings picks another output")
sink4.close()

# ---------------------------------------------------------------- 2. the real TV app against the bridge

node = shutil.which("node")
if not node:
    print("skip the TV app tests: no Node.js")
    sys.exit(1 if failures else 0)


class FakeDevice:
    def __init__(self, *a, **k):
        pass

    def name(self): return "Xbox 360"

    def set_state(self, *a): pass
    def close(self): pass


FakeBackend = types.SimpleNamespace(VirtualPad=FakeDevice, describe=lambda: "fake", check=lambda: None)


def run_bridge(require_pairing):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    bridge = padthru.Bridge(FakeBackend, port, False, "auto", require_pairing=require_pairing)
    sd = fake_sd()
    bridge.mic_factory = lambda: mic.MicSink(sd=sd)
    started = {"event": threading.Event(), "error": None}
    threading.Thread(target=lambda: asyncio.run(bridge.main(started)), daemon=True).start()
    started["event"].wait(5)
    return bridge, sd, port


def start_tv(port, store):
    proc = subprocess.Popen([node, os.path.join(HERE, "tv_app_harness.js"), os.path.join(ROOT, "tv"), "127.0.0.1",
                             str(port), store], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(json.loads(x)) for x in proc.stdout], daemon=True).start()
    return proc, lines


def wait_line(lines, key, contains, secs=8):
    end = time.time() + secs
    while time.time() < end:
        try:
            m = lines.get(timeout=0.1)
        except queue.Empty:
            continue
        if key in m and contains in str(m[key]):
            return True
    return False


def drain(st, secs):
    """Plays the fake cable in real time for `secs`; returns what came out."""
    out = []
    end = time.time() + secs
    while time.time() < end:
        out.append(st.pull(240))
        time.sleep(0.005)
    return b"".join(out)


def loudness(b):
    n = len(b) // 2
    if not n:
        return 0.0
    s = struct.unpack(f"<{n}h", b[:n * 2])
    return math.sqrt(sum(x * x for x in s) / n) / 32768


def tv_session(label, require_pairing, seed_pairing):
    padthru.save_settings(mic=False)  # the Mic tile in the last session saved "on"
    bridge, sd, port = run_bridge(require_pairing)
    store = os.path.join(state_dir, f"tv-{label}.json")
    storage = {"padthru.host": "127.0.0.1"}
    if seed_pairing:  # a TV paired earlier: both ends have the key
        tv_id, key = os.urandom(securelink.ID_LEN), os.urandom(securelink.KEY_LEN)
        bridge.paired = {tv_id.hex(): {"key": key.hex(), "name": "harness"}}
        storage["padthru.tvid"] = tv_id.hex()
        storage["padthru.key." + bridge.pc_id.hex()] = key.hex()
    with open(store, "w") as f:
        json.dump(storage, f)
    proc, lines = start_tv(port, store)
    try:
        enc = "paired, encrypted" if seed_pairing else "Connected"
        check(wait_line(lines, "pc", enc), f"{label}: the TV app connects ({enc})")
        time.sleep(0.5)
        check(bridge.mic is None and not sd.streams, f"{label}: microphone off by default: nothing opened")

        bridge.set_mic_enabled(True, save=False)
        check(wait_line(lines, "getUserMedia", "usb1"), f"{label}: PC switch on: the TV opens the USB headset, not the built-in mic")
        check(wait_line(lines, "micText", "Mic on"), f"{label}: the TV shows the Mic on badge")
        check(wait(lambda: sd.streams and bridge.mic is not None and bridge.mic.live(), 5),
              f"{label}: sound frames reach the PC and play into the cable")
        if sd.streams:
            st = sd.streams[-1]
            drain(st, 0.3)
            got = drain(st, 1.0)
            lvl = loudness(got)
            check(0.3 < lvl < 0.4, f"{label}: the 440 Hz tone comes out of the cable at the TV's level (RMS {lvl:.2f})", lvl)
            check(bridge.mic.stats["gaps"] == 0, f"{label}: no frames lost", bridge.mic.stats)
        text, ok = bridge.mic_status()
        check(ok is True and "CABLE Output" in text and "Harness Headset" in text, f"{label}: panel says live: {text}", text)

        proc.stdin.write("mictoggle\n")
        proc.stdin.flush()
        check(wait_line(lines, "micTrackStopped", "1"), f"{label}: the Mic tile on the TV switches it off (track stopped)")
        check(wait(lambda: not bridge.mic_enabled), f"{label}: ... and the PC's setting follows")
        check(wait(lambda: bridge.mic.stream is None), f"{label}: the PC stops playing into the cable")
        n = bridge.mic.stats["frames"]
        time.sleep(0.4)
        check(bridge.mic.stats["frames"] == n, f"{label}: no more sound frames once off")

        proc.stdin.write("mictoggle\n")
        proc.stdin.flush()
        check(wait(lambda: bridge.mic_enabled) and wait_line(lines, "micText", "Mic on"), f"{label}: the Mic tile turns it on again")
    finally:
        proc.kill()
        proc.wait()
    check(wait(lambda: bridge.mic.stream is None and bridge.mic_owner is None), f"{label}: the TV leaving stops the microphone")
    bridge.stop()


tv_session("pairing off", False, False)
tv_session("paired", False, True)

sys.exit(1 if failures else 0)

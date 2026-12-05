"""The TV's headset microphone as a microphone on this PC.

The TV app (tv/mic.js) sends the microphone as small binary frames, 10 ms each:

    byte 0     1  (audio)
    byte 1     1  (16-bit signed little-endian mono PCM)
    bytes 2-3  sequence number (little-endian, wraps)
    bytes 4-7  sample rate (little-endian)
    then       the samples

MicSink plays them into a virtual audio cable. Windows has no way for an app to add a
microphone without a driver, so Izaton uses VB-CABLE (free, signed, from vb-audio.com):
whatever plays into "CABLE Input" comes out of the microphone "CABLE Output", which games
and Discord can pick. Voicemeeter's inputs work too. On Linux any output device works, e.g.
a PulseAudio/PipeWire null sink whose monitor is used as the microphone.

Sound goes out through PortAudio (the `sounddevice` package), WASAPI shared mode on Windows.
A small jitter buffer (about 30 ms) smooths out Wi-Fi hiccups; when the TV's clock runs a
little faster than the PC's, one sample per frame is dropped until the delay is back down,
which nobody can hear. If the buffer runs dry it plays silence and fills up again.
"""
import logging
import struct
import sys
import threading
import time

log = logging.getLogger("padthru")

IS_WINDOWS = sys.platform == "win32"

HEADER = struct.Struct("<BBHI")  # kind, format, seq, rate
KIND_AUDIO = 1
FORMAT_S16 = 1

# Output devices that are virtual microphones, best first (matched case-insensitively).
CABLE_NAMES = ("CABLE Input", "CABLE In ", "VoiceMeeter Input", "Voicemeeter VAIO", "VoiceMeeter Aux Input")
CABLE_URL = "https://vb-audio.com/Cable/"
HOST_API_ORDER = ("Windows WASAPI", "Windows DirectSound", "MME", "Windows WDM-KS")

START_MS = 30      # buffered before playing starts (and again after running dry)
HIGH_MS = 80       # above this, frames lose one sample until the delay is back at START_MS
MAX_MS = 250       # never more than this: older sound is thrown away
LIVE_FOR = 1.0     # seconds after the last frame that the microphone still counts as live


def parse_frame(data):
    """(seq, rate, pcm bytes) of a microphone frame, or None if it isn't one."""
    if len(data) < HEADER.size + 2:
        return None
    kind, fmt, seq, rate = HEADER.unpack_from(data)
    if kind != KIND_AUDIO or fmt != FORMAT_S16 or not 8000 <= rate <= 96000:
        return None
    pcm = bytes(data[HEADER.size:])
    if len(pcm) % 2:
        pcm = pcm[:-1]
    return seq, rate, pcm


def make_frame(seq, rate, pcm):
    """A frame as the TV sends it (for tests and tools/fake_tv.py)."""
    return HEADER.pack(KIND_AUDIO, FORMAT_S16, seq & 0xFFFF, rate) + pcm


def find_device(sd, hint=None):
    """(index, name, host API name) of the output device to play into, or None.

    hint: part of a device name from settings.json ("mic_device"); else the first virtual cable."""
    try:
        devices = sd.query_devices()
        apis = sd.query_hostapis()
    except Exception as e:  # noqa: BLE001
        log.warning("cannot list audio devices: %s", e)
        return None
    names = (hint,) if hint else CABLE_NAMES
    for want in names:
        found = []
        for i, d in enumerate(devices):
            if d.get("max_output_channels", 0) > 0 and want.lower() in d.get("name", "").lower():
                api = apis[d["hostapi"]]["name"] if 0 <= d.get("hostapi", -1) < len(apis) else ""
                rank = HOST_API_ORDER.index(api) if api in HOST_API_ORDER else len(HOST_API_ORDER)
                found.append((rank, i, d["name"], api))
        if found:
            found.sort()
            return found[0][1], found[0][2], found[0][3]
    return None


def list_outputs(sd):
    try:
        apis = sd.query_hostapis()
        return [f"{d['name']} [{apis[d['hostapi']]['name']}]" for d in sd.query_devices() if d.get("max_output_channels", 0) > 0]
    except Exception:  # noqa: BLE001
        return []


def mono_to_stereo(pcm):
    out = bytearray(len(pcm) * 2)
    lo, hi = pcm[0::2], pcm[1::2]
    out[0::4], out[1::4], out[2::4], out[3::4] = lo, hi, lo, hi
    return bytes(out)


class MicSink:
    """Plays microphone frames into the virtual cable. feed() from any thread."""

    def __init__(self, device_hint=None, sd=None):
        self.device_hint = device_hint or None
        self._sd = sd                # the sounddevice module (tests pass a fake)
        self.lock = threading.Lock()
        self.buf = bytearray()       # mono 16-bit samples waiting to be played
        self.stream = None
        self.channels = 1
        self.rate = 0
        self.playing = False         # False while (re)filling to START_MS
        self.opening = False
        self.device = None           # name of the device it plays into
        self.error = ""              # why it can't play ("" when fine)
        self.no_cable = False
        self.last_frame = 0.0
        self.last_seq = None
        self.stats = {"frames": 0, "gaps": 0, "underruns": 0, "trimmed": 0, "since": time.monotonic()}
        self.open_failed_at = 0.0

    # ------------------------------------------------------------ input side
    def feed(self, data):
        f = parse_frame(data)
        if f is None:
            return False
        seq, rate, pcm = f
        now = time.monotonic()
        self.last_frame = now
        if self.last_seq is not None and seq != (self.last_seq + 1) & 0xFFFF:
            self.stats["gaps"] += 1
        self.last_seq = seq
        self.stats["frames"] += 1
        if rate != self.rate and self.stream is not None:
            log.info("microphone: sample rate changed %d -> %d Hz", self.rate, rate)
            self.close()
        self.rate = rate
        bps = rate * 2  # bytes per second, mono 16-bit
        with self.lock:
            if self.playing and len(self.buf) > bps * HIGH_MS // 1000 and len(pcm) > 2:
                pcm = pcm[:-2]  # catch up: one sample less
                self.stats["trimmed"] += 1
            self.buf += pcm
            limit = bps * MAX_MS // 1000
            if len(self.buf) > limit:
                del self.buf[:len(self.buf) - bps * START_MS // 1000]
        if self.stream is None and not self.opening and now - self.open_failed_at > 5:
            self.opening = True
            threading.Thread(target=self._open, name="mic-open", daemon=True).start()
        if now - self.stats["since"] >= 300:
            s = self.stats
            log.info("microphone: %d frames in 5 min, %d gaps, %d underruns, %d catch-ups", s["frames"], s["gaps"],
                     s["underruns"], s["trimmed"])
            self.stats = {"frames": 0, "gaps": 0, "underruns": 0, "trimmed": 0, "since": now}
        return True

    def live(self):
        return self.stream is not None and time.monotonic() - self.last_frame < LIVE_FOR

    # ----------------------------------------------------------- output side
    def _sounddevice(self):
        if self._sd is None:
            import sounddevice  # PortAudio; only loaded once the microphone is used
            self._sd = sounddevice
        return self._sd

    def _open(self):
        try:
            try:
                sd = self._sounddevice()
            except Exception as e:  # noqa: BLE001  (missing package or PortAudio library)
                self._failed(f"audio output unavailable ({e})")
                return
            dev = find_device(sd, self.device_hint)
            if dev is None:
                self.no_cable = True
                outs = list_outputs(sd)
                self._failed(f"no output device matching \"{self.device_hint}\"" if self.device_hint else
                             "VB-CABLE is not installed (no \"CABLE Input\" device)",
                             "outputs: " + "; ".join(outs[:30]))
                return
            self.no_cable = False
            index, name, api = dev
            rate = self.rate or 48000
            last = None
            for channels in (1, 2):
                extra = None
                if api == "Windows WASAPI" and hasattr(sd, "WasapiSettings"):
                    try:
                        extra = sd.WasapiSettings(auto_convert=True)  # let Windows convert rate and channels
                    except TypeError:
                        extra = None
                try:
                    stream = sd.RawOutputStream(samplerate=rate, blocksize=rate // 200, device=index, channels=channels,
                                                dtype="int16", latency="low", callback=self._callback,
                                                extra_settings=extra)
                    self.channels = channels
                    stream.start()
                except Exception as e:  # noqa: BLE001
                    last = e
                    continue
                with self.lock:
                    self.playing = False
                self.stream = stream
                self.device = name
                self.error = ""
                lat = getattr(stream, "latency", 0) or 0
                log.info("microphone: playing into \"%s\" (%s, %d Hz, %d ch, output latency %.0f ms)", name, api, rate,
                         channels, lat * 1000)
                return
            self._failed(f"cannot open \"{name}\" ({last})")
        finally:
            self.opening = False

    def _failed(self, why, detail=""):
        self.open_failed_at = time.monotonic()
        if why != self.error:
            log.error("microphone: %s%s", why, f"; {detail}" if detail else "")
        self.error = why

    def _callback(self, outdata, frames, time_info, status):  # PortAudio's thread
        need = frames * 2
        bps = (self.rate or 48000) * 2
        with self.lock:
            if not self.playing and len(self.buf) >= bps * START_MS // 1000:
                self.playing = True
            if self.playing and len(self.buf) >= need:
                chunk = bytes(self.buf[:need])
                del self.buf[:need]
            else:
                if self.playing:  # ran dry: silence, then fill up again
                    self.playing = False
                    self.stats["underruns"] += 1
                    chunk = bytes(self.buf) + bytes(need - len(self.buf))
                    self.buf.clear()
                else:
                    chunk = bytes(need)
        if self.channels == 2:
            chunk = mono_to_stereo(chunk)
        outdata[:len(chunk)] = chunk

    def close(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001
                pass
            log.info("microphone: stopped playing into \"%s\"", self.device)
        with self.lock:
            self.buf.clear()
            self.playing = False
        self.last_seq = None

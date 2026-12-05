"""Windows: the real sounddevice/PortAudio loads, lists the output devices, and MicSink says
"VB-CABLE is not installed" on a PC without it (the GitHub runner) instead of crashing or
playing into the speakers.  python -I tests/mic_windows.py
"""
import os
import sys
import tempfile
import time

os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import sounddevice  # noqa: E402
import mic  # noqa: E402

print("PortAudio", sounddevice.get_portaudio_version()[1])
print("host APIs:", [a["name"] for a in sounddevice.query_hostapis()])
print("outputs:", mic.list_outputs(sounddevice) or "none")
sink = mic.MicSink()
sink.feed(mic.make_frame(0, 48000, bytes(960)))
end = time.time() + 10
while time.time() < end and not sink.error and sink.stream is None:
    time.sleep(0.1)
dev = mic.find_device(sounddevice)
if dev is None:
    ok = sink.stream is None and sink.no_cable and "VB-CABLE" in sink.error
    print(("ok   " if ok else "FAIL ") + "no VB-CABLE here: " + sink.error)
else:
    ok = sink.stream is not None
    print(("ok   " if ok else "FAIL ") + "plays into " + str(sink.device) + " " + sink.error)
sink.close()
sys.exit(0 if ok else 1)

"""Pretend to be the Padthru TV app, to test the PC side without a Samsung TV.

    python3 tools/fake_tv.py [PC address]        (default: 127.0.0.1)

It connects the way the TV does, then presses every button, moves both sticks
and pulls the triggers of one controller, slowly enough to follow in a
controller test screen (Steam: Settings > Controller; Windows: joy.cpl;
Linux: evtest or jstest-gtk). Rumble sent back by a game is printed.

The first time, it pairs like the TV: type the code the PC shows. The pairing key is
kept in fake-tv.json next to this script (delete it to pair again).

Needs the `websockets` package. On Linux it uses the copy inside an installed
Padthru, so nothing extra is needed there.
"""
import asyncio
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pc"))
import securelink as S  # noqa: E402

try:
    import websockets
except ImportError:
    pyz = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "padthru", "padthru.pyz")
    if not os.path.exists(pyz):
        sys.exit("Please install websockets first: pip install websockets")
    sys.path.insert(0, pyz)
    import websockets  # noqa: F811

PORT = 47811
KEYS = os.path.join(HERE, "fake-tv.json")


def load_keys():
    try:
        with open(KEYS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


async def sign_in(ws):
    """Pair if needed, sign in, and return the encrypted channel (what tv/main.js does)."""
    keys = load_keys()
    tv_id = bytes.fromhex(keys.setdefault("tv", os.urandom(S.ID_LEN).hex()))
    n_tv = os.urandom(S.NONCE_LEN)
    await ws.send(json.dumps({"hello": {"app": "padthru-tv", "v": "fake-tv", "tv": tv_id.hex(), "n": n_tv.hex(), "sec": 1}}))
    reply = json.loads(await ws.recv())
    print(f"Connected to {reply.get('name')} (Padthru {reply.get('v')})")
    if reply.get("sec") not in ("auth", "pair"):
        sys.exit(f"The PC refused the link ({reply.get('sec')}): it's too old or pairing is paused.")
    pc_id, sid = reply["id"], n_tv + bytes.fromhex(reply["n"])
    key = keys.get(pc_id)
    if reply["sec"] == "auth" and not key:
        await ws.send(json.dumps({"pair": 1}))
        reply = json.loads(await ws.recv())
    while reply.get("sec") == "pair" or not key:
        pin = (await asyncio.get_running_loop().run_in_executor(None, input, "Code shown on the PC: ")).replace(" ", "")
        x = S.PinExchange(pin, sid, tv_id, bytes.fromhex(pc_id))
        await ws.send(json.dumps({"pake": x.public.hex()}))
        reply = json.loads(await ws.recv())
        if "pake" not in reply:
            sys.exit("The PC stopped pairing (too many wrong codes).")
        confirm_tv, confirm_pc, new_key = x.finish(bytes.fromhex(reply["pake"]), True)
        if S.unhex(reply.get("ok"), 32) != confirm_pc:
            print("Wrong code, try again.")
            reply = {"sec": "pair"}
            continue
        await ws.send(json.dumps({"ok": confirm_tv.hex()}))
        key = keys[pc_id] = new_key.hex()
        with open(KEYS, "w", encoding="utf-8") as f:
            json.dump(keys, f)
        print("Paired.")
        reply = {}
    base = S.session_base(bytes.fromhex(key), sid)
    await ws.send(json.dumps({"auth": S.proof(base, "tv").hex()}))
    reply = json.loads(await ws.recv())
    if S.unhex(reply.get("auth"), 32) != S.proof(base, "pc"):
        sys.exit(f"The PC didn't sign in ({reply}). Delete {KEYS} to pair again.")
    print("Signed in, the link is encrypted.")
    return S.Channel(base, True)
BUTTONS = ["A", "B", "X", "Y", "LB", "RB", "LT", "RT", "Back", "Start", "LS", "RS", "Up", "Down", "Left", "Right"]


async def main(host):
    state = {"b": [0.0] * 17, "a": [0.0] * 4}
    async with websockets.connect(f"ws://{host}:{PORT}/", open_timeout=5) as ws:
        ch = await sign_in(ws)

        async def send_loop():
            first = True
            while True:
                msg = {"i": 0, "b": state["b"], "a": state["a"]}
                if first:
                    msg.update(id="Padthru fake TV", m="standard")
                    first = False
                await ws.send(ch.seal(json.dumps(msg)))
                await asyncio.sleep(1 / 30)

        async def recv_loop():
            async for raw in ws:
                raw = ch.open(raw) if isinstance(raw, bytes) else None
                if raw is None:
                    continue
                msg = json.loads(raw)
                if "r" in msg:
                    print(f"  rumble from a game: strong {msg['r'][1]}, weak {msg['r'][2]}")

        tasks = [asyncio.create_task(send_loop()), asyncio.create_task(recv_loop())]
        await asyncio.sleep(1)
        for i, name in enumerate(BUTTONS):
            print("press", name)
            state["b"][i] = 1.0
            await asyncio.sleep(0.5)
            state["b"][i] = 0.0
            await asyncio.sleep(0.25)
        print("press Share + Options (Guide)")
        state["b"][8] = state["b"][9] = 1.0
        await asyncio.sleep(0.5)
        state["b"][8] = state["b"][9] = 0.0
        for stick in (0, 2):
            print("circle", "left stick" if stick == 0 else "right stick")
            for step in range(60):
                t = step / 60 * 2 * math.pi
                state["a"][stick], state["a"][stick + 1] = round(math.cos(t), 3), round(math.sin(t), 3)
                await asyncio.sleep(1 / 30)
            state["a"][stick] = state["a"][stick + 1] = 0.0
        print("Done. Leaving the controller connected for 10 s so you can test rumble in a game; Ctrl+C to quit.")
        await asyncio.sleep(10)
        for t in tasks:
            t.cancel()


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    try:
        asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"))
    except KeyboardInterrupt:
        pass
    except OSError as e:
        sys.exit(f"Could not reach Padthru: {e}")

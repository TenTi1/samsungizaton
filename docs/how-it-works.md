# How Padthru works

Padthru has two halves that talk over your home network.

## TV app (`tv/`)

A small Tizen web app.

1. **Picture.** On start it asks the TV for its HDMI inputs (`tizen.systeminfo`, property `VIDEOSOURCE`) and shows the chosen one full screen with the TV Window API (`tizen.tvwindow.setSource` + `show`, public `tv.window` privilege). The page itself is transparent, so the HDMI picture is drawn behind it. Because the TV is still showing an HDMI source, Game Mode, HDR and the full resolution and refresh rate stay in effect.
2. **Controllers.** It reads the controllers paired to the TV with the standard [Gamepad API](https://developer.mozilla.org/docs/Web/API/Gamepad_API) every 4 ms. It sends the state when something changes, and at least every 100 ms as a keep-alive.
3. **Finding the PC.** It first tries the last PC it connected to. Failing that, it asks the TV for its own address and sends a small HTTP request (`GET /padthru`) to every address on that `/24` subnet, 32 at a time, on port **47811**. Only the PC that answers gets the WebSocket connection. A full search takes about 10 seconds. You can also type the address under **Green → Settings**.

   *Why HTTP and not WebSockets for the search?* The TV's browser deliberately slows down new WebSocket attempts after many failed ones (a defense against port scanning). A WebSocket-based search therefore often walked right past the PC.

The TV's PS / Home button is handled by the TV itself and never reaches apps.

## PC app (`pc/`)

One Python program with a small backend per operating system:

| | Windows | Linux |
|---|---|---|
| Shipped as | `Padthru.exe` (PyInstaller, tray app) | `padthru-linux.pyz` (zipapp, systemd user service) |
| Virtual controller | [ViGEmBus](https://github.com/nefarius/ViGEmBus) through [vgamepad](https://github.com/yannbouteiller/vgamepad) (`vpad_windows.py`): an Xbox 360 or DualShock 4 target | the kernel's `uinput`, pure Python `ioctl` calls (`vpad_linux.py`): looks like the `xpad` or `hid-playstation` driver's device |
| Rumble from games | ViGEm notification callback | `FF_RUMBLE` effects uploaded to the virtual device |

What both do:

- Listen on TCP **47811** (WebSocket) on all interfaces.
- Create a virtual controller per TV controller. In the default *auto* mode, a Sony controller (vendor `054c` in the TV's controller ID) gets a **DualShock 4** and anything else an **Xbox 360** controller. `--pad` or the tray menu forces one; the choice is saved in `settings.json` next to the log. If the kind changes, the virtual controller is replaced.
- Map the W3C *standard* gamepad layout onto it. **Share + Options** pressed together become the **Guide** / **PS** button, since the TV keeps the PS button. Button 17 (the DualShock touchpad click, when the TV reports it) becomes the touchpad click, or Back on an Xbox controller.
- Optionally run your own commands from the **Guide / PS** button: `guide_tap` (short press) and `guide_hold` (held for `guide_hold_seconds`, default 1.5) in `settings.json`. While one is set, the button goes to the command instead of the virtual controller (`"guide_passthrough": true` sends it to both). Handy as a console-style home button: tap for your launcher, hold to close the game.
- Release every input if the TV goes quiet for 600 ms (app closed, Wi-Fi drop), so nothing stays held down.
- Forward rumble requests from games back to the TV.

## Protocol

Discovery: `GET http://<pc>:47811/padthru` returns `{"padthru": 1, "v": "0.3.0", "name": "MY-PC"}`. Plain HTTP; it carries no input.

### Handshake (plain JSON text messages)

| Direction | Message | Meaning |
|---|---|---|
| TV → PC | `{"hello": {"app": "padthru-tv", "v": .., "tv": <id>, "n": <nonce>, "sec": 1}}` | `tv`: this TV's random 16-byte id, `n`: a fresh 16-byte nonce (hex). |
| PC → TV | `{"padthru": 1, "v": .., "name": "MY-PC", "id": <pc id>, "n": <nonce>, "sec": ..}` | `sec`: `"auth"` (the PC knows this TV: sign in), `"pair"` (the PC now shows a code), `"locked"` (too many wrong codes, try later), `"required"` (the app can't pair: update it). |
| TV → PC | `{"pake": <32 bytes>}` | Pairing: the TV's public value, made from the typed code. |
| PC → TV | `{"pake": <32 bytes>, "ok": <32 bytes>}` | The PC's public value and its key confirmation. The TV checks it; a mismatch means a wrong code. |
| TV → PC | `{"ok": <32 bytes>}` | The TV's key confirmation. The PC saves the pairing key. |
| TV → PC | `{"pair": 1}` | The TV has no key for a PC that knows it: show a code again. |
| TV → PC | `{"auth": <32 bytes>}` | Sign-in proof from the pairing key. |
| PC → TV | `{"auth": <32 bytes>}` | The PC's proof. From here on, only encrypted binary messages count. |

### After sign-in (encrypted binary messages)

Each message below is JSON, sent as a binary frame `counter (8 bytes) | ciphertext | tag (16 bytes)`.

| Direction | Message | Meaning |
|---|---|---|
| TV → PC | `{"i": 0, "b": [..], "a": [..]}` | Controller `i` (0–3): button values `b` (0–1) and axes `a` (−1–1) in standard-mapping order. The first message also carries `id` and `m` (mapping). |
| TV → PC | `{"i": 0, "gone": 1}` | Controller disconnected; release its inputs. |
| PC → TV | `{"r": [0, large, small]}` | Rumble for controller 0, motor strengths 0–255. |
| TV → PC | `{"kb": ["KeyA", 1]}` | Keyboard mode: a key by its `KeyboardEvent.code`, 1 down / 0 up. |
| TV → PC | `{"mm": [dx, dy]}` | Keyboard mode: relative mouse movement (Pointer Lock `movementX/Y`, summed every 4 ms). |
| TV → PC | `{"mb": [n, 1]}` | Keyboard mode: mouse button `n` (0 left, 1 middle, 2 right, 3 back, 4 forward), 1 down / 0 up. |
| TV → PC | `{"mw": [dy, dx]}` | Keyboard mode: wheel steps (positive dy = down). |
| TV → PC | `{"kr": 1}` | Keyboard mode ended: let go of every key and button. |
| PC → TV | `{"k": [0, "Xbox 360"]}` | Which virtual controller the PC made for controller 0. |
| TV → PC | `{"log": "..."}` | Diagnostic line, written to the PC log. |
| TV → PC | `{"probe": {"test": "keydown", "t": 0, "data": {..}}}` | One result of the capability test (Blue), written as a JSON line to `probe.log`. |
| TV → PC / PC → TV | `{"ping": t}` / `{"pong": t}` | Round-trip check. |
| PC → TV | `{"app": {"v": "0.6.0-izaton.7", "h": <sha-256>}}` | Right after sign-in: the TV app version this PC has (see *TV app updates*). |
| TV → PC | `{"getapp": 1}` | Send me that version. |
| PC → TV | `{"appb": {"v", "h", "html", "styles": [[name, text]], "scripts": [[name, text]]}}` | The TV app's files. |

### TV app updates

A Samsung TV only lets Samsung and its partners install packages, so a sideloaded app can't reinstall itself. Instead the installed package is a shell: `tv/boot.js` runs either the files inside the package or a newer copy the paired PC sent, kept in `localStorage`.

- The PC reads the TV app from its own copy of `tv/` (bundled into `Izaton.exe` and the `.pyz`): the markup between the `<!-- izaton:app -->` markers in `index.html`, the stylesheet `link#app-style` and the scripts named in boot.js's `data-scripts`. The fingerprint `h` is SHA-256 over `"izaton-app1", "html", markup, "css", name, text, …, "js", name, text, …` joined by zero bytes (`app_hash()` / `appHash()`).
- The TV compares `h` with the copy it runs (for the packaged files it reads them back once). If they differ it asks with `getapp`, right away when it has just started or no controller is in use, otherwise when **Güncelle** is pressed. It checks the fingerprint of what arrives, saves it and restarts.
- Only a signed-in, encrypted link carries updates, so only the paired PC can change the TV's code. The PC is already trusted with the controller input; the TV app itself has no more privileges than its package grants.
- If the PC's copy fails to start (a script error before `main.js` reports in, or two starts in a row that never got there), boot.js deletes it and runs the packaged files, and says so on screen.

### Pairing and encryption

All in `pc/securelink.py` and `tv/securelink.js` (the same code twice, tested against each other). `kdf(key, label, ...)` is HMAC-SHA256 over `"padthru1 " + label + 0x00 + ...`; `sid` is the TV nonce followed by the PC nonce.

- **Pairing (CPace-style PAKE).** Base point `G = Elligator2(SHA-256("padthru1 pair" 0x00 sid tv_id pc_id code))` on Curve25519. Each side picks a random scalar and sends `X25519(scalar, G)`; both compute `K = X25519(own scalar, other's value)` (an all-zero result is refused). `master = kdf(K, "pake", sid, tv_id, pc_id, Y_tv, Y_pc)`, confirmations `kdf(master, "confirm tv" / "confirm pc")`, pairing key `kdf(master, "pairing key")`. A passive listener learns nothing; an active attacker can test one code per run, and the PC limits runs (3 per code, 10 wrong per hour).
- **Sign-in.** `base = kdf(pairing key, "session", sid)`; proofs `kdf(base, "auth tv" / "auth pc")`.
- **Messages.** Keys `kdf(base, "t2p enc" / "t2p mac" / "p2t enc" / "p2t mac")`. Keystream block `j` = `HMAC(enc key, counter ‖ j)`; tag = first 16 bytes of `HMAC(mac key, counter ‖ ciphertext)`. Counters start at 1 and must go up, so replays are dropped.

Why not TLS (`wss://`)? The TV's browser would need to trust a self-signed certificate made by the PC, which a packaged Tizen app can't be told to do. Why HMAC for encryption and not AES or ChaCha20? Python's standard library has no cipher but runs HMAC-SHA256 in C, so the Linux app stays a single file with no dependencies and a message costs about 20 microseconds; the TV's ES5 JavaScript does the same without BigInt or WebCrypto.

## Files

| Path | What it is |
|---|---|
| `tv/config.xml` | Tizen manifest (package `PadthruApp`, privileges) |
| `tv/boot.js` | Loader: runs the packaged app or the update from the PC (see *TV app updates*) |
| `tv/main.js` | Everything the TV app does |
| `tv/probe.js` | Capability test (Blue): keyboard, mouse, Pointer Lock, microphone ([docs](capability-test.md)) |
| `tv/securelink.js`, `pc/securelink.py` | Pairing and encryption (see above) |
| `pc/padthru.py` | The PC app: network, controller mapping, tray (Windows) |
| `pc/vpad_windows.py`, `pc/vpad_linux.py` | Virtual controller backends |
| `pc/vendor/vgamepad` | Vendored vgamepad 0.2.0 (see below) |
| `linux/install.sh` | Linux installer, published as `install-linux.sh` |
| `tools/build.ps1` | Builds all release files |
| `tools/build_pyz.py` | Builds `padthru-linux.pyz` (any OS) |
| `tools/fake_tv.py` | Acts like the TV app, for testing without a TV (pairs like the TV) |
| `tests/securelink.py` | Pairing and encryption tests, including the real TV app in Node.js against the bridge |
| `tools/make_icon.py` | Draws the icons |
| `tools/lagtest.html` | Millisecond timer for latency tests |

**Why vendor vgamepad?** Installing it with pip launches the ViGEmBus installer wizard every time. The PC app only needs its Python code and `ViGEmClient.dll`, and users install ViGEmBus once themselves.

<p align="center">
  <img src="tv/icon.png" width="112" alt="Izaton logo">
</p>

<h1 align="center">Izaton</h1>

<p align="center">
  <b>Play on your PC from the Samsung TV: controllers, keyboard, mouse and headset mic, all plugged into the TV.</b><br>
  The picture stays on the HDMI cable. Only your input travels over the home network.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/PC-Windows%2010%20%7C%2011-0078D6.svg" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/TV-Samsung%20Tizen%2010-1428A0.svg" alt="Samsung Tizen TVs">
  <a href="../../actions/workflows/test.yml"><img src="../../actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
</p>

---

## What it does

Your gaming PC sends its picture to the TV over HDMI (a long cable, fiber HDMI or an
HDMI-over-Ethernet extender). Izaton is the missing half: a TV app that shows that HDMI
input full screen and sends everything you plug into the TV to the PC.

```mermaid
flowchart LR
    PC["🖥️ Windows PC<br/>Izaton.exe"] -- "HDMI<br/>native picture" --> TV["📺 Samsung TV<br/>Izaton (TV app)"]
    In["🎮 Controllers · ⌨️ Keyboard · 🖱️ Mouse · 🎧 Headset mic"] --> TV
    TV -- "home network" --> PC
    PC --> Out["Virtual controllers, keyboard, mouse<br/>and microphone for your games"]
```

## Features

- **Up to 4 controllers.** Controllers paired to the TV (Bluetooth or USB) show up on the PC
  as an **Xbox 360** controller, or a **DualShock 4** for PlayStation pads. Pick the type in
  the control panel. A controller plugged into the PC itself takes over while it's there.
- **Keyboard and mouse.** A keyboard and mouse plugged into the TV type and move on the PC.
  While the Izaton app is open they always go to the PC: just type, click once to lock the
  mouse to the app, and play. Every keyboard key goes to the PC (arrows, Enter and **Esc** too;
  Esc never closes the TV app). Only the remote drives Izaton's panel: **Back** opens it.
- **F1–F12 with Caps Lock.** The TV keeps the F keys for itself, so hold **Caps Lock** and
  press **1 … 0, \*, -** for **F1 … F12**. A short Caps Lock press still toggles Caps Lock.
- **Headset microphone.** The mic of a headset plugged into the TV (USB-C headsets work best)
  becomes a microphone on the PC through the free VB-CABLE driver. Pick *CABLE Output* in
  Discord or your game. See [docs/microphone.md](docs/microphone.md).
- **Native picture.** 4K, HDR and high refresh rates pass straight through, with the TV's
  Game Mode still on. Nothing is streamed or compressed.
- **Updates itself.** Izaton.exe checks for new builds and installs them from the control
  panel, then sends the new TV app to the TV by itself. You reinstall `Izaton.wgt` only rarely.
- **Finds the PC by itself.** No addresses to type in most homes; you can still set one in
  Settings on the TV.
- **Control panel.** Click the tray icon: connection status, controller type, keyboard
  and mouse, microphone, start with Windows, updates and logs, all in one place.

## Requirements

| | |
|---|---|
| **TV** | A Samsung smart TV with Developer Mode. Built and tested on Tizen 10. |
| **PC** | Windows 10 or 11 (64-bit). |
| **Picture** | The PC connected to the TV over HDMI, by any means. |
| **Network** | TV and PC on the same home network. |
| **Controllers** | The free **[ViGEmBus](https://github.com/nefarius/ViGEmBus/releases/latest)** driver. |
| **Microphone** | The free **[VB-CABLE](https://vb-audio.com/Cable/)** driver (only if you want the mic). |

Izaton starts without either driver. The control panel shows a **Get ViGEmBus** or
**Get VB-CABLE** link while one is missing; keyboard and mouse work without both.

## Installation

### 1. On the PC

1. Download **`Izaton.exe`** from the latest [release](../../releases) and put it in a folder
   of its own, for example `%LOCALAPPDATA%\Izaton`.
2. Run it. When Windows Firewall asks, **allow access on Private networks**.
3. Install **ViGEmBus** (for controllers) and, if you want the mic, **VB-CABLE**. The links
   are in the control panel; restart Windows if an installer asks.
4. Turn on **Start with Windows** in the control panel if you want it always ready.

> **Antivirus.** Izaton.exe is not signed, and Kaspersky in particular may delete it. Add the
> Izaton folder as an exclusion and mark Izaton.exe as a trusted application.
> Step by step: [docs/antivirus.md](docs/antivirus.md).

### 2. On the TV

You do this once; later TV app updates come from the PC.

1. **Developer Mode.** Open **Apps** on the TV and type **1 2 3 4 5** with the remote (or the
   **123** on-screen keypad). Switch Developer Mode **On**, enter your PC's IP address (shown
   in Izaton's control panel) as **Host PC IP**, and restart the TV.
2. **Install `Izaton.wgt`** from the same release with
   [Apps2Samsung](https://github.com/Apps2Samsung/Apps2Samsung) (choose the custom `.wgt`
   option) or Tizen Studio with your own Samsung certificate.
3. **Picture settings** for the PC's HDMI port, under *Settings → General → External Device
   Manager*: **Input Signal Plus: On** (for 4K and HDR) and **Game Mode: On** (lowest lag).

### 3. Plug in and play

Pair controllers in the TV's Bluetooth settings or plug them into its USB ports, plug in your
keyboard, mouse and headset, and open **Izaton** from the TV's apps.

## Using it

On the TV, press **Back** on the remote to show the panel (arrows pick, OK opens, Back hides it;
hold Back to leave the app). Its tiles:

| Tile | What it does |
|---|---|
| **Mic** | Turns the headset microphone on or off. |
| **Settings** | PC address and HDMI input (arrows change values, no number keys needed). |
| **Tests** | Keyboard test, audio and mic test, USB test. |
| **Update** | Fetches a newer TV app from the PC right away. |
| **Hide** | Hides the panel. |

Notes:

- The TV's Home / PS button belongs to the TV. For the PS or Guide button on the PC, press
  **Share + Options** together.
- Windows won't let a normal app type into a program that runs as administrator.
- The TV doesn't give apps the DualShock's gyro, touchpad or light bar.

## Troubleshooting

| Problem | Fix |
|---|---|
| **TV keeps looking for the PC** | Is Izaton in the PC's tray? Allow Izaton on Private networks in Windows Firewall, or set the PC's address in **Settings** on the TV. |
| **Controller does nothing** | Control panel → if it says *ViGEmBus driver is not installed*, click **Get ViGEmBus**, install it and restart if asked. |
| **No microphone on the PC** | Install VB-CABLE (**Get VB-CABLE** link) and pick *CABLE Output* as the mic in your app. Keep your speakers as Windows' output. |
| **Izaton.exe disappeared** | Your antivirus removed it. See [docs/antivirus.md](docs/antivirus.md). |
| **"Port 47811 is already in use"** | Izaton (or the original Padthru) is already running. |
| **Black screen** | Pick the PC's HDMI input in **Settings** on the TV. |

More: [docs/troubleshooting.md](docs/troubleshooting.md).

## Security

While Izaton is in development, **pairing is off**: the TV connects without a code and the
link is not encrypted, so use it on your home network only. The pairing code and encrypted
link are built in and come back on before the first public release
(`"require_pairing": true` in `settings.json` turns them on now). How it works:
[docs/how-it-works.md](docs/how-it-works.md#pairing-and-encryption).

## Building from source

```powershell
powershell -ExecutionPolicy Bypass -File tools\build.ps1
```

This builds `Izaton.exe` and `Izaton.wgt` into `dist\` (Python 3.10+ on Windows). Every merge
into `main` also builds them on GitHub Actions and publishes a `build-N` release, which is
what Izaton.exe updates itself from. To run from source:
`pip install -r pc\requirements.txt`, then `python pc\padthru.py --console --debug`.
[`tools/fake_tv.py`](tools/fake_tv.py) acts like the TV app when no TV is at hand.

Linux PC support and the Android TV box app are inherited from Padthru and are not tested
in Izaton yet ([docs/linux.md](docs/linux.md), [docs/android.md](docs/android.md)).

## Credits

Izaton started from **[Padthru](https://github.com/labanmne/padthru)** by labanmne (MIT
license, kept in [LICENSE](LICENSE)). Thank you!

It also builds on [ViGEmBus](https://github.com/nefarius/ViGEmBus),
[vgamepad](https://github.com/yannbouteiller/vgamepad), [VB-CABLE](https://vb-audio.com/Cable/),
[websockets](https://github.com/python-websockets/websockets),
[pystray](https://github.com/moses-palmer/pystray), [Pillow](https://python-pillow.org/) and
[Apps2Samsung](https://github.com/Apps2Samsung/Apps2Samsung). See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE). Samsung and Tizen are trademarks of Samsung Electronics; this project is not
affiliated with or endorsed by Samsung.

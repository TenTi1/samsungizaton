# Changelog

All notable changes are listed here. The project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- **Hold OK to open the panel.** Arrows never open the Izaton panel any more: with it hidden they always go to the PC. A short press of OK (or keyboard Enter) is Enter on the PC; holding the remote's OK for about 0.7 s opens the panel. Remote Back still opens it too.
- **Keyboard and mouse always go to the PC** while the Izaton app is open: no Keyboard / Mouse tile or mode any more. Only the remote drives the panel: remote **Back** opens it, arrows and OK move in it, Back hides it, a held Back (Exit) leaves the app. With the panel hidden every keyboard key, arrows/Enter/Esc included, goes to the PC (keyboard 1–4 no longer pick HDMI inputs). Test screens and pairing still get the keys while they're open.
- **Typing line in the keyboard test**: what you type shows under the keyboard as the TV gives it (repeats included, Backspace deletes), so typing can be checked by eye; the last 200 characters go to probe.log too.
- **Mouse speed** in the control panel (0.25× to 1.5×, saved as `mouse_speed`; default 0.5×, since 1× felt far too fast). Fractions carry over, so slow movements still move.
- **Held keys repeat on Windows** like a real keyboard (after 0.5 s, 30 per second): SendInput doesn't repeat by itself, so a held Backspace or arrow acted only once.
- **Key timing in the keyboard test** and in each keyboard/mouse session: how long keys waited before the TV app got them, and presses without a release (or the other way round), to find where keys stick or get lost.
- **Keyboard/mouse mode turns on by itself.** A key only a keyboard has (letters, digits, Space, Shift, ...) or moving/clicking the mouse with no panel on screen starts keyboard/mouse mode, and that first key goes to the PC too. So keyboard 1–4 no longer switch HDMI inputs. Arrows, Enter and Esc still drive the panel, since the remote sends the same keys. After leaving with Back, the mouse waits 3 s before it can turn the mode on again.
- **Keyboard/mouse diagnostics.** Each keyboard/mouse session now leaves one line in the TV's and one in the PC's log: keys, clicks, mouse moves, wheel, whether the pointer locked, and on Windows how many inputs `SendInput` refused (a program running as administrator in front, or the lock screen). Input that arrives while the feature is off or paused for a PC controller says so in the log.
- **"Get ViGEmBus" link.** Without the ViGEmBus driver Izaton.exe no longer quits: it offers the download page once, keeps keyboard, mouse and microphone working, and the control panel's Controller section shows *ViGEmBus driver is not installed* with a **Get ViGEmBus** link (like *Get VB-CABLE* for the mic). Once the driver is installed, controllers start working within a few seconds, no restart of Izaton needed.
- New README written for Izaton.
- **Microphone from the TV.** The microphone of a headset plugged into the TV is sent to the PC (16-bit PCM, 48 kHz, 10 ms binary frames, encrypted when paired; `tv/mic.js`) and played into the free VB-CABLE virtual cable (`pc/mic.py`, PortAudio through `sounddevice`, WASAPI), so Discord and games can pick *CABLE Output* as their microphone. 30 ms jitter buffer, catches up by itself. Switch: control panel *Microphone from the TV* (shows whether it's live or VB-CABLE is missing), right-click menu, and the new **Mic** tile on the TV; a *Mic on* badge with a level bar on the TV while it runs. Setup: [docs/microphone.md](docs/microphone.md). TV app 0.6.0-izaton.12. `tests/microphone.py` (the real TV app in Node.js with a fake headset, plain and encrypted), `tests/mic_windows.py`.

### Changed
- **Keyboard 1–4 and F1–F4 no longer act on the TV's main panel (0.6.0-izaton.16).** The TV sends a keyboard's number row and F1–F4 with the same keyCodes as the remote's number and color keys, so typing 1–4 switched the HDMI input (and F1–F4 opened the panel, Settings or the tests). These shortcuts now answer only the remote (no keyboard `code`); keyboard keys do nothing there. In keyboard/mouse mode they already go to the PC. Comes from the PC as an update, no reinstall.
- **Esc no longer closes the TV app (0.6.0-izaton.15).** The TV treats a keyboard's Esc as the remote's Back key and a held Esc as Exit, which closed the app. The app now registers Exit, so a held Esc does nothing on the TV; on the main panel Esc only shows or hides the panel (Back on the remote still leaves the app, the remote's Exit too). In keyboard/mouse mode every Esc press goes to the PC as one tap, and the mode is left with **Back** on the remote or **Ctrl + Alt + Backspace** (holding Esc for 2 s is gone). While the mode or the keyboard test is on, the remote keys the TV makes out of keyboard shortcuts (F6 Source, F7 Channel List, F8–F10 volume, F11/F12 channel, Win → Menu, plus Info/Tools/Guide/Search) are registered, so the TV doesn't act on them and keyboard keys go to the PC; the remote's own volume keys still change the volume (needs the new `tv.audio` privilege, so reinstall `Izaton.wgt` once; without it the volume keys are left to the TV). Which keys the TV gave up and any unusual key codes are written to the PC log.
- **TV app polish (0.6.0-izaton.13).** The page stays blank until the app that runs is set up, so the installed copy's old look no longer flashes up before the PC's newer copy (needs `Izaton.wgt` reinstalled once; the shell in `boot.js`/`index.html` can't be updated from the PC). A newly installed `Izaton.wgt` now wins over an older copy kept from the PC. The main panel has one fixed size: status lines stay on one line, the six tiles are a fixed grid shared with the Tests row, update news shows over the key hints. Settings is a list of rows: ▲ ▼ picks a row, ◀ ▶ changes the PC address (no number keys needed) or the HDMI input, and moves between Save / Find my PC / Cancel. Holding Back or Esc to leave the keyboard test, keyboard/mouse mode, Settings or the Tests row no longer also closes the app: Back does nothing more until the key is let go.
- **Start with Windows uses a Startup folder shortcut**, not the `Run` registry key: Kaspersky deleted the unsigned Izaton.exe as soon as it wrote itself there. An older build's `Run` entry is moved to the shortcut by itself. Izaton.exe now unpacks its Python files to `%LOCALAPPDATA%\Izaton\runtime` instead of a random `%TEMP%\_MEI…` folder (Kaspersky rolled those back). The release build also compiles PyInstaller's bootloader from source, adds version information to the exe and skips UPX, so scanners are less likely to flag it. What to do if an antivirus deletes it anyway, and how to report a false positive: [docs/antivirus.md](docs/antivirus.md). `tests/autostart_win.py` (new Windows job in the tests).
- **Pairing is off for now** (while the app is being developed). A new TV connects without a code and the link is not encrypted; a TV that is already paired keeps signing in, encrypted. Updates from the PC work either way. Turn pairing back on with `--require-pairing` or `"require_pairing": true` in `settings.json` (next to the log). TV app 0.6.0-izaton.8.

### Added
- **Izaton.exe updates itself.** Every merge into main publishes a GitHub release `build-N` with Izaton.exe, Izaton.wgt and SHA256SUMS.txt. Tray menu **Check for updates** downloads the newer exe, checks its SHA-256, swaps it in (the running one becomes Izaton.old.exe, removed after the restart) and restarts; the TV then takes the new TV app by itself. It also checks every 6 hours and shows a notification. The repository is private, so the first time it asks for a read-only GitHub key (fine-grained token, *Contents: read*), opening GitHub's token page filled in; the key is kept in settings.json (tray menu **Update key…** to change it). `tests/updater.py`.
- **F1–F12 through Caps Lock.** The TV keeps F1–F12 for itself (they never reach the app), so in keyboard/mouse mode holding **Caps Lock** turns the number row `1 … 0 * -` into F1 … F12; Caps Lock on its own still toggles. The app also asks for the keys with the Keyboard Lock API and registers any F keys the TV offers, and logs the TV's key list once. The test screen shows the combination too.
- `tv/errlog.js` keeps the last JS error, so when the copy of the app from the PC fails to start, the next start writes why to the PC log.
- **Keyboard and mouse test screen** (on-screen button *Klavye testi*, `tv/kbtest.js`): a drawn keyboard (Turkish Q labels) and mouse; a key or button pressed once stays green, a held one lights up yellow. Keys that aren't drawn are listed, the last key shows its code, key and keyCode, and the results go to `probe.log` when the screen closes (Back, or hold Esc for 2 s).
- **Keyboard and mouse from the TV.** A keyboard and mouse plugged into the TV now work on the PC. Press **Klavye/Mouse** on screen; the first click locks the mouse to the app (Pointer Lock), then keys, buttons, the wheel and mouse movement go to the PC, which types and moves through a virtual keyboard and mouse (Windows `SendInput` with scan codes, so it doesn't depend on the PC's keyboard layout; Linux `uinput`). Leave with **Back** on the remote or by holding **Esc** for 2 seconds; a short Esc still reaches the PC. Held keys and buttons are let go when the mode ends or the TV leaves. The tray menu item *Keyboard and mouse from the TV* (settings.json `"keyboard_mouse"`) turns it off. Windows won't let a normal app type into a program that runs as administrator. `tests/keyboard_mouse.py`.
### Added
- **The PC updates the TV app.** A Samsung TV won't let a sideloaded app reinstall itself, so `Izaton.wgt` is now a shell (`tv/boot.js`) around the app. Right after sign-in the PC says which TV app version it has; a TV that runs another one asks for it, gets the files over the paired, encrypted link, checks their SHA-256 fingerprint, keeps them and restarts with them. Right after starting, or with no controller in use, this happens by itself; otherwise the TV shows that an update is ready. **Güncelle** on screen checks right away. A copy from the PC that fails to start is thrown away and the installed files run again. So updating `Izaton.exe` updates the TV too; reinstall `Izaton.wgt` only when its privileges or icon change. `--tv-app FOLDER` sends a TV app from a folder (for development).

### Changed
- **New name: Izaton.** This project started from [Padthru](https://github.com/labanmne/padthru). The Windows app is now `Izaton.exe` and keeps its log, settings and test results in `%LOCALAPPDATA%\Izaton` (Linux: `~/.local/state/izaton`). The TV app is `Izaton.wgt`, a separate app on the TV (package `IzatonApp1`), so it installs next to an old Padthru instead of replacing it. The network protocol and port 47811 are unchanged, so don't run Izaton and Padthru on the same PC at once.

### Added
- **TV capability test (Blue on the remote).** A first step toward keyboard, mouse, headset and microphone support: the TV app reports which keyboard keys reach it, mouse buttons, wheel and movement, whether Pointer Lock works, the audio devices it can see (a USB headset, for example), a 5-second microphone level test through `getUserMedia`, a test tone, and Samsung's `webapis.microphone`. Results go to `probe.log` next to the PC log (tray menu *Open TV test results*). The TV app now asks for the mouse (`pointing-device-support`), turns off the right-click floating menu, and requests the `mediacapture` and Samsung `microphone` privileges. See [docs/capability-test.md](docs/capability-test.md).
- **On-screen buttons** for remotes without number or color keys: OK shows the info panel, the arrows pick a button (settings, capability test, USB test, hide), OK presses it; a mouse can click them. The settings and the capability test have their own buttons too (`tv/ui.js`).
- `tests/probe_log.py`.
- **Guide/PS button actions.** `guide_tap` and `guide_hold` in settings.json are commands the PC app runs on a short press of the Guide/PS button (or Share + Options) and when it's held for `guide_hold_seconds` (default 1.5). Use them to build a console-style home button, e.g. tap to show your launcher and hold to close the running game. While an action is set, the button isn't passed to the virtual controller, so Steam and the Game Bar don't react to it; `"guide_passthrough": true` passes it anyway.
- `tests/guide_actions.py`: tap, hold, pass-through and the Share + Options combo, without a virtual controller driver.

## [0.5.0] - 2026-11-08

### Added
- **Step aside for a controller plugged into the PC.** While a controller is connected to the PC itself (USB or Bluetooth), the PC app unplugs its virtual controllers and ignores the TV and box, so games see only the real controller instead of two (one of them idle). It checks every 2 seconds; when the controller is gone, the TV's next input brings the virtual controller back. Virtual controllers from other programs (Steam, DS4Windows, ViGEm) don't count. On by default; tray menu *Step aside when a controller is plugged into this PC* or `--step-aside on|off`, saved in settings.json. Windows (SetupAPI) and Linux (sysfs/udev).
- `tests/step_aside.py`: the pause logic end to end with a fake TV, Linux detection on a fake `/sys` tree, Windows detection next to a ViGEm DualShock 4.

## [0.4.1] - 2026-11-07

### Added
- **Controller auto-off** in the box app's background mode: when the TV goes to standby (HDMI-CEC) or after 15 minutes without use (`auto_off_minutes` in `/data/local/tmp/padthru/settings.properties`), wireless controllers are disconnected, so a DualShock switches itself off. Android 13+.

### Fixed
- Box helper on Android 14: register the Bluetooth service handle (`BluetoothFrameworkInitializer`), which `app_process` processes don't get by themselves.

## [0.4.0] - 2026-11-07

### Added
- **Android TV box app** (`android/`, [docs/android.md](docs/android.md)). An Android 12+ TV box can be the controller side instead of the Samsung TV app, so any TV works and the TV shows the PC on its own HDMI input. Controllers pair to the box over Bluetooth or plug into its USB port. Android exposes more than Samsung TVs do, and Padthru now passes it on to the virtual DualShock 4 on Windows: **gyro and accelerometer, touchpad (fingers and click), battery**, and a game's **light bar** color back to the controller. Measured on a Skyworth HY44G: a USB DualShock 4 at its full 250 updates a second (about 320 new states a second at the PC with motion), Bluetooth at about 44.
- **Background mode for the box app.** A helper with the rights of the box's debug connection reads controllers in the background and follows the TV's input over HDMI-CEC: while the TV shows another input (the PC), it grabs the controllers and sends them to the PC; when the TV shows the box, the controllers work on the box. The box keeps playing whatever it plays. The app starts the helper itself through the box's own debug connection (one-time approval), after reboots and updates too.
- `tools/build_android.sh` builds the APK with the Android SDK's own tools, no Gradle. Releases include `Padthru-android.apk`.

### Changed
- The PC app accepts the box app (`padthru-android`) next to the TV app, fills the virtual DualShock 4's extended report (motion, touchpad, battery) on Windows, and sends a game's light bar color back (`{"l": [...]}`). The Linux PC app takes buttons and sticks from the box app for now.

## [0.3.0] - 2026-11-07

### Added
- **PlayStation mode.** A PlayStation controller now shows up on the PC as a virtual **DualShock 4** (Windows: ViGEmBus DS4 target; Linux: a `uinput` device like `hid-playstation`'s), so games and Steam show PlayStation buttons. Other controllers stay Xbox 360 controllers. The tray menu (*PC sees the controller as*) or `--pad auto|xbox|playstation` changes it; the choice is saved. L2/R2 are analog plus digital, like on the real pad, and rumble works.
- The TV shows which controller the PC sees ("→ PC: PlayStation 4 controller").
- The TV app logs what the TV gives apps (controller buttons and axes, rumble, motion, touch, WebHID, WebUSB) to the PC log, and **Yellow** on the remote tests USB access, to help with other TV models.
- Tested: a DualShock 4 on the TV's **USB port** reaches the PC at about 190 updates a second, against about 42 over the TV's Bluetooth.

### Changed
- The DualShock touchpad click (when the TV reports it) is now the touchpad click in PlayStation mode, and still Back on an Xbox controller.
- The Linux tests check both controller kinds.

## [0.2.1] - 2026-11-06

### Fixed
- **Linux installer:** the download check failed, because the release's `SHA256SUMS.txt` was written with Windows line endings. The release build now writes Unix line endings, and the installer accepts both.

## [0.2.0] - 2026-11-06

### Added
- **Linux PC app.** It creates a virtual Xbox 360 controller through the kernel's `uinput`, in pure Python with no dependencies, shipped as a single `padthru-linux.pyz` that needs Python 3.8 or newer. Steam, Proton/Wine and SDL games see it as a wired Xbox 360 controller. Rumble from games is forwarded to the TV.
- **Linux installer** (`install-linux.sh`). It checks the download against the release checksums, sets up a systemd user service, adds Steam's udev rule for `/dev/uinput` only when needed, and opens the port in `ufw` or `firewalld` if one is active. `--uninstall` removes all of it.
- **`tools/fake_tv.py`** acts like the TV app, so the PC side can be tested without a Samsung TV.
- `--version` option.

### Changed
- The PC app is now one shared program with a virtual-controller backend per operating system (`vpad_windows.py`, `vpad_linux.py`). The Windows app behaves as before.

## [0.1.0] - 2026-11-06

First public release.

### Added
- **TV app.** It shows an HDMI input full screen inside the app, keeping Game Mode, 4K, HDR and high refresh rates.
- **Controller forwarding.** It forwards up to four controllers paired to the TV to the PC as Xbox 360 controllers.
- **Automatic PC discovery** on the TV's subnet, plus manual address entry under **Green → Settings**.
- **Remote shortcuts:** **1–4** picks the HDMI input, **Red** shows or hides the info panel.
- **PC tray app** with "Start with Windows", a log file, and clear messages when ViGEmBus is missing or the port is in use.
- **Share + Options as Guide.** Together they act as the Xbox Guide button, because the TV keeps the PS button for itself.
- **Rumble forwarding** from games to the TV (experimental).

[0.5.0]: https://github.com/labanmne/padthru/releases/tag/v0.5.0
[0.4.1]: https://github.com/labanmne/padthru/releases/tag/v0.4.1
[0.4.0]: https://github.com/labanmne/padthru/releases/tag/v0.4.0
[0.3.0]: https://github.com/labanmne/padthru/releases/tag/v0.3.0
[0.2.1]: https://github.com/labanmne/padthru/releases/tag/v0.2.1
[0.2.0]: https://github.com/labanmne/padthru/releases/tag/v0.2.0
[0.1.0]: https://github.com/labanmne/padthru/releases/tag/v0.1.0

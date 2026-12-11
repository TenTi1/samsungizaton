# Troubleshooting

Start with the info panel on the TV: press **Red** to show it. It tells you what Padthru sees: the PC connection, the HDMI input and its signal, and the controller.

On the PC, **Open log** in the tray menu shows what happened; the file is `%LOCALAPPDATA%\Padthru\padthru.log`. For more detail, quit Padthru and run `Padthru.exe --debug`, which also logs every button press.

This page covers Windows. On Linux, see the [Linux troubleshooting table](linux.md#troubleshooting); the TV-side sections below apply there too.

## The TV can't find the PC

- **Is Padthru running?** Look for its icon next to the clock (it may be under the **^** arrow).
- **Firewall.** The first time Padthru runs, Windows asks whether to allow it. If that was dismissed or declined, open *Windows Security → Firewall & network protection → Allow an app through firewall*, find **Padthru** and tick **Private**. If there's an old entry with a red "blocked" icon, remove it.
- **Network profile.** Your home network should be set to **Private** in Windows (*Settings → Network & internet → your connection → Network profile type*).
- **Different subnets.** Automatic search only covers the TV's own `x.x.x.1–254` range. If the PC is on another subnet (for example a separate mesh or guest network), press **Green** on the TV and type the last part of the PC's address. The full address is in the Padthru tray menu.
- **VPNs.** A VPN on the PC can hide it from the local network. Allow local network access in the VPN app.

## Black screen or the wrong picture

- Press **1–4** on the remote to choose the HDMI input your PC is connected to. Padthru remembers it.
- The info panel shows the incoming signal, for example `HDMI 4 · 3840×2160 @ 60 Hz`. If it shows nothing, the TV isn't receiving a signal on that input.

## No 4K, no HDR, or only 30 Hz

- Turn on **Input Signal Plus** for that HDMI port: *Settings → General → External Device Manager → Input Signal Plus*.
- Use a cable or extender rated for **18 Gbps / 4K60 HDR**.
- In Windows, set the TV display's resolution and refresh rate under *Settings → System → Display*, and turn on **Use HDR** if you want HDR.

## Input lag feels high

- Turn on **Game Mode** for the PC's HDMI port: *Settings → General → External Device Manager → Game Mode Settings*. It stays active inside Padthru.
- Turn off motion smoothing (*Picture Clarity*) if Game Mode is unavailable on your model.

## The controller works on the TV but not in games

- The info panel should show your controller's name and **Connected to <your PC>**.
- Some games only look for controllers when they start. Connect first, then launch the game.
- Steam: Padthru appears as a regular DualShock 4 or Xbox 360 controller. If a game shows the wrong button prompts or doesn't react, try the other kind: right-click the tray icon → *PC sees the controller as*.

## "ViGEmBus driver is not installed"

Izaton keeps running without it (keyboard, mouse and microphone work), but it can't create controllers. Click **Get ViGEmBus** in the control panel (or install it from <https://github.com/nefarius/ViGEmBus/releases/latest>) and restart Windows if the installer asks; Izaton notices the driver by itself within a few seconds. If it's installed but still not found, check that **Nefarius Virtual Gamepad Emulation Bus** appears under *System devices* in Device Manager.

## Installing or updating the TV app fails

- **Developer Mode** must be on, with **Host PC IP** set to the PC you install from. Restart the TV after changing it.
- **"Author certificate not match"** when updating means the installed copy was signed with a different certificate. Uninstall Padthru from the TV first, then install again.
- Keep installing from the same PC and tool, so the same certificate is reused.

## After updating, the old version of Izaton.exe opens again

Izaton updates the exact Izaton.exe file it runs from. When it starts it logs `Izaton build N started from <path>` in `%LOCALAPPDATA%\Izaton\padthru.log`, and it warns in three cases:

- **"This is an old copy"**: you opened another Izaton.exe (for example a second download in *Downloads*) than the one you updated. Click **Yes** to open the updated one, and delete the old copy. The *Start with Windows* shortcut is moved to the updated copy by itself.
- **"Running from a temporary folder"**: Izaton.exe was opened straight from inside the ZIP. Windows deletes that copy, so the update is lost. Extract Izaton.exe to a normal folder first.
- **"This file is build N again"**: the file was updated, then something put the old one back, usually antivirus (Kaspersky's rollback). Add the whole folder to its exclusions (see [antivirus.md](antivirus.md)) and update again.

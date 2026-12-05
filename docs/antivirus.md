# Antivirus software and Izaton.exe

Izaton.exe is not signed and does things that malware also does: it types and moves the
mouse (`SendInput`), creates a virtual controller (ViGEmBus), listens on the network
(port 47811), replaces itself when it updates, and can start with Windows. Heuristic
scanners, Kaspersky in particular, may therefore delete it (a *false positive*).

## What the build does to look less suspicious

- **Start with Windows** uses a shortcut in the Startup folder
  (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Izaton.lnk`), written with the
  Windows Shell's own ShellLink object. Older builds wrote to the `Run` registry key, and
  Kaspersky deleted the exe the moment they did. A new build moves an old `Run` entry to a
  shortcut by itself.
- **Own PyInstaller bootloader.** The stock bootloader is shared by countless programs,
  malware included; the release build compiles it from source, so the stub is Izaton's own.
- **Unpacks next to its data.** A one-file exe unpacks its Python DLLs before it starts. By
  default that goes to a random `%TEMP%\_MEIxxxx` folder, where droppers unpack too, and
  Kaspersky rolled those files back. Izaton unpacks to `%LOCALAPPDATA%\Izaton\runtime`.
- **Version information** in the exe (Properties → Details: product, company, version,
  description), no UPX packing.

## If Kaspersky deleted it anyway

1. Kaspersky → **Quarantine** (or *Notifications → Detected objects*) → select Izaton.exe →
   **Restore**.
2. Keep Izaton.exe in one place, e.g. `%LOCALAPPDATA%\Izaton` (paste that into Explorer's
   address bar), not on the Desktop or in Downloads.
3. **Settings → Threats and Exclusions → Manage exclusions → Add**: that folder (it also
   covers the updated exe after an update and the `runtime` folder Izaton unpacks to). Under
   *Specify trusted applications*, add Izaton.exe and tick *Do not monitor application
   activity*, so the behaviour checks leave it alone too.

## Reporting a false positive to Kaspersky

Every report makes later builds less likely to be flagged, for everyone.

1. Open <https://opentip.kaspersky.com/>, upload Izaton.exe (or paste its SHA-256 from
   `SHA256SUMS.txt`) and note the verdict name (e.g. `HEUR:Trojan.Win32.Generic`,
   `PDM:Trojan.Win32.Generic`).
2. Send the false positive report: on the OpenTIP result page, **Report false positive**
   (or <https://support.kaspersky.com/virlab/helpdesk>, *Request type: False positive*,
   attach the exe zipped with the password `infected`).
3. Text you can paste:

   > Izaton.exe is a tray application that forwards game controller, keyboard and mouse
   > input from a Samsung TV app to this PC (virtual Xbox/DualShock controller through
   > ViGEmBus, keyboard and mouse through SendInput). It is built with PyInstaller from
   > open source (MIT, based on github.com/labanmne/padthru) by GitHub Actions. It listens
   > on TCP 47811 on the local network for the TV app, updates itself from its GitHub
   > releases after checking SHA-256 sums, and can add a Startup folder shortcut when the
   > user turns on "Start with Windows". The detection appeared when the user enabled
   > "Start with Windows". Verdict: <verdict name>. SHA-256: <hash>. Please review and
   > whitelist this file.

Kaspersky usually answers within a few days; after that, the same file is no longer flagged.

## Code signing

A signature is the real fix: scanners trust signed exes far more, and SmartScreen stops
warning once the certificate has reputation. Options (Dec 2026):

- **SignPath Foundation**: free code signing for open source projects. Needs a public
  repository with an OSI license (Izaton is MIT) and builds from GitHub Actions; signing
  then happens in the release workflow. Worth applying for when the repository goes public.
- **Azure Trusted Signing** (Microsoft): about USD 10 a month, certificate managed by
  Microsoft, works from GitHub Actions. Individuals need identity validation in a country
  Microsoft supports.
- **Certum Open Source Code Signing**: inexpensive certificate for an individual open source
  developer, on a smart card or in Certum's cloud (SimplySign).
- Classic OV/EV certificates from commercial CAs cost a few hundred dollars a year; not worth
  it at this stage.

A self-signed certificate does not help: scanners and SmartScreen ignore it.

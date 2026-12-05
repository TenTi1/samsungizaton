# Microphone from the TV

Plug your headset into the TV (a USB or USB-C headset works best) and use its microphone on
the PC: in Discord, in games, anywhere you can pick a microphone.

## How it works

1. The TV app opens the headset microphone (`getUserMedia`, the USB headset rather than the
   TV's own built-in microphone) with echo cancelling, noise removal and auto volume **off**,
   so Discord and games get the raw sound and do that themselves.
2. Every 10 ms it sends one small frame of 16-bit PCM, 48 kHz mono (about 96 KB/s) over the
   same connection as the controller. When the TV is paired, the frames are encrypted too.
3. Izaton on the PC plays the sound into **VB-CABLE**, a free virtual audio cable. Whatever
   plays into *CABLE Input* comes out of the microphone *CABLE Output*.
4. In Discord or a game you pick **CABLE Output (VB-Audio Virtual Cable)** as the microphone.

Delay: about 10 ms on the TV, 30 ms of jitter buffer on the PC plus Windows' own audio
buffers, so roughly 50–70 ms on a good network. That's fine for voice chat.

Windows has no way for a normal program to add a microphone without a driver, which is why
Izaton needs VB-CABLE. Izaton itself installs no driver.

## Setup (once)

1. Download VB-CABLE from <https://vb-audio.com/Cable/> (*VBCABLE_Driver_Pack*, free).
2. Unzip it, right-click **VBCABLE_Setup_x64.exe** → *Run as administrator* → *Install Driver*.
3. Restart the PC.
4. Windows may make *CABLE Output* the default microphone or *CABLE Input* the default
   speaker. Check *Settings → System → Sound*: your speakers/headphones should stay the
   **output**. (If you choose *CABLE Input* as output, you will hear nothing.)

Already using Voicemeeter? Izaton also plays into a Voicemeeter input when it finds no VB-CABLE.
Another device: set `"mic_device": "part of its name"` in `settings.json` (next to the log).

## Use

- PC: Izaton control panel → **Microphone → Microphone from the TV** (also in the right-click
  menu). The line under it says what is happening:
  - *Live: pick "CABLE Output" as your mic*: working.
  - *Install VB-CABLE…*: do the setup above (the **Get VB-CABLE** link opens the page).
  - *TV: …*: the TV couldn't open the microphone (for example the headset isn't plugged in).
- TV: the **Mic** tile switches it too. While it's on, a small *Mic on* badge with a level bar
  sits in the top right corner. Speak: the bar should move.
- Discord: *User Settings → Voice & Video → Input Device → CABLE Output (VB-Audio Virtual
  Cable)*. Use *Let's Check* to hear yourself. Leave Discord's noise suppression and echo
  cancellation on.

The setting is remembered (`"mic"` in `settings.json`). When the Izaton app on the TV goes
to the background, the TV takes the microphone back; it starts again when you return.

## Troubleshooting

- **The level bar on the TV moves but Discord hears nothing**: Discord's input must be *CABLE
  Output*, not *CABLE Input*. Look in the Izaton log for `microphone: playing into "CABLE Input…"`.
- **Nothing on the TV**: the log has a `tv: mic: …` line saying which microphone the TV tried
  and why it failed.
- **Choppy sound**: Wi-Fi. A cable on the PC (or the TV) helps most. The log counts
  `underruns` and `gaps` every 5 minutes while the microphone runs.
- **Too quiet / too loud**: Windows *Sound → CABLE Output → Properties → Levels*, or Discord's
  input volume.

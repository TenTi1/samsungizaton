# TV capability test

Before Padthru can forward a keyboard, a mouse or a headset microphone from the TV to the PC, we need to know what a given TV actually hands to apps. The capability test finds out and writes everything to a file on the PC.

## Running it

1. Start Izaton (`Izaton.exe`) on the PC as usual and open Izaton on the TV. Wait until the TV shows *Connected to …* (results are kept on the TV until it is).
2. Plug the keyboard, mouse and headset (USB-C or USB) into the TV.
3. Press **Blue** on the remote, or, on remotes without color keys, press **OK** to show the info panel, pick **Yetenek testi** with the arrows and press **OK** again. A panel opens at the bottom of the screen and the mouse pointer appears. Every action below is also an on-screen button: pick it with the arrows and press **OK**, or click it with the mouse.
4. Then, in any order:
   - **Type on the keyboard.** Try letters, numbers, arrows, Esc, Tab, Enter, F1–F12, Ctrl/Alt/Shift and the Windows key.
   - **Move the mouse, click (left, right, middle) and scroll.** The first left click asks the TV for **Pointer Lock**: if it works, the pointer disappears and movement keeps counting at the screen edges.
   - **Red:** list the audio devices the TV shows the app.
   - **Green:** microphone test. Speak for 5 seconds; a level bar moves if the TV hears you.
   - **Yellow:** a 1-second test tone, plus a look at Samsung's own microphone API. Note whether you hear the tone in the headset or on the TV speakers.
5. **Blue** or **Back** closes the test.

## Results

Every result is one JSON line in `probe.log`, next to the PC log:

- Windows: tray menu → **Open TV test results** (`%LOCALAPPDATA%\Izaton\probe.log`)
- Linux: `~/.local/state/izaton/probe.log`

The most interesting lines are `features` (what the browser offers, the TV model and Tizen version), `keydown`/`keyup`, `mousemove` (with `sumMovementX/Y` and `locked`), `pointerlockchange`/`pointerlockerror`, `devices`, `mic open` and `mic level`.

## What it changes in the TV app

- `pointing-device-support="enable"`: the TV gives the app mouse events (off by default on 2021 and later TVs). The pointer is hidden outside the test.
- `floating.navigation` metadata set to `false`: a right click reaches the app instead of opening the TV's floating menu (2024 and later TVs).
- Privileges `http://tizen.org/privilege/mediacapture` (getUserMedia) and `http://developer.samsung.com/privilege/microphone` (Samsung's microphone API). If the TV refuses to install the app because of either, remove that line from `tv/config.xml` and report it.

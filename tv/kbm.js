/*
 * Izaton keyboard and mouse mode: a keyboard and mouse plugged into the TV go to the PC.
 *
 * Always on while the app is in front (main.js keeps it running; test screens and pairing
 * pause it). Only the remote drives the panel: its Back opens it. While it is on:
 *   keys       every key down / up goes to the PC by its physical key (KeyboardEvent.code)
 *   mouse      a click locks the pointer (Pointer Lock), then movement goes to the PC as
 *              relative motion, summed every 4 ms; buttons and the wheel go too
 *   F1-F12     the TV keeps them; hold Caps Lock and press the number row (1 ... 0 * -)
 *   panel      Back on the TV remote (or Ctrl + Alt + Backspace) opens Izaton's panel.
 *   Esc        the TV reports Esc as its Back key (keyCode 10009, code "Escape") and a held
 *              Esc as Exit, which would close the app. Exit is registered (main.js), so the
 *              TV leaves it to the app; every Esc press goes to the PC as one tap.
 *   shortcuts  the TV turns some keyboard keys into remote keys (F6 Source, F7 Channel List,
 *              F8-F10 volume, F11/F12 channel, Win Menu). While the mode is on those remote
 *              keys are registered, so the TV doesn't act on them; a key from the keyboard
 *              (a real KeyboardEvent.code) goes to the PC, the remote's volume keys still
 *              change the TV's volume.
 *
 * Messages (see Bridge.keyboard_mouse in pc/padthru.py):
 *   {"kb": [code, 1|0]}  {"mm": [dx, dy]}  {"mb": [button, 1|0]}  {"mw": [dy, dx]}  {"kr": 1}
 *
 * Plain ES5, like main.js.
 */
(function () {
  'use strict';

  var host = null;              // { send, log, onExit } from main.js
  var on = false;
  var dx = 0, dy = 0;           // movement not sent yet
  var held = {};                // codes held down, so leaving releases them
  var barTimer = null;
  var seen = {}, seenCount = 0; // unusual keys already written to the PC log

  // Remote keys the TV makes out of keyboard keys. Registered only while the mode (or the
  // test screen) is on, so outside it the remote works as usual.
  var SHORTCUT_KEYS = ['Source', 'ChannelList', 'VolumeMute', 'VolumeDown', 'VolumeUp',
                       'ChannelDown', 'ChannelUp', 'Menu', 'Info', 'Tools', 'Guide', 'Search'];
  var grabbed = {};             // keyCode -> name, for the keys registered now

  // The TV keeps F1-F12 for itself: they never reach the app. Hold Caps Lock and press
  // 1 2 3 ... 0 * - (the number row) to send F1 ... F12. Caps Lock alone still toggles.
  var FN_KEY = 'CapsLock';
  var FN_MAP = { Digit1: 'F1', Digit2: 'F2', Digit3: 'F3', Digit4: 'F4', Digit5: 'F5', Digit6: 'F6',
                 Digit7: 'F7', Digit8: 'F8', Digit9: 'F9', Digit0: 'F10', Minus: 'F11', Equal: 'F12' };
  var fnDown = false, fnUsed = false, remap = {};

  function $(id) { return document.getElementById(id); }
  // keyCode of the Exit key (a held Back / Esc); main.js registers it and finds its code
  function EXIT_CODE() { return window.IzatonExitCode || 10182; }
  // per session, for the PC log: what the TV saw and what it could send
  var stats = null;
  function keyLag(e) {
    if (!stats) return;
    var t = window.performance && performance.now ? performance.now() : Date.now(), lag = Math.round(t - (e.timeStamp || t));
    if (lag < 0 || lag > 10000) return;
    stats.lagSum += lag; stats.lagN++; if (lag > stats.lagMax) stats.lagMax = lag;
  }
  function newStats() { return { lagSum: 0, lagN: 0, lagMax: 0, keys: 0, downs: 0, moves: 0, wheel: 0, sent: 0, unsent: 0, locked: 0, lockErr: 0 }; }
  function send(msg) {
    var ok = host ? host.send(msg) : false;
    if (stats) { if (ok) stats.sent++; else stats.unsent++; }
    return ok;
  }
  function locked() { return document.pointerLockElement || document.webkitPointerLockElement || null; }

  function showBar(ms) {
    var bar = $('kbm-bar');
    if (!bar) return;
    bar.className = 'kbm-bar';
    clearTimeout(barTimer);
    if (ms) barTimer = setTimeout(function () { bar.className = 'kbm-bar hidden'; }, ms);
  }

  function lock() {
    if (locked()) return;
    var el = document.body, req = el.requestPointerLock || el.webkitRequestPointerLock;
    if (!req) return;
    try {
      var r = req.call(el);
      if (r && typeof r.then === 'function') r.then(null, function () {});
    } catch (e) {}
  }

  function unlock() {
    if (!locked()) return;
    try { (document.exitPointerLock || document.webkitExitPointerLock).call(document); } catch (e) {}
  }

  // Keyboard Lock API: asks the browser to give the app keys it would keep for itself.
  // On the TV this may or may not free F1-F12; the result goes to the PC log.
  function keyboardLock(want, logTo) {
    var kb = navigator.keyboard;
    if (!kb || !kb.lock) { if (want && logTo) logTo('keyboard.lock: not available'); return; }
    try {
      if (!want) { kb.unlock(); return; }
      var r = kb.lock();
      if (r && r.then) r.then(function () { if (logTo) logTo('keyboard.lock: ok'); },
                              function (e) { if (logTo) logTo('keyboard.lock: ' + e.name + ': ' + e.message); });
    } catch (e) { if (logTo) logTo('keyboard.lock threw ' + e.name + ': ' + e.message); }
  }

  // Registers (or lets go of) the remote keys that keyboard shortcuts turn into.
  function grabShortcuts(want, logTo) {
    var tid = window.tizen && window.tizen.tvinputdevice;
    if (!tid) return;
    if (!want) {
      for (var c in grabbed) { try { tid.unregisterKey(grabbed[c]); } catch (e) {} }
      grabbed = {};
      return;
    }
    var codes = {}, ok = [], bad = [];
    try { tid.getSupportedKeys().forEach(function (k) { codes[k.name] = k.code; }); } catch (e) {}
    // Without the tv.audio privilege (an Izaton.wgt older than izaton.15) the app can't change
    // the volume itself, so the remote's volume keys are left to the TV.
    var volume = false;
    try { window.tizen.tvaudiocontrol.getVolume(); volume = true; } catch (e) {}
    SHORTCUT_KEYS.forEach(function (n) {
      if (!(n in codes)) { bad.push(n + '(not offered)'); return; }
      if (!volume && n.indexOf('Volume') === 0) { bad.push(n + '(no tv.audio)'); return; }
      try { tid.registerKey(n); grabbed[codes[n]] = n; ok.push(n); } catch (e) { bad.push(n + '(' + e.name + ')'); }
    });
    if (logTo) logTo('shortcut keys taken from the TV: ' + (ok.join(' ') || 'none') + (bad.length ? '; not: ' + bad.join(' ') : ''));
  }

  // The remote's own volume keys, while they are registered: do what the TV would have done.
  function remoteKey(name) {
    var a = window.tizen && window.tizen.tvaudiocontrol;
    if (!a) return;
    try {
      if (name === 'VolumeUp') a.setVolumeUp();
      else if (name === 'VolumeDown') a.setVolumeDown();
      else if (name === 'VolumeMute') a.setMute(!a.isMute());
    } catch (e) { if (host) host.log('tvaudiocontrol: ' + e.message); }
  }

  // Writes keys outside the normal typing keys to the PC log once, to see what the TV sends.
  function note(e) {
    var code = e.code || '', id = code + '/' + e.keyCode;
    if (seen[id] || seenCount >= 40) return;
    if (code && e.keyCode < 112 && code.indexOf('XF86') !== 0 && code.indexOf('Meta') !== 0) return;
    seen[id] = true; seenCount++;
    if (host) host.log('kbm key: code "' + code + '" key "' + e.key + '" keyCode ' + e.keyCode);
  }

  // Ctrl + Alt + Backspace leaves the mode (keyboard only; Esc belongs to the PC).
  function isLeaveCombo(e) { return e.code === 'Backspace' && e.ctrlKey && e.altKey; }

  /* ---------- keys (main.js passes every keydown here while on) ---------- */
  function onKey(e) {
    e.preventDefault();
    keyLag(e);
    var code = e.code || '';
    note(e);
    if (code === 'Escape') {
      // Back (10009) on a short press; a held Esc may come as Exit or repeats: one tap per press
      if (e.keyCode !== EXIT_CODE() && !e.repeat) { send({ kb: ['Escape', 1] }); send({ kb: ['Escape', 0] }); }
      return;
    }
    // Back / Exit on the remote, or Ctrl + Alt + Backspace: main.js opens the panel
    if (e.keyCode === 10009 || e.keyCode === EXIT_CODE() || isLeaveCombo(e)) { if (host && host.onBack) host.onBack(); return; }
    // a registered remote key from the remote itself (no keyboard code); keyboard keys that share
    // its keyCode (Alt = Menu = 18) keep their code and go on to the PC
    var remote = grabbed[e.keyCode];
    if (remote && (!code || code.indexOf('XF86') === 0)) { remoteKey(remote); return; }
    if (!code || code.indexOf('XF86') === 0) return;                    // other remote-only keys
    if (code === FN_KEY) { if (!fnDown) { fnDown = true; fnUsed = false; } return; }
    if (fnDown && FN_MAP[code]) {
      fnUsed = true;
      if (remap[code]) return;
      var f = remap[code] = FN_MAP[code];
      held[f] = true;
      send({ kb: [f, 1] });
      return;
    }
    if (held[code]) return;                                             // auto-repeat
    held[code] = true;
    stats.keys++;
    send({ kb: [code, 1] });
  }

  function onKeyUp(e) {
    if (!on) return;
    e.preventDefault();
    keyLag(e);
    var code = e.code || '';
    if (code === 'Escape') return;                                      // sent as a tap on the way down
    if (code === FN_KEY) {
      fnDown = false;
      if (!fnUsed) { send({ kb: [FN_KEY, 1] }); send({ kb: [FN_KEY, 0] }); }   // a plain Caps Lock press
      return;
    }
    if (remap[code]) { var f = remap[code]; delete remap[code]; delete held[f]; send({ kb: [f, 0] }); return; }
    if (!held[code]) return;
    delete held[code];
    send({ kb: [code, 0] });
  }

  /* ---------- mouse ---------- */
  function onMove(e) {
    if (!on) return;
    dx += e.movementX || 0;
    dy += e.movementY || 0;
    stats.moves++;
  }

  function onButton(e) {
    if (!on) return;
    e.preventDefault();
    if (e.type === 'mousedown') stats.downs++;
    if (e.type === 'mousedown' && !locked()) { lock(); return; }   // the first click only locks
    var key = 'mouse' + e.button, down = e.type === 'mousedown';
    if (down === !!held[key]) return;
    if (down) held[key] = true; else delete held[key];
    send({ mb: [e.button, down ? 1 : 0] });
  }

  function onWheel(e) {
    if (!on) return;
    e.preventDefault();
    var y = e.deltaY > 0 ? 1 : e.deltaY < 0 ? -1 : 0, x = e.deltaX > 0 ? 1 : e.deltaX < 0 ? -1 : 0;
    if (y || x) { stats.wheel++; send({ mw: [y, x] }); }
  }

  function onContextMenu(e) { if (on) e.preventDefault(); }

  function onLockError() {
    if (!on) return;
    stats.lockErr++;
    if (host && stats.lockErr === 1) host.log('keyboard/mouse: pointer lock refused');
  }

  function onLockChange() {
    if (!on) return;
    if (locked()) stats.locked++;
    if (locked()) showBar(3000);
    else showBar(0);   // lost the lock (TV menu, focus): say how to get it back
  }

  // Called every 4 ms by main.js: one message for all movement since the last call.
  function flush() {
    if (!on || (!dx && !dy)) return;
    var x = Math.round(dx), y = Math.round(dy);
    if (!x && !y) return;
    if (send({ mm: [x, y] })) { dx -= x; dy -= y; } else { dx = 0; dy = 0; }
  }

  /* ---------- on / off ---------- */
  var listeners = [
    ['keyup', onKeyUp], ['mousemove', onMove], ['mousedown', onButton], ['mouseup', onButton],
    ['wheel', onWheel], ['contextmenu', onContextMenu],
    ['pointerlockchange', onLockChange], ['webkitpointerlockchange', onLockChange],
    ['pointerlockerror', onLockError], ['webkitpointerlockerror', onLockError]
  ];

  function start() {
    if (on) return;
    on = true; held = {}; dx = 0; dy = 0; fnDown = false; remap = {}; stats = newStats();
    keyboardLock(true, host && host.log);
    grabShortcuts(true, host && host.log);
    if (!/(^| )kbm( |$)/.test(document.body.className)) document.body.className += ' kbm';
    listeners.forEach(function (l) { document.addEventListener(l[0], l[1], l[0] === 'wheel' ? { passive: false, capture: true } : true); });
    showBar(locked() ? 3000 : 8000);
    if (host) host.log('keyboard/mouse mode on');
  }

  // quiet: main.js stops it for a test screen or while the app is hidden, and starts it again
  function stop(quiet) {
    if (!on) return;
    on = false;
    for (var code in held) {
      if (code.indexOf('mouse') === 0) send({ mb: [+code.slice(5), 0] });
      else send({ kb: [code, 0] });
    }
    held = {};
    send({ kr: 1 });
    listeners.forEach(function (l) { document.removeEventListener(l[0], l[1], l[0] === 'wheel' ? { passive: false, capture: true } : true); });
    remap = {}; fnDown = false;
    keyboardLock(false);
    grabShortcuts(false);
    unlock();
    document.body.className = document.body.className.replace(/(^| )kbm( |$)/g, ' ').trim();
    showBar(1);
    var st = stats; stats = null;
    if (host) host.log('keyboard/mouse session on the TV: ' + st.keys + ' keys, ' + st.downs + ' clicks, ' + st.moves +
      ' mouse moves, ' + st.wheel + ' wheel, key delay avg ' + (st.lagN ? Math.round(st.lagSum / st.lagN) : 0) + ' ms max ' + st.lagMax +
      ' ms, pointer locked ' + st.locked + 'x, lock refused ' + st.lockErr + 'x, sent ' +
      st.sent + ' messages, ' + st.unsent + ' not sent (no PC)');
    if (host) { host.log('keyboard/mouse mode off'); if (host.onExit && !quiet) host.onExit(); }
  }

  window.IzatonKbm = {
    init: function (h) { host = h; },
    start: start,
    stop: stop,
    isOn: function () { return on; },
    onKey: onKey,
    flush: flush,
    FN_KEY: FN_KEY,
    FN_MAP: FN_MAP,
    keyboardLock: keyboardLock,
    grabShortcuts: grabShortcuts,
    isLeaveCombo: isLeaveCombo,
    lock: lock,
    // one press of a key, down and up (main.js: a short OK / Enter)
    tap: function (code) { if (on) { send({ kb: [code, 1] }); send({ kb: [code, 0] }); } }
  };
})();

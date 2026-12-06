/*
 * Izaton keyboard and mouse mode: a keyboard and mouse plugged into the TV go to the PC.
 *
 * Started from the on-screen "Klavye/Mouse" button. While it is on:
 *   keys       every key down / up goes to the PC by its physical key (KeyboardEvent.code)
 *   mouse      a click locks the pointer (Pointer Lock), then movement goes to the PC as
 *              relative motion, summed every 4 ms; buttons and the wheel go too
 *   F1-F12     the TV keeps them; hold Caps Lock and press the number row (1 ... 0 * -)
 *   leaving    hold Esc for 2 s, or press Back on the TV remote. The TV reports Esc as
 *              its Back key (keyCode 10009) but keeps code "Escape", so a short Esc still
 *              reaches the PC.
 *
 * Messages (see Bridge.keyboard_mouse in pc/padthru.py):
 *   {"kb": [code, 1|0]}  {"mm": [dx, dy]}  {"mb": [button, 1|0]}  {"mw": [dy, dx]}  {"kr": 1}
 *
 * Plain ES5, like main.js.
 */
(function () {
  'use strict';

  var EXIT_HOLD_MS = 2000;
  var host = null;              // { send, log, onExit } from main.js
  var on = false;
  var dx = 0, dy = 0;           // movement not sent yet
  var held = {};                // codes held down, so leaving releases them
  var exitTimer = null, barTimer = null;

  // The TV keeps F1-F12 for itself: they never reach the app. Hold Caps Lock and press
  // 1 2 3 ... 0 * - (the number row) to send F1 ... F12. Caps Lock alone still toggles.
  var FN_KEY = 'CapsLock';
  var FN_MAP = { Digit1: 'F1', Digit2: 'F2', Digit3: 'F3', Digit4: 'F4', Digit5: 'F5', Digit6: 'F6',
                 Digit7: 'F7', Digit8: 'F8', Digit9: 'F9', Digit0: 'F10', Minus: 'F11', Equal: 'F12' };
  var fnDown = false, fnUsed = false, remap = {};

  function $(id) { return document.getElementById(id); }
  // per session, for the PC log: what the TV saw and what it could send
  var stats = null;
  function newStats() { return { keys: 0, downs: 0, moves: 0, wheel: 0, sent: 0, unsent: 0, locked: 0, lockErr: 0 }; }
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

  /* ---------- keys (main.js passes every keydown here while on) ---------- */
  function onKey(e) {
    e.preventDefault();
    var code = e.code || '';
    if (e.keyCode === 10009 && code !== 'Escape') { stop(); return; }   // Back on the remote
    if (!code || code.indexOf('XF86') === 0) return;                    // other remote-only keys
    if (code === 'Escape' && !exitTimer) exitTimer = setTimeout(stop, EXIT_HOLD_MS);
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
    var code = e.code || '';
    if (code === 'Escape') { clearTimeout(exitTimer); exitTimer = null; }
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
    document.body.className = 'kbm';
    listeners.forEach(function (l) { document.addEventListener(l[0], l[1], l[0] === 'wheel' ? { passive: false, capture: true } : true); });
    showBar(0);
    if (host) host.log('keyboard/mouse mode on');
  }

  function stop() {
    if (!on) return;
    on = false;
    clearTimeout(exitTimer); exitTimer = null;
    for (var code in held) {
      if (code.indexOf('mouse') === 0) send({ mb: [+code.slice(5), 0] });
      else send({ kb: [code, 0] });
    }
    held = {};
    send({ kr: 1 });
    listeners.forEach(function (l) { document.removeEventListener(l[0], l[1], l[0] === 'wheel' ? { passive: false, capture: true } : true); });
    remap = {}; fnDown = false;
    keyboardLock(false);
    unlock();
    document.body.className = '';
    showBar(1);
    var st = stats; stats = null;
    if (host) host.log('keyboard/mouse session on the TV: ' + st.keys + ' keys, ' + st.downs + ' clicks, ' + st.moves +
      ' mouse moves, ' + st.wheel + ' wheel, pointer locked ' + st.locked + 'x, lock refused ' + st.lockErr + 'x, sent ' +
      st.sent + ' messages, ' + st.unsent + ' not sent (no PC)');
    if (host) { host.log('keyboard/mouse mode off'); if (host.onExit) host.onExit(); }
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
    keyboardLock: keyboardLock
  };
})();

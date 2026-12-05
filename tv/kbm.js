/*
 * Izaton keyboard and mouse mode: a keyboard and mouse plugged into the TV go to the PC.
 *
 * Started from the on-screen "Klavye/Mouse" button. While it is on:
 *   keys       every key down / up goes to the PC by its physical key (KeyboardEvent.code)
 *   mouse      a click locks the pointer (Pointer Lock), then movement goes to the PC as
 *              relative motion, summed every 4 ms; buttons and the wheel go too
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

  function $(id) { return document.getElementById(id); }
  function send(msg) { return host ? host.send(msg) : false; }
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

  /* ---------- keys (main.js passes every keydown here while on) ---------- */
  function onKey(e) {
    e.preventDefault();
    var code = e.code || '';
    if (e.keyCode === 10009 && code !== 'Escape') { stop(); return; }   // Back on the remote
    if (!code || code.indexOf('XF86') === 0) return;                    // other remote-only keys
    if (code === 'Escape' && !exitTimer) exitTimer = setTimeout(stop, EXIT_HOLD_MS);
    if (held[code]) return;                                             // auto-repeat
    held[code] = true;
    send({ kb: [code, 1] });
  }

  function onKeyUp(e) {
    if (!on) return;
    e.preventDefault();
    var code = e.code || '';
    if (code === 'Escape') { clearTimeout(exitTimer); exitTimer = null; }
    if (!held[code]) return;
    delete held[code];
    send({ kb: [code, 0] });
  }

  /* ---------- mouse ---------- */
  function onMove(e) {
    if (!on) return;
    dx += e.movementX || 0;
    dy += e.movementY || 0;
  }

  function onButton(e) {
    if (!on) return;
    e.preventDefault();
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
    if (y || x) send({ mw: [y, x] });
  }

  function onContextMenu(e) { if (on) e.preventDefault(); }

  function onLockChange() {
    if (!on) return;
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
    ['pointerlockchange', onLockChange], ['webkitpointerlockchange', onLockChange]
  ];

  function start() {
    if (on) return;
    on = true; held = {}; dx = 0; dy = 0;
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
    unlock();
    document.body.className = '';
    showBar(1);
    if (host) { host.log('keyboard/mouse mode off'); if (host.onExit) host.onExit(); }
  }

  window.IzatonKbm = {
    init: function (h) { host = h; },
    start: start,
    stop: stop,
    isOn: function () { return on; },
    onKey: onKey,
    flush: flush
  };
})();

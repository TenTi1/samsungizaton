/*
 * Izaton keyboard and mouse test screen (on-screen button "Klavye testi").
 *
 * Draws a keyboard (Turkish Q labels, keys found by their physical KeyboardEvent.code)
 * and a mouse. A key or button that was pressed once stays green; while it is held down
 * it lights up yellow. Keys that aren't on the drawing are listed by name, and the last
 * key shows its code, key and keyCode, so it's easy to see what the TV lets through.
 * Nothing goes to the PC as input; when the screen closes, the results go to probe.log.
 *
 * Leave with Back on the remote, or Ctrl + Alt + Backspace on the keyboard. Esc is just a key
 * here (the TV reports it with the Back keyCode 10009 but keeps code "Escape"; a held Esc comes
 * as the Exit key, which main.js registers so the TV doesn't close the app). While the screen is
 * open the remote keys the TV makes out of F6-F12 and Win are registered too (kbm.js), so the
 * test shows whether those keys can reach the app.
 *
 * Plain ES5, like main.js.
 */
(function () {
  'use strict';

  // [code, label, width in key units]; null = a gap of that width
  var MAIN = [
    [['Escape', 'Esc'], [null, 0.5], ['F1'], ['F2'], ['F3'], ['F4'], [null, 0.5], ['F5'], ['F6'], ['F7'], ['F8'], [null, 0.5], ['F9'], ['F10'], ['F11'], ['F12']],
    [['Backquote', '"'], ['Digit1', '1'], ['Digit2', '2'], ['Digit3', '3'], ['Digit4', '4'], ['Digit5', '5'], ['Digit6', '6'], ['Digit7', '7'], ['Digit8', '8'], ['Digit9', '9'], ['Digit0', '0'], ['Minus', '*'], ['Equal', '-'], ['Backspace', '⌫', 2]],
    [['Tab', 'Tab', 1.5], ['KeyQ', 'Q'], ['KeyW', 'W'], ['KeyE', 'E'], ['KeyR', 'R'], ['KeyT', 'T'], ['KeyY', 'Y'], ['KeyU', 'U'], ['KeyI', 'I'], ['KeyO', 'O'], ['KeyP', 'P'], ['BracketLeft', 'Ğ'], ['BracketRight', 'Ü'], ['Enter', 'Enter', 1.5]],
    [['CapsLock', 'Caps', 1.75], ['KeyA', 'A'], ['KeyS', 'S'], ['KeyD', 'D'], ['KeyF', 'F'], ['KeyG', 'G'], ['KeyH', 'H'], ['KeyJ', 'J'], ['KeyK', 'K'], ['KeyL', 'L'], ['Semicolon', 'Ş'], ['Quote', 'İ'], ['Backslash', ','], [null, 1.25]],
    [['ShiftLeft', 'Shift', 1.25], ['IntlBackslash', '<'], ['KeyZ', 'Z'], ['KeyX', 'X'], ['KeyC', 'C'], ['KeyV', 'V'], ['KeyB', 'B'], ['KeyN', 'N'], ['KeyM', 'M'], ['Comma', 'Ö'], ['Period', 'Ç'], ['Slash', '.'], ['ShiftRight', 'Shift', 2.75]],
    [['ControlLeft', 'Ctrl', 1.5], ['MetaLeft', 'Win', 1.25], ['AltLeft', 'Alt', 1.25], ['Space', '', 6], ['AltRight', 'AltGr', 1.25], ['MetaRight', 'Win', 1.25], ['ContextMenu', 'Menu', 1.25], ['ControlRight', 'Ctrl', 1.5]]
  ];
  var NAV = [
    [['PrintScreen', 'PrtSc'], ['ScrollLock', 'ScrLk'], ['Pause', 'Pause']],
    [['Insert', 'Ins'], ['Home', 'Home'], ['PageUp', 'PgUp']],
    [['Delete', 'Del'], ['End', 'End'], ['PageDown', 'PgDn']],
    [[null, 3]],
    [[null, 1], ['ArrowUp', '▲'], [null, 1]],
    [['ArrowLeft', '◀'], ['ArrowDown', '▼'], ['ArrowRight', '▶']]
  ];
  var PAD = [
    [[null, 4]],
    [['NumLock', 'Num'], ['NumpadDivide', '/'], ['NumpadMultiply', '*'], ['NumpadSubtract', '-']],
    [['Numpad7', '7'], ['Numpad8', '8'], ['Numpad9', '9'], ['NumpadAdd', '+']],
    [['Numpad4', '4'], ['Numpad5', '5'], ['Numpad6', '6'], ['NumpadDecimal', ',']],
    [['Numpad1', '1'], ['Numpad2', '2'], ['Numpad3', '3'], ['NumpadEnter', 'Ent']],
    [['Numpad0', '0', 2], [null, 2]]
  ];
  var MOUSE = [[0, 'Left'], [1, 'Middle'], [2, 'Right'], [3, 'Back'], [4, 'Forward']];

  var host = null;               // { send(probeMsg), log } from main.js
  var open = false, built = false;
  var els = {};                  // code → element
  var hits = {};                 // code → number of presses
  var extra = {};                // codes that aren't on the drawing
  var mouseHits = {}, wheel = { up: 0, down: 0, left: 0, right: 0 };
  var moved = 0, lockedMoves = 0, keyLog = [];
  var startedAt = 0;
  var fnDown = false, remap = {}, fnHits = 0;   // Caps Lock + number row = F1-F12 (see kbm.js)
  function fnMap() { return (window.IzatonKbm && window.IzatonKbm.FN_MAP) || {}; }

  function $(id) { return document.getElementById(id); }
  function locked() { return document.pointerLockElement || document.webkitPointerLockElement || null; }

  function keyEl(code, label, w) {
    var d = document.createElement('div');
    d.style.width = (w || 1) * 62 - 6 + 'px';
    if (!code) { d.className = 'kt-gap'; return d; }
    d.className = 'kt-key';
    d.textContent = label === undefined ? code : label;
    els[code] = d;
    return d;
  }

  function block(rows, cls) {
    var b = document.createElement('div');
    b.className = 'kt-block ' + (cls || '');
    rows.forEach(function (row) {
      var r = document.createElement('div');
      r.className = 'kt-row';
      row.forEach(function (k) { r.appendChild(keyEl(k[0], k[1], k[2] || (k[0] ? 1 : k[1]))); });
      b.appendChild(r);
    });
    return b;
  }

  function build() {
    if (built) return;
    var kb = $('kt-keys'), ms = $('kt-mouse');
    if (!kb || !ms) return;
    kb.appendChild(block(MAIN));
    kb.appendChild(block(NAV));
    kb.appendChild(block(PAD));
    MOUSE.forEach(function (m) {
      var d = document.createElement('div');
      d.className = 'kt-key kt-mb';
      d.textContent = m[1];
      els['mouse' + m[0]] = d;
      ms.appendChild(d);
    });
    ['up', 'down', 'left', 'right'].forEach(function (w) {
      var d = document.createElement('div');
      d.className = 'kt-key kt-mb';
      d.textContent = { up: 'Teker ▲', down: 'Teker ▼', left: 'Teker ◀', right: 'Teker ▶' }[w];
      els['wheel-' + w] = d;
      ms.appendChild(d);
    });
    built = true;
  }

  function paint(code) {
    var d = els[code];
    if (!d) return;
    var cls = d.className.replace(/ ?kt-(hit|down)/g, '');
    if (hits[code]) cls += ' kt-hit';
    d.className = cls;
  }
  function setDown(code, on) {
    var d = els[code];
    if (!d) return;
    d.className = d.className.replace(/ ?kt-down/g, '') + (on ? ' kt-down' : '');
  }
  function flash(code) {
    setDown(code, true);
    setTimeout(function () { setDown(code, false); }, 180);
  }

  // Raw key timing, to see whether the TV delays or drops keys: every keydown/keyup with how long
  // it waited before the app got it (lag), a down for a key already down (a lost keyup, or
  // repeats sent as new presses) and an up for a key that wasn't down.
  var raw = [], rawDown = {}, lagSum = 0, lagN = 0, lagMax = 0, downDown = 0, upNoDown = 0, t0 = 0;
  function now() { return window.performance && performance.now ? performance.now() : Date.now(); }
  function record(e) {
    if (!open) return;
    var t = now(), lag = Math.round(t - (e.timeStamp || t));
    if (lag < 0 || lag > 10000) lag = -1;   // a timeStamp on another clock
    var code = e.code || ('keyCode' + e.keyCode), down = e.type === 'keydown';
    if (lag >= 0) { lagSum += lag; lagN++; if (lag > lagMax) lagMax = lag; }
    if (down) { if (rawDown[code] && !e.repeat) downDown++; rawDown[code] = 1; }
    else { if (!rawDown[code]) upNoDown++; delete rawDown[code]; }
    if (down) typeKey(e);
    if (raw.length < 1500) raw.push([Math.round(t - t0), down ? 'd' : 'u', code, e.repeat ? 1 : 0, lag]);
  }
  // A line to type into: every keydown as the TV gives it (repeats included), so typing can be
  // checked by eye. Backspace deletes; the last 70 characters show.
  var typed = '';
  function typeKey(e) {
    var k = e.key || '';
    if (k === 'Backspace') typed = typed.slice(0, -1);
    else if (k === 'Enter') typed += ' ⏎ ';
    else if (k === 'Tab') typed += '⇥';
    else if (k.length === 1) typed += k;
    else return;
    if (typed.length > 400) typed = typed.slice(-200);
    var el = $('kt-type');
    if (el) el.textContent = typed.slice(-70);
  }
  function timing() {
    return 'Key delay: avg ' + (lagN ? Math.round(lagSum / lagN) : 0) + ' ms, max ' + lagMax + ' ms · second press without release: ' +
      downDown + ' · release without press: ' + upNoDown;
  }

  function status() {
    var drawn = 0, got = 0;
    for (var c in els) if (c.indexOf('mouse') !== 0 && c.indexOf('wheel') !== 0) { drawn++; if (hits[c]) got++; }
    var other = Object.keys(extra);
    $('kt-count').textContent = got + ' / ' + drawn + ' keys';
    $('kt-extra').textContent = other.length ? 'Not on the drawing: ' + other.join('  ') : '';
    $('kt-move').textContent = 'Movement: ' + moved + (lockedMoves ? ' (locked: ' + lockedMoves + ')' : '') + (locked() ? ' · mouse locked' : '') + ' · ' + timing();
  }

  function onKey(e) {
    e.preventDefault();
    var code = e.code || '';
    $('kt-last').textContent = 'Last key: code "' + code + '" · key "' + e.key + '" · keyCode ' + e.keyCode + (e.repeat ? ' (repeat)' : '');
    if (code !== 'Escape' && (e.keyCode === 10009 || e.keyCode === (window.IzatonExitCode || 10182))) { close(); return; }   // Back / Exit on the remote
    if (window.IzatonKbm && window.IzatonKbm.isLeaveCombo(e)) { close(); return; }
    if (!code) code = 'keyCode' + e.keyCode;
    if (code === 'CapsLock') fnDown = true;
    else if (fnDown && fnMap()[code]) { remap[code] = fnMap()[code]; code = remap[code]; fnHits++; }
    if (e.repeat || (els[code] && els[code].className.indexOf('kt-down') >= 0)) return;
    hits[code] = (hits[code] || 0) + 1;
    if (!els[code]) extra[code] = 1;
    if (keyLog.length < 400) keyLog.push([code, e.key, e.keyCode]);
    paint(code); setDown(code, true); status();
  }
  document.addEventListener('keydown', record, true);
  document.addEventListener('keyup', record, true);

  function onKeyUp(e) {
    if (!open) return;
    e.preventDefault();
    var code = e.code || ('keyCode' + e.keyCode);
    if (code === 'CapsLock') fnDown = false;
    if (remap[code]) { var f = remap[code]; delete remap[code]; code = f; }
    setDown(code, false);
  }

  function onDown(e) {
    if (!open) return;
    e.preventDefault();
    var c = 'mouse' + e.button;
    mouseHits[e.button] = (mouseHits[e.button] || 0) + 1;
    hits[c] = 1; paint(c); setDown(c, true);
  }
  function onUp(e) {
    if (!open) return;
    e.preventDefault();
    setDown('mouse' + e.button, false);
  }
  function onWheel(e) {
    if (!open) return;
    e.preventDefault();
    var ws = [];
    if (e.deltaY < 0) ws.push('up'); else if (e.deltaY > 0) ws.push('down');
    if (e.deltaX < 0) ws.push('left'); else if (e.deltaX > 0) ws.push('right');
    ws.forEach(function (w) { wheel[w]++; hits['wheel-' + w] = 1; paint('wheel-' + w); flash('wheel-' + w); });
  }
  function onMove(e) {
    if (!open) return;
    moved++;
    if (locked()) lockedMoves++;
    var dot = $('kt-dot'), pad = $('kt-pad');
    if (dot && pad) {
      var x, y;
      if (locked()) {
        x = (parseFloat(dot.style.left) || 150) + (e.movementX || 0);
        y = (parseFloat(dot.style.top) || 90) + (e.movementY || 0);
      } else {
        var r = pad.getBoundingClientRect();
        x = e.clientX - r.left; y = e.clientY - r.top;
      }
      dot.style.left = Math.max(0, Math.min(300, x)) + 'px';
      dot.style.top = Math.max(0, Math.min(180, y)) + 'px';
    }
    if (moved % 10 === 1) status();
  }
  function noMenu(e) { if (open) e.preventDefault(); }

  function lock() {
    var el = document.body, req = el.requestPointerLock || el.webkitRequestPointerLock;
    if (!req || locked()) return;
    try { var r = req.call(el); if (r && r.then) r.then(null, function () {}); } catch (e) {}
  }
  function unlock() {
    if (!locked()) return;
    try { (document.exitPointerLock || document.webkitExitPointerLock).call(document); } catch (e) {}
  }

  function start() {
    build();
    open = true; startedAt = Date.now();
    hits = {}; extra = {}; mouseHits = {}; wheel = { up: 0, down: 0, left: 0, right: 0 };
    moved = 0; lockedMoves = 0; keyLog = []; fnDown = false; remap = {}; fnHits = 0;
    typed = ''; if ($('kt-type')) $('kt-type').textContent = '';
    raw = []; rawDown = {}; lagSum = 0; lagN = 0; lagMax = 0; downDown = 0; upNoDown = 0; t0 = now();
    if (window.IzatonKbm && window.IzatonKbm.keyboardLock) window.IzatonKbm.keyboardLock(true, host && host.log);
    if (window.IzatonKbm && window.IzatonKbm.grabShortcuts) window.IzatonKbm.grabShortcuts(true, host && host.log);
    for (var c in els) paint(c);
    $('kt-last').textContent = 'Press a key…';
    $('kbtest').className = 'card';
    document.body.className += ' probing';
    status();
    if (host) host.log('kbtest: opened');
  }

  function close() {
    if (!open) return;
    open = false;
    if (window.IzatonKbm && window.IzatonKbm.keyboardLock) window.IzatonKbm.keyboardLock(false);
    if (window.IzatonKbm && window.IzatonKbm.grabShortcuts) window.IzatonKbm.grabShortcuts(false);
    unlock();
    $('kbtest').className = 'card hidden';
    document.body.className = document.body.className.replace(/ ?probing/g, '');
    var keys = Object.keys(hits).filter(function (c) { return c.indexOf('mouse') !== 0 && c.indexOf('wheel') !== 0; });
    var missing = [];
    for (var c in els) if (c.indexOf('mouse') !== 0 && c.indexOf('wheel') !== 0 && !hits[c]) missing.push(c);
    var data = { seconds: Math.round((Date.now() - startedAt) / 1000), keys: keys, notOnDrawing: Object.keys(extra),
                 notPressed: missing, fnCombos: fnHits,
                 typed: typed.slice(-200), keyLagAvg: lagN ? Math.round(lagSum / lagN) : 0, keyLagMax: lagMax, downWithoutUp: downDown, upWithoutDown: upNoDown, raw: raw, mouse: mouseHits, wheel: wheel, moves: moved, lockedMoves: lockedMoves, log: keyLog };
    if (host) {
      host.send({ probe: { test: 'kbtest', t: Date.now(), data: data } },
        'kbtest: ' + timing() + '; ' + keys.length + ' keys, mouse ' + JSON.stringify(mouseHits) + ', wheel ' + JSON.stringify(wheel) +
        ', moves ' + moved + ', off-drawing ' + Object.keys(extra).join(' '));
      if (host.onExit) host.onExit();
    }
  }

  function onPadClick(e) {
    if (!open) return;
    if (e.target && (e.target.id === 'kt-pad' || e.target.id === 'kt-dot')) lock();
  }

  document.addEventListener('keyup', onKeyUp, true);
  document.addEventListener('mousedown', onDown, true);
  document.addEventListener('mouseup', onUp, true);
  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('wheel', onWheel, { capture: true, passive: false });
  document.addEventListener('contextmenu', noMenu, true);
  document.addEventListener('click', onPadClick, true);

  window.IzatonKbTest = {
    init: function (h) { host = h; },
    start: start,
    stop: close,
    isOpen: function () { return open; },
    onKey: onKey
  };
})();

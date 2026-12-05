/*
 * Padthru TV capability test (Blue button)
 *
 * Finds out what this TV gives apps for the planned keyboard, mouse, headset and
 * microphone support, and sends every result to the PC, which writes it to
 * probe.log next to padthru.log:
 *
 *   on opening  feature list: Pointer Lock, getUserMedia, enumerateDevices, Web Audio,
 *               webapis.microphone, Tizen version
 *   any key     every keydown / keyup from a keyboard or the remote (key, code, keyCode)
 *   mouse       buttons, wheel, movement (summed every 500 ms), Pointer Lock state;
 *               click anywhere to ask for Pointer Lock
 *   Red         list audio devices (enumerateDevices)
 *   Green       microphone test: getUserMedia, 5 s level meter
 *   Yellow      test tone (1 s, 440 Hz) + Samsung webapis.microphone
 *   Blue/Back   close
 *
 * The same actions are on-screen buttons (arrows + OK, or a mouse click), for
 * remotes without color keys.
 *
 * Plain ES5, like main.js, so it also runs on older TVs.
 */
(function () {
  'use strict';

  var host = null;            // { send, log } from main.js
  var open = false;
  var mouse = null, mouseTimer = null;
  var lines = [];
  var ui = window.PadthruButtons || null;

  function $(id) { return document.getElementById(id); }
  function has(obj, name) { try { return !!obj && typeof obj[name] !== 'undefined'; } catch (e) { return false; } }

  function show(line) {
    lines.push(line);
    if (lines.length > 9) lines.shift();
    var el = $('probe-out');
    if (el) el.textContent = lines.join('\n');
  }

  // One result: shown on the TV and sent to the PC's probe.log.
  function report(test, data) {
    var summary = test + ': ' + (typeof data === 'string' ? data : JSON.stringify(data));
    show(summary.slice(0, 160));
    if (host) host.send({ probe: { test: test, t: Date.now(), data: data } }, summary);
  }

  function errText(e) { return e ? (e.name || 'Error') + ': ' + (e.message || e) : 'unknown error'; }

  /* ---------- features ---------- */
  function features() {
    var d = document.documentElement;
    var md = navigator.mediaDevices;
    var f = {
      ua: navigator.userAgent,
      pointerLock: has(d, 'requestPointerLock') || has(d, 'webkitRequestPointerLock'),
      pointerLockElement: 'pointerLockElement' in document,
      movementX: typeof MouseEvent !== 'undefined' && 'movementX' in MouseEvent.prototype,
      mediaDevices: !!md,
      getUserMedia: !!(md && md.getUserMedia),
      legacyGetUserMedia: !!(navigator.getUserMedia || navigator.webkitGetUserMedia),
      enumerateDevices: !!(md && md.enumerateDevices),
      setSinkId: typeof HTMLMediaElement !== 'undefined' && 'setSinkId' in HTMLMediaElement.prototype,
      audioContext: typeof (window.AudioContext || window.webkitAudioContext) !== 'undefined',
      audioWorklet: typeof AudioWorkletNode !== 'undefined',
      mediaRecorder: typeof MediaRecorder !== 'undefined',
      webapisMicrophone: !!(window.webapis && webapis.microphone),
      keyboardLock: !!(navigator.keyboard && navigator.keyboard.lock),
      gamepads: !!navigator.getGamepads
    };
    try { f.tizenVersion = tizen.systeminfo.getCapability('http://tizen.org/feature/platform.version'); } catch (e) { f.tizenVersion = 'unknown'; }
    try { f.model = webapis.productinfo.getRealModel(); } catch (e) {}
    try { f.firmware = webapis.productinfo.getFirmware(); } catch (e) {}
    report('features', f);
  }

  /* ---------- keyboard ---------- */
  function keyEvent(e) {
    report(e.type, {
      key: e.key, code: e.code, keyCode: e.keyCode, which: e.which, location: e.location,
      repeat: !!e.repeat, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey, meta: e.metaKey
    });
  }

  /* ---------- mouse ---------- */
  function resetMouse() { mouse = { moves: 0, dx: 0, dy: 0, x: -1, y: -1, noMovement: 0 }; }

  function onMouseMove(e) {
    mouse.moves++;
    if (typeof e.movementX === 'number') { mouse.dx += e.movementX; mouse.dy += e.movementY; } else mouse.noMovement++;
    mouse.x = e.clientX; mouse.y = e.clientY;
  }

  function flushMouse() {
    if (!mouse || !mouse.moves) return;
    report('mousemove', {
      events: mouse.moves, sumMovementX: mouse.dx, sumMovementY: mouse.dy, lastX: mouse.x, lastY: mouse.y,
      withoutMovement: mouse.noMovement, locked: lockedElement() !== null
    });
    resetMouse();
  }

  function lockedElement() { return document.pointerLockElement || document.webkitPointerLockElement || null; }

  function onMouseButton(e) {
    report(e.type, { button: e.button, buttons: e.buttons, x: e.clientX, y: e.clientY });
    var onButton = e.target && e.target.tagName === 'BUTTON';
    if (e.type === 'mousedown' && e.button === 0 && !onButton && !lockedElement()) requestLock();
  }

  function onWheel(e) { report('wheel', { dx: e.deltaX, dy: e.deltaY, dz: e.deltaZ, mode: e.deltaMode }); }

  function onContextMenu(e) { report('contextmenu', 'right click reached the app'); e.preventDefault(); }

  function requestLock() {
    var el = document.body;
    var req = el.requestPointerLock || el.webkitRequestPointerLock;
    if (!req) { report('pointerlock', 'requestPointerLock is missing'); return; }
    try {
      var r = req.call(el);
      if (r && typeof r.then === 'function') r.then(null, function (e) { report('pointerlock', 'promise rejected ' + errText(e)); });
    } catch (e) { report('pointerlock', 'threw ' + errText(e)); }
  }

  function onLockChange() { report('pointerlockchange', lockedElement() ? 'locked' : 'unlocked'); }
  function onLockError() { report('pointerlockerror', 'the TV refused Pointer Lock'); }

  /* ---------- audio devices ---------- */
  function listDevices(label) {
    var md = navigator.mediaDevices;
    if (!md || !md.enumerateDevices) { report('devices', 'enumerateDevices is missing'); return; }
    md.enumerateDevices().then(function (list) {
      report('devices' + (label ? ' ' + label : ''), list.map(function (d) {
        return { kind: d.kind, label: d.label, id: (d.deviceId || '').slice(0, 12), group: (d.groupId || '').slice(0, 12) };
      }));
    }, function (e) { report('devices', errText(e)); });
  }

  /* ---------- microphone (getUserMedia) ---------- */
  var micBusy = false;
  function micTest() {
    if (micBusy) return;
    var md = navigator.mediaDevices;
    if (!md || !md.getUserMedia) { report('mic', 'getUserMedia is missing'); return; }
    micBusy = true;
    show('Microphone: speak now (5 s)…');
    var started = Date.now();
    md.getUserMedia({ audio: true, video: false }).then(function (stream) {
      var track = stream.getAudioTracks()[0];
      var info = { openedAfterMs: Date.now() - started, label: track && track.label };
      try { info.settings = track.getSettings(); } catch (e) {}
      report('mic open', info);
      listDevices('after mic permission');
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) { report('mic', 'no Web Audio to measure the level'); stop(); return; }
      var ctx = new Ctx(), src = ctx.createMediaStreamSource(stream), an = ctx.createAnalyser();
      an.fftSize = 2048; src.connect(an);
      var buf = new Float32Array(an.fftSize), peak = 0, sum = 0, n = 0;
      var timer = setInterval(function () {
        an.getFloatTimeDomainData(buf);
        var s = 0;
        for (var i = 0; i < buf.length; i++) s += buf[i] * buf[i];
        var rms = Math.sqrt(s / buf.length);
        peak = Math.max(peak, rms); sum += rms; n++;
        show('Microphone level ' + new Array(Math.min(40, Math.round(rms * 200)) + 1).join('|'));
      }, 100);
      setTimeout(function () {
        clearInterval(timer);
        report('mic level', { sampleRate: ctx.sampleRate, peakRms: Math.round(peak * 1000) / 1000,
          avgRms: n ? Math.round(sum / n * 1000) / 1000 : 0, heardSomething: peak > 0.02 });
        try { ctx.close(); } catch (e) {}
        stop();
      }, 5000);
      function stop() { stream.getTracks().forEach(function (t) { t.stop(); }); micBusy = false; }
    }, function (e) { micBusy = false; report('mic', 'getUserMedia failed ' + errText(e)); });
  }

  /* ---------- headset output + Samsung microphone API ---------- */
  function toneTest() {
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) { report('tone', 'no Web Audio'); }
    else {
      try {
        var ctx = new Ctx(), osc = ctx.createOscillator(), g = ctx.createGain();
        osc.frequency.value = 440; g.gain.value = 0.2;
        osc.connect(g); g.connect(ctx.destination); osc.start();
        setTimeout(function () { try { osc.stop(); ctx.close(); } catch (e) {} }, 1000);
        report('tone', 'playing 440 Hz for 1 s: did you hear it, and where (TV speakers or headset)?');
      } catch (e) { report('tone', errText(e)); }
    }
    samsungMic();
  }

  function samsungMic() {
    var m = window.webapis && webapis.microphone;
    if (!m) { report('webapis.microphone', 'missing'); return; }
    var names = [];
    for (var k in m) names.push(k + ':' + typeof m[k]);
    report('webapis.microphone members', names);
    // The documented calls vary by year; try the read-only ones that exist.
    ['getVersion', 'getConnectedDeviceList', 'getDeviceList', 'getDefaultDevice', 'isConnected'].forEach(function (fn) {
      if (typeof m[fn] !== 'function') return;
      try {
        var r = m[fn]();
        report('webapis.microphone.' + fn, simplify(r));
      } catch (e) { report('webapis.microphone.' + fn, 'threw ' + errText(e)); }
    });
  }

  function simplify(v) {
    try { return JSON.parse(JSON.stringify(v)); } catch (e) { return String(v); }
  }

  /* ---------- open / close ---------- */
  var handlers = [
    ['keyup', keyEvent], ['mousemove', onMouseMove], ['mousedown', onMouseButton], ['mouseup', onMouseButton],
    ['wheel', onWheel], ['contextmenu', onContextMenu],
    ['pointerlockchange', onLockChange], ['webkitpointerlockchange', onLockChange],
    ['pointerlockerror', onLockError], ['webkitpointerlockerror', onLockError]
  ];

  function start() {
    open = true; lines = []; resetMouse();
    $('probe').className = 'card';
    document.body.className = 'probing';
    show('Klavyede tuşlara bas, mouse\'u gezdir, tıkla, tekerleği çevir.');
    show('Butonları ◀ ▶ ve OK ile seç (ya da mouse ile tıkla). Back: kapat.');
    if (ui) ui.reset('probe-buttons');
    handlers.forEach(function (h) { document.addEventListener(h[0], h[1], true); });
    mouseTimer = setInterval(flushMouse, 500);
    features();
    listDevices();
  }

  function stop() {
    flushMouse();
    open = false;
    handlers.forEach(function (h) { document.removeEventListener(h[0], h[1], true); });
    clearInterval(mouseTimer);
    if (lockedElement()) { try { (document.exitPointerLock || document.webkitExitPointerLock).call(document); } catch (e) {} }
    $('probe').className = 'card hidden';
    document.body.className = '';
    report('closed', 'test closed');
  }

  function action(act) {
    if (act === 'close') stop();
    else if (act === 'devices') listDevices();
    else if (act === 'mic') micTest();
    else if (act === 'tone') toneTest();
    else if (act === 'lock') requestLock();
  }

  // main.js passes every keydown here while the test is open. Returns true when handled.
  function onKey(e) {
    keyEvent(e);
    var c = e.keyCode;
    if (c === 406 || c === 10009) stop();
    else if (c === 403) listDevices();
    else if (c === 404) micTest();
    else if (c === 405) toneTest();
    else if (ui && c === 13) action(ui.current('probe-buttons'));
    else if (ui && c >= 37 && c <= 40) ui.move('probe-buttons', c === 37 || c === 38 ? -1 : 1);
    e.preventDefault();
    return true;
  }

  if (ui) ui.onClick('probe-buttons', action);

  window.PadthruProbe = {
    init: function (h) { host = h; },
    toggle: function () { if (open) stop(); else start(); },
    isOpen: function () { return open; },
    onKey: onKey
  };
})();

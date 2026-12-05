/*
 * Runs the real TV app (tv/securelink.js + tv/main.js) in Node.js with a fake TV around it:
 * a fake page, storage, one controller, and Node's own WebSocket. Used by tests/securelink.py.
 *
 *   node tests/tv_app_harness.js <tv folder> <PC address> <port> <storage file>
 *
 * stdin lines: "key <keyCode>" presses a remote key, "press" holds button A, "release" lets go,
 * "status" prints the PC line. stdout: one JSON object per line ({"pc": ...}, {"pair": ...}).
 *
 * "mictoggle" presses the Mic tile; {"micText": ...} shows the microphone badge. The microphone is
 * a fake one (a 440 Hz tone) behind fake getUserMedia / AudioContext / ScriptProcessor.
 *
 * IZATON_BOOT (optional) plays tv/boot.js: "embedded" (the package's files, read back through a
 * fake XMLHttpRequest) or "pc:<hash>" (a copy from the PC with that fingerprint). Then
 * {"installed": version} / {"reload": 1} / {"note": text} show what the update code did.
 */
var fs = require('fs'), vm = require('vm'), path = require('path');
var dir = process.argv[2], pcAddr = process.argv[3], port = process.argv[4], storeFile = process.argv[5];
var els = {}, listeners = {}, storage = { 'padthru.host': pcAddr };
try { storage = JSON.parse(fs.readFileSync(storeFile, 'utf8')); } catch (e) {}
function el(id) {
  if (!els[id]) {
    els[id] = { id: id, _t: '', className: '', innerHTML: '', style: {} };
    Object.defineProperty(els[id], 'textContent', {
      get: function () { return this._t; },
      set: function (v) {
        this._t = v;
        if (id === 'pc') out({ pc: v });
        if (id === 'pair-msg') out({ pairMsg: v });
        if (id === 'note') out({ note: v });
        if (id === 'mic-text') out({ micText: v });
      }
    });
  }
  return els[id];
}
function out(o) { process.stdout.write(JSON.stringify(o) + '\n'); }
var pressed = 0;
var pad = { index: 0, id: 'Harness pad (STANDARD GAMEPAD Vendor: 0079 Product: 18d4)', mapping: 'standard', connected: true,
  axes: [0, 0, 0, 0], get buttons() { var b = []; for (var i = 0; i < 17; i++) b.push({ value: i === 0 ? pressed : 0, pressed: i === 0 && !!pressed }); return b; } };
// A fake microphone: a USB headset that plays a 440 Hz tone at half volume.
function fakeMediaDevices() {
  return {
    enumerateDevices: function () {
      return Promise.resolve([
        { kind: 'audioinput', label: 'builtin-mic (builtin mic)', deviceId: 'builtin' },
        { kind: 'audioinput', label: 'usb-Harness_Headset_0123456789ABCDEF-00 (usb audio)', deviceId: 'usb1' }]);
    },
    getUserMedia: function (c) {
      out({ getUserMedia: c.audio.deviceId ? c.audio.deviceId.exact : 'default' });
      var track = { label: 'usb-Harness_Headset_0123456789ABCDEF-00 (usb audio)', stop: function () { out({ micTrackStopped: 1 }); },
        getSettings: function () { return { sampleRate: 48000, echoCancellation: false, noiseSuppression: false, autoGainControl: false }; } };
      return Promise.resolve({ getAudioTracks: function () { return [track]; }, getTracks: function () { return [track]; } });
    }
  };
}
function FakeAudioContext() { this.sampleRate = 48000; this.destination = {}; this.phase = 0; this.timers = []; }
FakeAudioContext.prototype.createMediaStreamSource = function () { return { connect: function () {}, disconnect: function () {} }; };
FakeAudioContext.prototype.createGain = function () { return { gain: { value: 1 }, connect: function () {}, disconnect: function () {} }; };
FakeAudioContext.prototype.createScriptProcessor = function (size) {
  var ctx = this, sp = { onaudioprocess: null, disconnect: function () {} };
  sp.connect = function () {
    ctx.timers.push(setInterval(function () {
      var d = new Float32Array(size);
      for (var i = 0; i < size; i++) d[i] = 0.5 * Math.sin(2 * Math.PI * 440 * (ctx.phase++) / 48000);
      if (sp.onaudioprocess) sp.onaudioprocess({ inputBuffer: { getChannelData: function () { return d; } } });
    }, size / 48));
  };
  return sp;
};
FakeAudioContext.prototype.resume = function () {};
FakeAudioContext.prototype.close = function () { this.timers.forEach(clearInterval); };
var sandbox = {
  console: console, setTimeout: setTimeout, clearTimeout: clearTimeout, setInterval: setInterval,
  Uint8Array: Uint8Array, Int32Array: Int32Array, Float64Array: Float64Array, Math: Math, Date: Date, JSON: JSON,
  unescape: unescape, escape: escape, encodeURIComponent: encodeURIComponent, decodeURIComponent: decodeURIComponent,
  crypto: globalThis.crypto, WebSocket: WebSocket,
  localStorage: { getItem: function (k) { return k in storage ? storage[k] : null; }, setItem: function (k, v) { storage[k] = String(v); fs.writeFileSync(storeFile, JSON.stringify(storage)); } },
  Int16Array: Int16Array, Float32Array: Float32Array,
  navigator: { userAgent: 'harness', getGamepads: function () { return [pad]; }, mediaDevices: fakeMediaDevices() },
  AudioContext: FakeAudioContext,
  document: {
    getElementById: el, hidden: false,
    addEventListener: function (t, f) { (listeners[t] = listeners[t] || []).push(f); }
  }
};
function FakeXhr() {}
FakeXhr.prototype.open = function (m, url) { this.url = url; };
FakeXhr.prototype.send = function () {
  var x = this;
  setTimeout(function () {
    try { x.responseText = fs.readFileSync(path.join(dir, x.url), 'utf8'); x.status = 0; } catch (e) { x.status = 404; x.responseText = ''; }
    x.onload();
  }, 1);
};
sandbox.XMLHttpRequest = FakeXhr;
var bootMode = process.env.IZATON_BOOT;
if (bootMode) {
  sandbox.IzatonBoot = {
    mode: bootMode === 'embedded' ? 'embedded' : 'pc', version: bootMode === 'embedded' ? '' : 'old',
    hash: bootMode === 'embedded' ? '' : bootMode.slice(3), note: '',
    embeddedScripts: ['errlog.js', 'securelink.js', 'ui.js', 'probe.js', 'kbm.js', 'kbtest.js', 'mic.js', 'main.js'],
    ok: function () { out({ bootOk: 1 }); },
    install: function (b) { out({ installed: b.v, hash: b.h }); return true; },
    reload: function () { out({ reload: 1 }); }
  };
}
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(dir, 'securelink.js'), 'utf8'), sandbox, { filename: 'securelink.js' });
if (fs.existsSync(path.join(dir, 'mic.js'))) vm.runInContext(fs.readFileSync(path.join(dir, 'mic.js'), 'utf8'), sandbox, { filename: 'mic.js' });
vm.runInContext(fs.readFileSync(path.join(dir, 'main.js'), 'utf8').replace('var PORT = 47811;', 'var PORT = ' + (+port) + ';'),
  sandbox, { filename: 'main.js' });
var buf = '';
process.stdin.on('data', function (d) {
  buf += d;
  var lines = buf.split('\n'); buf = lines.pop();
  lines.forEach(function (line) {
    var p = line.trim().split(' ');
    if (p[0] === 'key') (listeners.keydown || []).forEach(function (f) { f({ keyCode: +p[1], preventDefault: function () {} }); });
    else if (p[0] === 'press') pressed = 1;
    else if (p[0] === 'release') pressed = 0;
    else if (p[0] === 'pairOpen') out({ pairOpen: el('pair').className.indexOf('hidden') < 0 });
    else if (p[0] === 'mictoggle') sandbox.IzatonMic.toggle();
    else if (p[0] === 'quit') process.exit(0);
  });
});

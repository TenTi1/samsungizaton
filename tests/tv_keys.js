/*
 * Esc and keyboard shortcuts in tv/kbm.js and tv/main.js, with a fake TV around them.
 *
 *   node tests/tv_keys.js
 *
 * Checks: Esc goes to the PC as one tap and never ends keyboard/mouse mode; a held Esc (Exit)
 * neither closes the app nor sends more; Ctrl+Alt+Backspace and remote Back open the panel
 * and keep the mode on; the shortcut keys are registered only while the mode is on; a
 * keyboard F key that comes in as a registered remote key goes to the PC by its code; the
 * remote's volume keys change the TV's volume. main.js: keyboard and mouse are always on;
 * with the panel hidden every keyboard key (arrows and Enter too) goes to the PC and remote
 * Back opens the panel; with the panel up the arrows move in it and Back hides it; only
 * Exit (a held Back) closes the app, a keyboard Esc never does.
 */
var fs = require('fs'), vm = require('vm'), path = require('path');
var tv = path.join(__dirname, '..', 'tv');
var failed = 0;
function check(name, ok, got) {
  console.log((ok ? 'ok   ' : 'FAIL ') + name + (ok ? '' : '  got ' + JSON.stringify(got)));
  if (!ok) failed++;
}

var KEYS = { Exit: 10182, Source: 10072, ChannelList: 10073, VolumeMute: 449, VolumeDown: 448, VolumeUp: 447,
             ChannelDown: 428, ChannelUp: 427, Menu: 18, Info: 457, Tools: 10135, Guide: 458, Search: 10225,
             ColorF0Red: 403, ColorF1Green: 404, ColorF2Yellow: 405, ColorF3Blue: 406 };
var registered = {}, audio = [], exits = 0, sent = [], logs = [], listeners = {};
var tizen = {
  tvinputdevice: {
    getSupportedKeys: function () { return Object.keys(KEYS).map(function (n) { return { name: n, code: KEYS[n] }; }); },
    getKey: function (n) { return { name: n, code: KEYS[n] }; },
    registerKey: function (n) { if (!(n in KEYS) && !/^\d$/.test(n)) throw new Error('no ' + n); registered[n] = 1; },
    unregisterKey: function (n) { delete registered[n]; }
  },
  tvaudiocontrol: {
    getVolume: function () { return 10; }, isMute: function () { return false; },
    setVolumeUp: function () { audio.push('up'); }, setVolumeDown: function () { audio.push('down'); },
    setMute: function (m) { audio.push('mute ' + m); }
  },
  application: { getCurrentApplication: function () { return { exit: function () { exits++; } }; } }
};
var els = {};
function el(id) { return els[id] || (els[id] = { id: id, className: '', style: {}, textContent: '', innerHTML: '' }); }
var body = { className: '' };
var sandbox = {
  console: console, setTimeout: setTimeout, clearTimeout: clearTimeout, setInterval: function () {}, Date: Date,
  Math: Math, JSON: JSON, tizen: tizen,
  navigator: { userAgent: 'test', getGamepads: function () { return []; } },
  localStorage: { getItem: function () { return null; }, setItem: function () {}, removeItem: function () {} },
  document: { body: body, getElementById: el, hidden: false,
              addEventListener: function (t, f) { (listeners[t] = listeners[t] || []).push(f); },
              removeEventListener: function (t, f) { listeners[t] = (listeners[t] || []).filter(function (g) { return g !== f; }); } }
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(tv, 'kbm.js'), 'utf8'), sandbox, { filename: 'kbm.js' });
var kbm = sandbox.IzatonKbm;
var backs = 0;
kbm.init({ send: function (m) { sent.push(JSON.stringify(m)); return true; }, log: function (m) { logs.push(m); },
           onBack: function () { backs++; } });
sandbox.IzatonExitCode = KEYS.Exit;

function key(type, o) {
  var e = { type: type, code: o.code || '', key: o.key || '', keyCode: o.keyCode || 0, repeat: !!o.repeat,
            ctrlKey: !!o.ctrl, altKey: !!o.alt, preventDefault: function () {} };
  if (type === 'keydown') kbm.onKey(e);
  else (listeners.keyup || []).forEach(function (f) { f(e); });
}
var ESC = { code: 'Escape', key: 'XF86Back', keyCode: 10009 };

kbm.start();
check('shortcut keys registered while the mode is on', registered.ChannelList && registered.VolumeUp && registered.Menu, registered);
sent = [];
key('keydown', ESC); key('keyup', ESC);
check('Esc goes to the PC as one tap', sent.join() === '{"kb":["Escape",1]},{"kb":["Escape",0]}', sent);
check('Esc keeps the mode on', kbm.isOn(), kbm.isOn());
sent = [];
key('keydown', ESC);
key('keydown', { code: 'Escape', key: 'XF86Back', keyCode: 10009, repeat: true });
key('keydown', { code: 'Escape', key: 'XF86Exit', keyCode: KEYS.Exit });
check('a held Esc sends one tap and keeps the mode on', sent.length === 2 && kbm.isOn(), sent);
sent = [];
key('keydown', { code: 'F7', key: 'XF86ChannelList', keyCode: KEYS.ChannelList });
key('keyup', { code: 'F7', key: 'XF86ChannelList', keyCode: KEYS.ChannelList });
check('keyboard F7 (Channel List to the TV) goes to the PC', sent.join() === '{"kb":["F7",1]},{"kb":["F7",0]}', sent);
sent = [];
key('keydown', { code: '', key: 'XF86AudioRaiseVolume', keyCode: KEYS.VolumeUp });
check('remote Volume Up changes the TV volume, nothing to the PC', audio.join() === 'up' && sent.length === 0, [audio, sent]);
check('unusual keys are written to the PC log', logs.some(function (l) { return l.indexOf('kbm key: code "F7"') === 0; }), logs);
sent = [];
key('keydown', { code: 'ControlLeft', keyCode: 17, ctrl: true });
key('keydown', { code: 'AltLeft', keyCode: 18, ctrl: true, alt: true });
key('keydown', { code: 'Backspace', keyCode: 8, ctrl: true, alt: true });
check('Ctrl+Alt+Backspace opens the panel, keeps the mode on, Backspace not sent', backs === 1 && kbm.isOn() &&
      sent.indexOf('{"kb":["Backspace",1]}') < 0, [backs, sent]);
key('keydown', { code: '', key: 'XF86Back', keyCode: 10009 });
check('remote Back opens the panel and keeps the mode on', backs === 2 && kbm.isOn(), [backs, kbm.isOn()]);
sent = [];
kbm.stop(true);
check('stopping lets held keys go', sent.indexOf('{"kb":["ControlLeft",0]}') >= 0 && sent.indexOf('{"kb":["AltLeft",0]}') >= 0, sent);
check('shortcut keys handed back to the TV after the mode', !registered.ChannelList && !registered.VolumeUp, registered);

// main.js: the main panel
var m = { els: {}, listeners: {}, ticks: [] };
function mel(id) { return m.els[id] || (m.els[id] = { id: id, className: 'hidden', style: {}, textContent: '', innerHTML: '', getAttribute: function () { return null; } }); }
var sb2 = {
  console: console, setTimeout: setTimeout, clearTimeout: clearTimeout, Date: Date, Math: Math, JSON: JSON,
  setInterval: function (f) { m.ticks.push(f); }, tizen: tizen, WebSocket: function () { this.close = function () {}; },
  XMLHttpRequest: function () { this.open = this.send = this.abort = function () {}; },
  Uint8Array: Uint8Array, crypto: globalThis.crypto,
  navigator: { userAgent: 'test', getGamepads: function () { return []; } },
  localStorage: { getItem: function () { return null; }, setItem: function () {}, removeItem: function () {} },
  document: { body: { className: '' }, getElementById: mel, hidden: false,
              addEventListener: function (t, f) { (m.listeners[t] = m.listeners[t] || []).push(f); },
              removeEventListener: function (t, f) { m.listeners[t] = (m.listeners[t] || []).filter(function (g) { return g !== f; }); } }
};
sb2.window = sb2;
vm.createContext(sb2);
registered = {}; exits = 0;
['securelink.js', 'kbm.js'].forEach(function (f) {
  vm.runInContext(fs.readFileSync(path.join(tv, f), 'utf8'), sb2, { filename: f });
});
var toPc = [];
var realOnKey = sb2.IzatonKbm.onKey;
sb2.IzatonKbm.onKey = function (e) { toPc.push(e.code); return realOnKey(e); };
vm.runInContext(fs.readFileSync(path.join(tv, 'main.js'), 'utf8'), sb2, { filename: 'main.js' });
function tick() { m.ticks.forEach(function (f) { f(); }); }
function panelUp() { return mel('hud').className.indexOf('hidden') < 0; }
function mainKey(o) {
  var e = { code: o.code || '', key: o.key || '', keyCode: o.keyCode, repeat: false, preventDefault: function () {} };
  (m.listeners.keydown || []).forEach(function (f) { f(e); });
  (m.listeners.keyup || []).forEach(function (f) { f(e); });
}
check('main.js registers Exit', registered.Exit === 1, registered);
tick();
check('keyboard and mouse are on from the start', sb2.IzatonKbm.isOn(), sb2.IzatonKbm.isOn());
check('the panel is up at start', panelUp(), mel('hud').className);
toPc = [];
mainKey({ code: 'ArrowLeft', key: 'ArrowLeft', keyCode: 37 });
check('with the panel up, arrows move in it (not to the PC)', toPc.length === 0 && panelUp(), toPc);
mainKey({ code: 'KeyA', key: 'a', keyCode: 65 });
check('with the panel up, other keyboard keys go to the PC and hide the panel', toPc.join() === 'KeyA' && !panelUp(), [toPc, mel('hud').className]);
toPc = [];
mainKey({ code: 'ArrowLeft', key: 'ArrowLeft', keyCode: 37 });
check('with the panel hidden, arrows go to the PC and do not open the panel', toPc.join() === 'ArrowLeft' && !panelUp(), toPc);
var taps = [];
var realTap = sb2.IzatonKbm.tap;
sb2.IzatonKbm.tap = function (c) { taps.push(c); };
mainKey({ code: 'Enter', key: 'Enter', keyCode: 13 });
check('a short OK / Enter goes to the PC as Enter, the panel stays hidden', taps.join() === 'Enter' && !panelUp(), [taps, mel('hud').className]);
toPc = [];
mainKey(ESC);
check('Esc goes to the PC and does not close the app', toPc.join() === 'Escape' && exits === 0, [toPc, exits]);
mainKey({ code: 'Escape', key: 'XF86Exit', keyCode: KEYS.Exit });
check('a held Esc (Exit) does not close the app', exits === 0, exits);
mainKey({ code: '', key: 'XF86Back', keyCode: 10009 });
check('remote Back opens the panel', panelUp() && exits === 0, [mel('hud').className, exits]);
mainKey({ code: '', key: 'XF86Back', keyCode: 10009 });
check('remote Back again hides it, the app stays', !panelUp() && exits === 0, [mel('hud').className, exits]);
mainKey({ code: '', key: 'XF86Exit', keyCode: KEYS.Exit });
check('remote Exit (a held Back) closes the app', exits === 1, exits);
var pictures = [];
tizen.tvwindow = { show: function () { pictures.push('show'); }, hide: function () {}, setSource: function (s) { pictures.push('source'); },
                   getSource: function () { return null; } };
tizen.systeminfo = { getPropertyValue: function (n, ok) { pictures.push(n); } };
pictures = [];
toPc = [];
mainKey({ code: 'Digit2', key: '2', keyCode: 50 });
mainKey({ code: 'Numpad3', key: '3', keyCode: 51 });
check('keyboard 1-4 go to the PC, not to the HDMI input', pictures.length === 0 && toPc.join() === 'Digit2,Numpad3', [pictures, toPc]);
mainKey({ code: '', key: '2', keyCode: 50 });
check('remote 2 still switches the HDMI input', pictures.length === 1, pictures);

// a held OK opens the panel (needs the 700 ms timer)
mel('hud').className = 'card hidden';
taps = [];
var downE = { code: 'Enter', key: 'Enter', keyCode: 13, repeat: false, preventDefault: function () {} };
(m.listeners.keydown || []).forEach(function (f) { f(downE); });
setTimeout(function () {
  check('holding OK opens the panel', panelUp() && taps.length === 0, [mel('hud').className, taps]);
  (m.listeners.keyup || []).forEach(function (f) { f(downE); });
  check('letting go of a held OK sends nothing to the PC', taps.length === 0, taps);
  if (failed) { console.log(failed + ' failed'); process.exit(1); }
  console.log('all passed');
  process.exit(0);
}, 800);

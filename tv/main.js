/*
 * Padthru TV app (Samsung Tizen)
 *
 * Shows one of the TV's HDMI inputs full screen inside the app (tizen.tvwindow),
 * reads the controllers paired to the TV through the Gamepad API and streams
 * their state to the Padthru PC app over a WebSocket. The PC app turns that into
 * a virtual DualShock 4 or Xbox 360 controller.
 *
 * Microphone: mic.js sends the headset microphone plugged into the TV to the PC as binary
 * frames ({"mic": 1|0} from the PC switches it).
 *
 * Remote: Red = show/hide info, Green = settings, 1-4 = HDMI input, Blue = capability
 * test (keyboard, mouse, microphone; see probe.js), Back = exit.
 *
 * The link to the PC is paired and encrypted (securelink.js): the first time, the PC
 * shows a 6-digit code that is typed here. After that every connection signs in with
 * the pairing key and every message is encrypted and authenticated.
 *
 * Updates: the installed package is a shell (boot.js). When the paired PC has a different
 * version of these files, it sends them over the encrypted link, boot.js keeps them and
 * runs them from the next start on. "Update" on screen asks for them right away.
 */
// Any script error is shown on screen (and sent to the PC log once connected), so a
// problem on a real TV can be read off a photo instead of failing silently.
window.onerror = function (msg, src, line, col) {
  var t = 'JS error: ' + msg + ' (' + String(src || '').split('/').pop() + ':' + line + ':' + col + ')';
  try { var el = document.getElementById('err'); el.textContent = t; el.style.display = 'block'; } catch (e) {}
  try { if (window.padthruLog) window.padthruLog(t); } catch (e) {}
  return false;
};

(function () {
  'use strict';

  var VERSION = '0.6.0-izaton.16'; // shown in the PC log, so the two TV apps can be told apart
  var PORT = 47811;
  var POLL_MS = 4;             // how often controllers are read
  var KEEPALIVE_MS = 100;      // unchanged state is resent this often (the PC releases input after 600 ms of silence)
  var PROBE_TIMEOUT_MS = 1500; // per address while searching the network
  var SCAN_PARALLEL = 32;

  var store = {
    get: function (k, d) { try { var v = localStorage.getItem('padthru.' + k); return v === null ? d : v; } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem('padthru.' + k, String(v)); } catch (e) {} }
  };

  var host = store.get('host', '');
  var hdmi = parseInt(store.get('hdmi', '0'), 10) || 0;
  var sources = [];       // HDMI inputs as the TV describes them
  var link = null;        // verified WebSocket to the PC
  var pcName = '';
  var connecting = false, scanning = false, failures = 0;
  var pads = {}, rumble = {}, pcKind = {};
  var hudTimer = null, settingsOpen = false, editOctet = '', draftHdmi = 0;
  var logQueue = [];
  var probeQueue = [];    // capability test results waiting for the PC
  var channel = null;     // SecureLink.Channel of the verified link
  var pairing = null;     // the pairing screen's state while it's open
  var pauseUntil = 0;     // no reconnecting before this (pairing cancelled)
  var Boot = window.IzatonBoot || null; // boot.js: which copy of the app runs, keeps updates
  var startedAt = Date.now();
  var appOffer = null;    // {v, h}: the TV app version the PC has
  var updateAsked = false, updating = false;
  var noteTimer = null;

  // This TV's id, made once; the PC keeps one pairing key per TV id.
  var tvId = SecureLink.fromHex(store.get('tvid', ''), SecureLink.ID_LEN);
  if (!tvId) { tvId = SecureLink.random(SecureLink.ID_LEN); store.set('tvid', SecureLink.toHex(tvId)); }
  function pairingKey(pcId) { return SecureLink.fromHex(store.get('key.' + pcId, ''), 32); }

  /* ---------- helpers ---------- */
  function $(id) { return document.getElementById(id); }
  function text(id, value, cls) { var el = $(id); el.textContent = value; if (cls !== undefined) el.className = 'v ' + cls; }
  function showHud(ms) {
    var h = $('hud'); h.className = 'card'; clearTimeout(hudTimer);
    if (ms) hudTimer = setTimeout(hideHud, ms);
  }
  function hideHud() {
    clearTimeout(hudTimer); $('hud').className = 'card hidden';
    // back to the main row once the panel has faded out, so nothing changes while it fades
    hudTimer = setTimeout(function () { if ($('hud').className.indexOf('hidden') >= 0) hudGroup('hud-buttons'); }, 400);
  }
  // The panel's tiles: the main row, or the tests row ('Testler').
  var hudTiles = 'hud-buttons';
  function hudGroup(id) {
    hudTiles = id;
    var main = $('hud-buttons'), tests = $('hud-tests');
    if (main && main.style) main.style.display = id === 'hud-buttons' ? '' : 'none';
    if (tests && tests.style) tests.style.display = id === 'hud-tests' ? '' : 'none';
    if (ui) ui.reset(id);
  }
  function toggleHud() {
    var h = $('hud');
    if (h.className.indexOf('hidden') >= 0) showHud(0); else hideHud();
  }
  // Update news, shown over the key hints at the bottom of the panel; ms = 0 keeps it.
  function note(msg, ms) {
    var el = $('note');
    if (!el) return;
    el.textContent = msg; el.style.display = msg ? 'block' : 'none';
    clearTimeout(noteTimer);
    if (msg && ms) noteTimer = setTimeout(function () { el.style.display = 'none'; }, ms);
    if (msg) showHud(ms ? ms + 1000 : 0);
  }
  function send(obj) {
    if (link && link.readyState === 1) {
      try { link.send(channel ? channel.seal(JSON.stringify(obj)) : JSON.stringify(obj)); return true; } catch (e) {}
    }
    return false;
  }
  // Binary frame (microphone sound), sealed like the rest while the link is encrypted.
  function sendBinary(bytes) {
    if (link && link.readyState === 1) {
      try { link.send(channel ? channel.sealBytes(bytes) : bytes); return true; } catch (e) {}
    }
    return false;
  }
  window.padthruLog = function (m) { log(m); };
  function log(msg) {
    msg = new Date().toISOString().slice(11, 23) + ' ' + msg;
    if (!send({ log: msg })) { logQueue.push(msg); if (logQueue.length > 40) logQueue.shift(); }
  }
  function padName(id) {
    var m = /^"?([^"(]+)"?/.exec(id || '');
    return (m ? m[1] : id || 'Controller').trim().slice(0, 40);
  }

  /* ---------- picture: an HDMI input inside the app ---------- */
  function loadSources(cb) {
    try {
      tizen.systeminfo.getPropertyValue('VIDEOSOURCE', function (vs) {
        var isHdmi = function (s) { return s.type === 'HDMI'; };
        var connected = (vs.connected || []).filter(isHdmi);
        sources = connected.concat((vs.disconnected || []).filter(isHdmi));
        sources.sort(function (a, b) { return a.number - b.number; });
        cb(connected);
      }, function (e) { log('VIDEOSOURCE error: ' + e.message); cb([]); });
    } catch (e) { log('systeminfo unavailable: ' + e.message); cb([]); }
  }

  function sourceFor(n) {
    for (var i = 0; i < sources.length; i++) if (sources[i].number === n) return sources[i];
    return null;
  }

  function showPicture(n) {
    loadSources(function (connected) {
      var target = n || hdmi;
      if (!sourceFor(target)) target = connected.length ? connected[0].number : (sources.length ? sources[0].number : 0);
      var src = sourceFor(target);
      if (!src) { text('src', 'No HDMI input found', 'bad'); return; }
      hdmi = target; store.set('hdmi', hdmi);
      try {
        // setSource() needs the TV's own source object, not a hand-made {type, number}
        tizen.tvwindow.setSource(src, function () {
          tizen.tvwindow.show(function () {
            text('src', 'HDMI ' + hdmi, 'ok');
            setTimeout(describeSignal, 1500);
          }, function (e) { text('src', 'Could not show HDMI ' + hdmi + ': ' + e.message, 'bad'); },
          ['0px', '0px', '1920px', '1080px'], 'MAIN', 'BEHIND');
        }, function (e) { text('src', 'Could not switch to HDMI ' + hdmi + ': ' + e.message, 'bad'); }, 'MAIN');
      } catch (e) { text('src', 'TV window not available: ' + e.message, 'bad'); }
    });
  }

  function describeSignal() {
    try {
      var r = tizen.tvwindow.getVideoResolution('MAIN');
      if (r && r.width >= 640) {
        var hz = r.frequency > 1000 ? Math.round(r.frequency / 100) : r.frequency; // reported in 1/100 Hz
        text('src', 'HDMI ' + hdmi + ' · ' + r.width + '×' + r.height + ' @ ' + hz + ' Hz', 'ok');
        log('signal ' + r.width + 'x' + r.height + ' @' + hz);
      }
    } catch (e) {}
  }

  /* ---------- finding and talking to the PC ---------- */
  // Opens a WebSocket, says hello and hands back the socket only if a Padthru PC answers.
  function probe(addr, timeout, done) {
    var ws, finished = false, timer;
    var finish = function (ok) {
      if (finished) return;
      finished = true; clearTimeout(timer);
      if (!ok) { try { ws.close(); } catch (e) {} }
      done(ok ? ws : null, addr);
    };
    timer = setTimeout(function () { finish(false); }, timeout);
    try { ws = new WebSocket('ws://' + addr + ':' + PORT); ws.binaryType = 'arraybuffer'; } catch (e) { finish(false); return; }
    ws.nonce = SecureLink.random(SecureLink.NONCE_LEN);
    ws.onopen = function () {
      try {
        ws.send(JSON.stringify({ hello: { app: 'padthru-tv', v: VERSION, ua: navigator.userAgent,
          tv: SecureLink.toHex(tvId), n: SecureLink.toHex(ws.nonce), sec: 1 } }));
      } catch (e) { finish(false); }
    };
    ws.onmessage = function (ev) {
      var m; try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.padthru) { pcName = m.name || addr; ws.hello = m; finish(true); }
    };
    ws.onerror = function () { finish(false); };
    ws.onclose = function () { finish(false); };
  }

  // Searching uses plain HTTP: the TV's browser deliberately slows down new WebSocket
  // attempts after many failures, which would make the search miss the PC.
  function ping(addr, timeout, done) {
    var x = new XMLHttpRequest(), finished = false;
    var finish = function (ok) { if (!finished) { finished = true; done(ok, addr); } };
    try {
      x.open('GET', 'http://' + addr + ':' + PORT + '/padthru', true);
      x.timeout = timeout;
      x.onload = function () {
        var j = null; try { j = JSON.parse(x.responseText); } catch (e) {}
        finish(!!(j && j.padthru));
      };
      x.onerror = x.ontimeout = x.onabort = function () { finish(false); };
      x.send();
      setTimeout(function () { if (!finished) { try { x.abort(); } catch (e) {} finish(false); } }, timeout + 200);
    } catch (e) { finish(false); }
  }

  // The PC answered: pair with it if needed, sign in, then use the link.
  function adopt(ws, addr) {
    host = addr; store.set('host', addr);
    failures = 0; scanning = false;
    connecting = true; // until signed in, nothing else tries to connect
    var hello = ws.hello || {};
    var pcId = SecureLink.fromHex(hello.id, SecureLink.ID_LEN);
    var nPc = SecureLink.fromHex(hello.n, SecureLink.NONCE_LEN);
    var done = false;
    var giveUp = function (msg, retryMs) {
      if (done) return;
      done = true; connecting = false; closePairing();
      try { ws.close(); } catch (e) {}
      text('pc', msg, 'bad'); showHud(0);
      setTimeout(connect, retryMs);
    };
    if (hello.sec === 'off') { done = true; connected(ws, addr, null); return; } // the PC doesn't ask for pairing
    if (!pcId || !nPc || (hello.sec !== 'auth' && hello.sec !== 'pair')) {
      if (hello.sec === 'locked') giveUp('Pairing is paused on ' + pcName + ' after too many wrong codes. Try again later.', 60000);
      else giveUp('Izaton on ' + pcName + ' is too old for a secure link. Please update the PC app.', 15000);
      return;
    }
    var pcHex = SecureLink.toHex(pcId);
    var sid = new Uint8Array(32); sid.set(ws.nonce); sid.set(nPc, 16);
    var base = null, pake = null;

    var signIn = function (key) {
      base = SecureLink.sessionBase(key, sid);
      ws.send(JSON.stringify({ auth: SecureLink.toHex(SecureLink.proof(base, 'tv')) }));
      text('pc', 'Signing in to ' + pcName + '…', 'bad');
    };
    var startPairing = function () {
      openPairing(function (pin) {        // the user typed 6 digits
        pake = new SecureLink.PinExchange(pin, sid, tvId, pcId);
        ws.send(JSON.stringify({ pake: SecureLink.toHex(pake.pub) }));
      }, function () {                    // Back: cancelled
        pauseUntil = Date.now() + 30000;
        giveUp('Pairing cancelled. Trying again in 30 seconds (or open Settings with OK).', 30000);
      });
    };

    ws.onmessage = function (ev) {
      var m; try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.sec === 'off') { done = true; closePairing(); connected(ws, addr, null); return; }
      if (m.sec === 'pair') { store.set('key.' + pcHex, ''); startPairing(); return; }
      if (m.sec === 'locked') { giveUp('Pairing is paused on ' + pcName + ' after too many wrong codes. Try again later.', 60000); return; }
      if (m.pake && pake) {
        var r = pake.finish(SecureLink.fromHex(m.pake, 32));
        pake = null;
        if (!r || !SecureLink.equal(r.confirmPc, SecureLink.fromHex(m.ok, 32))) {
          pairingWrong();
          return;
        }
        ws.send(JSON.stringify({ ok: SecureLink.toHex(r.confirmTv) }));
        store.set('key.' + pcHex, SecureLink.toHex(r.pairingKey));
        closePairing();
        log('paired with ' + pcName);
        signIn(r.pairingKey);
        return;
      }
      if (m.auth && base) {
        if (!SecureLink.equal(SecureLink.fromHex(m.auth, 32), SecureLink.proof(base, 'pc'))) {
          giveUp(pcName + ' could not prove it is your paired PC. Retrying…', 10000);
          return;
        }
        done = true;
        connected(ws, addr, new SecureLink.Channel(base));
      }
    };
    ws.onclose = function () { giveUp('Lost connection to ' + pcName + ', reconnecting…', 1000); };

    var key = pairingKey(pcHex);
    if (hello.sec === 'auth' && key) signIn(key);
    else if (hello.sec === 'auth') ws.send(JSON.stringify({ pair: 1 })); // this TV lost its key: pair again
    else { store.set('key.' + pcHex, ''); startPairing(); }
  }

  function connected(ws, addr, ch) {
    link = ws; channel = ch; connecting = false; appOffer = null; updating = false;
    text('pc', 'Connected to ' + pcName + (ch ? ' (paired, encrypted)' : ''), 'ok'); showHud(4000);
    while (logQueue.length) send({ log: logQueue.shift() });
    while (probeQueue.length) send(probeQueue.shift());
    for (var k in pads) pads[k].sent = 0; // resend full state
    ws.onmessage = function (ev) {
      var t;
      if (ch) {
        if (typeof ev.data === 'string') return; // only encrypted messages count now
        t = ch.open(ev.data);
        if (t === null) return;                   // forged, damaged or replayed
      } else {
        if (typeof ev.data !== 'string') return;  // pairing off: plain JSON
        t = ev.data;
      }
      var m; try { m = JSON.parse(t); } catch (e) { return; }
      if (m.r) rumble[m.r[0]] = [m.r[1] / 255, m.r[2] / 255];
      if (m.k) { pcKind[m.k[0]] = m.k[1]; showPad(m.k[0]); }
      if (m.app) appOffered(m.app);
      if (m.appb) appArrived(m.appb);
      if (m.mic !== undefined && mic) mic.set(m.mic);
    };
    ws.onerror = function () {};
    ws.onclose = function () {
      if (link !== ws) return;
      link = null; channel = null;
      if (mic) mic.disconnected();
      text('pc', 'Lost connection to ' + pcName + ', reconnecting…', 'bad'); showHud(10000);
      setTimeout(connect, 1000);
    };
    log('connected to ' + addr + ' (TV app ' + VERSION + (ch ? ', encrypted)' : ', pairing off, not encrypted)'));
  }

  /* ---------- pairing screen ---------- */
  function renderPairing() {
    var d = pairing.digits, out = [];
    // One box per digit; the digit being picked with ▲ ▼ (remotes without number keys) is highlighted.
    for (var i = 0; i < SecureLink.PIN_DIGITS; i++) {
      if (i === 3) out.push('<span class="sp"></span>');
      if (i < d.length) out.push('<span class="d">' + d.charAt(i) + '</span>');
      else if (i === d.length && !pairing.busy) out.push('<span class="d cur">' + pairing.cur + '</span>');
      else out.push('<span class="d">_</span>');
    }
    $('pair-pc').textContent = pcName;
    $('pair-code').innerHTML = out.join('');
    $('pair-msg').textContent = pairing.msg;
    $('pair-msg').className = 'hint' + (pairing.bad ? ' bad' : '');
  }
  function openPairing(onCode, onCancel) {
    if (pairing) { pairing.onCode = onCode; pairing.onCancel = onCancel; pairing.digits = ''; pairing.cur = 0; pairing.busy = false; renderPairing(); return; }
    pairing = { digits: '', cur: 0, msg: 'The code is on your PC screen.', bad: false, busy: false, onCode: onCode, onCancel: onCancel };
    renderPairing();
    $('pair').className = 'card';
    text('pc', 'Pairing with ' + pcName + '…', 'bad');
  }
  function closePairing() { pairing = null; $('pair').className = 'card hidden'; }
  function pairingWrong() {
    if (!pairing) return;
    pairing.digits = ''; pairing.cur = 0; pairing.busy = false; pairing.bad = true;
    pairing.msg = 'Wrong code. Type the code your PC shows now (it changes after 3 wrong tries).';
    renderPairing();
  }
  function pairingInput(c) {
    var p = pairing;
    if (c >= 96 && c <= 105) c -= 48;             // keyboard number pad
    if (c === 10009 || c === 27) { var cancel = p.onCancel; closePairing(); cancel(); return; }
    if (p.busy) return;
    if (c >= 48 && c <= 57 && p.digits.length < SecureLink.PIN_DIGITS) { p.digits += String(c - 48); p.cur = 0; }
    else if ((c === 37 || c === 8) && p.digits.length) { p.cur = +p.digits.slice(-1); p.digits = p.digits.slice(0, -1); }
    // Remotes without number keys: ▲ ▼ change the digit, OK or ▶ takes it.
    else if (c === 38) p.cur = (p.cur + 1) % 10;
    else if (c === 40) p.cur = (p.cur + 9) % 10;
    else if ((c === 13 || c === 39) && p.digits.length < SecureLink.PIN_DIGITS) { p.digits += String(p.cur); p.cur = 0; }
    p.bad = false; p.msg = 'The code is on your PC screen.';
    if (p.digits.length === SecureLink.PIN_DIGITS) {
      p.busy = true; p.msg = 'Checking…';
      var pin = p.digits;
      setTimeout(function () { try { p.onCode(pin); } catch (e) { log('pairing error: ' + e.message); pairingWrong(); } }, 30);
    }
    renderPairing();
  }

  function connect() {
    if (link || connecting || scanning) return;
    if (Date.now() < pauseUntil) { setTimeout(connect, pauseUntil - Date.now()); return; }
    if (!host) { scan(); return; }
    connecting = true;
    text('pc', 'Connecting to ' + host + '…', 'bad');
    probe(host, 2500, function (ws, addr) {
      connecting = false;
      if (ws) { adopt(ws, addr); return; }
      failures++;
      if (failures >= 2) scan(); else setTimeout(connect, 1500);
    });
  }

  var tvAddress = '';
  function isIp(ip) { return /^\d+\.\d+\.\d+\.\d+$/.test(ip || '') && ip !== '0.0.0.0'; }
  function myAddress() {
    if (isIp(tvAddress)) return tvAddress;
    try { var ip = webapis.network.getIp(); if (isIp(ip)) tvAddress = ip; } catch (e) {}
    return tvAddress;
  }
  // The TV's address, asked of every API that might know it.
  function findMyAddress(cb) {
    if (myAddress()) { cb(tvAddress); return; }
    var props = ['ETHERNET_NETWORK', 'WIFI_NETWORK'], i = 0;
    var tryNext = function () {
      if (i >= props.length) { cb(''); return; }
      var prop = props[i++];
      try {
        tizen.systeminfo.getPropertyValue(prop, function (n) {
          if (n && isIp(n.ipAddress)) { tvAddress = n.ipAddress; cb(tvAddress); } else tryNext();
        }, function () { tryNext(); });
      } catch (e) { tryNext(); }
    };
    tryNext();
  }

  // Tries every address on the TV's own /24 network, SCAN_PARALLEL at a time.
  function scan() {
    if (scanning || link) return;
    scanning = true; failures = 0;
    text('pc', 'Looking for your PC…', 'bad'); showHud(0);
    findMyAddress(function (mine) { runScan(mine); });
  }

  function runScan(mine) {
    log('searching for the PC, TV address ' + (mine || 'unknown'));
    var prefixes = mine ? [mine.replace(/\.\d+$/, '')] : ['192.168.1', '192.168.0', '10.0.0', '192.168.2'];
    var queue = [];
    if (host) queue.push(host);
    prefixes.forEach(function (p) {
      for (var i = 1; i < 255; i++) { var a = p + '.' + i; if (a !== mine && a !== host) queue.push(a); }
    });
    var total = queue.length, tried = 0, active = 0, found = false;
    var next = function () {
      while (!found && active < SCAN_PARALLEL && queue.length) {
        active++;
        ping(queue.shift(), PROBE_TIMEOUT_MS, function (ok, addr) {
          active--; tried++;
          if (found) return;
          if (ok) {
            found = true;
            log('found the PC at ' + addr + ' after ' + tried + ' addresses');
            probe(addr, 3000, function (ws) {
              if (ws) { scanning = false; adopt(ws, addr); return; }
              // it answered the search but the controller link failed; remember it and keep trying it
              scanning = false; host = addr; store.set('host', addr);
              setTimeout(connect, 1000);
            });
            return;
          }
          if (tried % 8 === 0) text('pc', 'Looking for your PC… ' + Math.round(tried * 100 / total) + '%', 'bad');
          if (queue.length) next();
          else if (active === 0) {
            scanning = false;
            text('pc', 'PC not found. Is Izaton running on your PC? Retrying…', 'bad');
            setTimeout(connect, 5000);
          }
        });
      }
    };
    next();
  }

  function reconnectNow() {
    failures = 0; pauseUntil = 0;
    if (link) { var old = link; link = null; channel = null; try { old.close(); } catch (e) {} }
    connect();
  }

  /* ---------- updates from the PC (see boot.js) ---------- */
  // The same fingerprint as app_bundle() in pc/padthru.py: SHA-256 over the markup, the
  // stylesheets and the scripts, with their names, joined by zero bytes.
  function appHash(html, styles, scripts) {
    var parts = ['izaton-app1', 'html', html], i;
    for (i = 0; i < styles.length; i++) parts.push('css', styles[i][0], styles[i][1]);
    for (i = 0; i < scripts.length; i++) parts.push('js', scripts[i][0], scripts[i][1]);
    return SecureLink.toHex(SecureLink.sha256(SecureLink.utf8(parts.join('\u0000'))));
  }

  // The fingerprint of the copy that runs now. For the PC's copy boot.js knows it; for the
  // files inside the package they are read back once (cb('') if that doesn't work).
  var ownHash = Boot && Boot.mode === 'pc' ? Boot.hash : '';
  function runningHash(cb) {
    if (ownHash) { cb(ownHash); return; }
    var names = ['index.html', 'style.css'].concat(Boot ? Boot.embeddedScripts : []), files = {}, left = names.length, bad = false;
    names.forEach(function (n) {
      var x = new XMLHttpRequest();
      var done = function () {
        // packaged files answer with status 0
        if ((x.status === 200 || x.status === 0) && x.responseText) files[n] = x.responseText; else bad = true;
        if (--left) return;
        if (bad) { cb(''); return; }
        var m = /<!-- izaton:app -->\n?([\s\S]*?)<!-- \/izaton:app -->/.exec(files['index.html']);
        if (!m) { cb(''); return; }
        ownHash = appHash(m[1], [['style.css', files['style.css']]],
          Boot.embeddedScripts.map(function (s) { return [s, files[s]]; }));
        cb(ownHash);
      };
      try { x.open('GET', n, true); x.onload = done; x.onerror = function () { bad = true; done(); }; x.send(); }
      catch (e) { bad = true; done(); }
    });
  }

  function runningVersion() { return Boot && Boot.mode === 'pc' && Boot.version ? Boot.version : VERSION; }
  function showVersion() {
    var el = $('ver');
    if (el) el.textContent = 'v' + runningVersion() + (Boot && Boot.mode === 'pc' ? ' · updated from the PC' : '');
  }

  // The PC says which version it has (right after sign-in).
  function appOffered(a) {
    if (!a || typeof a.v !== 'string' || typeof a.h !== 'string') return;
    appOffer = a;
    if (!Boot || !Boot.install) return; // an app without boot.js can't take updates
    runningHash(function (h) {
      if (h === a.h) {
        if (updateAsked) note('Up to date: v' + runningVersion() + ' (same as the PC)', 5000);
        updateAsked = false;
        return;
      }
      log('PC has TV app ' + a.v + ' (' + a.h.slice(0, 12) + '), running ' + runningVersion() + ' (' + (h || '?').slice(0, 12) + ')');
      // Right after starting, or with no controller in use, update at once; otherwise ask.
      var idle = true;
      for (var k in pads) idle = false;
      if (updateAsked || idle || Date.now() - startedAt < 60000) fetchUpdate();
      else note('The PC has a new version (v' + a.v + '). Pick Update to install it.', 0);
    });
  }
  function fetchUpdate() {
    if (updating) return;
    updating = true;
    note('Getting the update from the PC…', 0);
    if (!send({ getapp: 1 })) { updating = false; note('Not connected to the PC.', 5000); }
  }
  function appArrived(b) {
    if (!updating) return;
    updating = false; updateAsked = false;
    var ok = b && typeof b.html === 'string' && b.styles && b.scripts;
    if (ok) { try { ok = appHash(b.html, b.styles, b.scripts) === b.h; } catch (e) { ok = false; } }
    if (!ok || !Boot.install(b)) { note('The update could not be saved.', 8000); log('update from the PC rejected or not saved'); return; }
    log('installed TV app ' + b.v + ' from the PC, restarting');
    note('v' + b.v + ' installed, restarting…', 0);
    releaseAll();
    setTimeout(function () { Boot.reload(); }, 800);
  }
  // The on-screen "Update" button.
  function updateNow() {
    if (!Boot || !Boot.install) { note('This install can\'t take updates; reinstall Izaton.wgt.', 8000); return; }
    if (!link) { note('Not connected to the PC.', 5000); return; }
    if (!appOffer) { note('Izaton on the PC doesn\'t send updates. Update Izaton.exe first.', 8000); return; }
    updateAsked = true;
    note('Checking…', 0);
    appOffered(appOffer);
  }

  /* ---------- controllers ---------- */
  function r3(v) { return Math.round(v * 1000) / 1000; }

  function showPad(idx) {
    var p = pads[idx];
    if (!p) return;
    text('pad', p.name + (pcKind[idx] ? ' · PC sees it as ' + pcKind[idx] : ''), 'ok');
    showHud(4000);
  }

  // What this TV gives apps beyond buttons and sticks (motion, touchpad, raw USB/HID access).
  // Logged to the PC so it's easy to see what a given TV model could support.
  function describePad(gp) {
    var extra = [];
    try { extra.push('vibration=' + (gp.vibrationActuator ? gp.vibrationActuator.type : 'none')); } catch (e) {}
    try { extra.push('haptics=' + (gp.hapticActuators ? gp.hapticActuators.length : 'none')); } catch (e) {}
    try { extra.push('pose=' + (gp.pose ? 'yes' : 'none')); } catch (e) {}
    try { extra.push('touch=' + ('touchEvents' in gp ? 'yes' : 'none')); } catch (e) {}
    try { extra.push('hand=' + (gp.hand || 'none')); } catch (e) {}
    return 'controller ' + gp.index + ': ' + gp.id + ' mapping=' + gp.mapping + ' buttons=' + gp.buttons.length +
      ' axes=' + gp.axes.length + ' ' + extra.join(' ');
  }

  // Yellow: can this TV hand the raw USB controller to the app (WebUSB)? That would carry
  // the DualShock's motion sensors, touchpad and light bar. Results go to the PC log.
  function hex(view) {
    var out = [];
    for (var i = 0; i < view.byteLength; i++) out.push(('0' + view.getUint8(i).toString(16)).slice(-2));
    return out.join(' ');
  }
  function usbProbe() {
    if (!navigator.usb) { log('usb probe: this TV has no WebUSB'); return; }
    text('pad', 'Testing USB access…', 'bad'); showHud(6000);
    navigator.usb.getDevices().then(function (list) {
      log('usb probe: ' + list.length + ' device(s) already allowed');
    }, function (e) { log('usb probe: getDevices ' + e.name + ': ' + e.message); });
    var dev;
    var p;
    try { p = navigator.usb.requestDevice({ filters: [{ vendorId: 0x054c }, { vendorId: 0x2dc8 }, { vendorId: 0x045e }] }); }
    catch (e) { log('usb probe: requestDevice threw ' + e.name + ': ' + e.message); return; }
    p.then(function (d) {
      dev = d;
      log('usb probe: got ' + d.manufacturerName + ' ' + d.productName + ' ' + d.vendorId.toString(16) + ':' + d.productId.toString(16));
      return d.open();
    }).then(function () {
      var cfg = dev.configuration || dev.configurations[0];
      var desc = cfg.interfaces.map(function (i) { return i.interfaceNumber + '/class ' + i.alternate.interfaceClass; }).join(', ');
      log('usb probe: opened, interfaces ' + desc);
      return dev.claimInterface(cfg.interfaces[0].interfaceNumber).then(function () {
        var eps = cfg.interfaces[0].alternate.endpoints.filter(function (e) { return e.direction === 'in'; });
        log('usb probe: claimed interface ' + cfg.interfaces[0].interfaceNumber + ', reading endpoint ' + (eps[0] && eps[0].endpointNumber));
        return dev.transferIn(eps[0].endpointNumber, 64);
      });
    }).then(function (r) {
      log('usb probe: raw report (' + r.status + '): ' + hex(r.data));
      text('pad', 'USB access works', 'ok'); showHud(6000);
    }).catch(function (e) {
      log('usb probe: ' + e.name + ': ' + e.message);
      text('pad', 'USB access blocked: ' + e.message, 'bad'); showHud(8000);
    });
  }

  function describeTv() {
    var caps = [];
    caps.push('webhid=' + ('hid' in navigator ? 'yes' : 'no'));
    caps.push('webusb=' + ('usb' in navigator ? 'yes' : 'no'));
    caps.push('motion=' + (typeof DeviceMotionEvent !== 'undefined' ? 'api' : 'no'));
    caps.push('ua=' + navigator.userAgent);
    return 'TV capabilities: ' + caps.join(' ');
  }

  function poll() {
    var now = Date.now();
    var list = navigator.getGamepads ? navigator.getGamepads() : [];
    var seen = {};
    for (var i = 0; i < list.length; i++) {
      var gp = list[i];
      if (!gp || !gp.connected) continue;
      var idx = gp.index;
      seen[idx] = true;
      var b = [], a = [], j;
      for (j = 0; j < gp.buttons.length; j++) b.push(r3(gp.buttons[j].value || (gp.buttons[j].pressed ? 1 : 0)));
      for (j = 0; j < gp.axes.length; j++) a.push(r3(gp.axes[j]));
      var sig = b.join(',') + '|' + a.join(',');
      var p = pads[idx];
      if (!p) {
        p = pads[idx] = { sig: '', sent: 0, name: padName(gp.id) };
        showPad(idx);
        log(describePad(gp));
      }
      if (link && (sig !== p.sig || now - p.sent >= KEEPALIVE_MS)) {
        var msg = { i: idx, b: b, a: a };
        if (!p.sent) { msg.id = gp.id; msg.m = gp.mapping; }
        if (send(msg)) { p.sig = sig; p.sent = now; }
      }
      var rm = rumble[idx];
      if (rm && (rm[0] > 0 || rm[1] > 0) && gp.vibrationActuator && (!p.rumbleAt || now - p.rumbleAt > 150)) {
        p.rumbleAt = now;
        try { gp.vibrationActuator.playEffect('dual-rumble', { duration: 200, strongMagnitude: rm[0], weakMagnitude: rm[1] }); } catch (e) {}
      }
    }
    for (var k in pads) {
      if (!seen[k]) {
        send({ i: +k, gone: 1 });
        delete pads[k]; delete pcKind[k];
        text('pad', 'Disconnected. Press any button to reconnect', 'bad'); showHud(5000);
      }
    }
  }

  function releaseAll() {
    for (var k in pads) send({ i: +k, gone: 1 });
    pads = {};
  }

  /* ---------- settings (Green) ---------- */
  function prefix() {
    var base = host || myAddress();
    return base ? base.replace(/\.\d+$/, '') : '192.168.1';
  }
  function hdmiChoices() {
    var n = sources.map(function (s) { return s.number; });
    return n.length ? n : [1, 2, 3, 4];
  }
  // Three rows, ▲ ▼ moves between them: the PC address (◀ ▶ or the number keys change its last
  // part), the HDMI input (◀ ▶), and the buttons (◀ ▶ pick, OK presses). OK on a value row saves.
  var setRow = 0, SET_ROWS = ['set-row-host', 'set-row-hdmi', 'set-buttons'];
  function lastOctet() { return editOctet ? +editOctet : (host ? +host.split('.').pop() : 0); }
  function renderSettings() {
    var last = lastOctet();
    $('set-host').innerHTML = last ? prefix() + '.<b>' + last + '</b>' : 'Automatic';
    $('set-hdmi').textContent = 'HDMI ' + draftHdmi;
    for (var i = 0; i < SET_ROWS.length; i++) {
      var el = $(SET_ROWS[i]);
      el.className = el.className.replace(/ ?sfocus/g, '') + (i === setRow ? ' sfocus' : '');
    }
    var btns = $('set-buttons').getElementsByTagName('button');
    if (setRow !== 2) for (var j = 0; j < btns.length; j++) btns[j].className = '';
    else if (ui) ui.reset('set-buttons');
    $('set-hint').textContent = setRow === 0
      ? (last ? 'Change the last number with ◀ ▶, or type it with the number keys.' : 'Izaton finds your PC by itself. Press ◀ ▶ to type its address instead.')
      : setRow === 1 ? 'The HDMI input your PC is plugged into.'
      : 'Find my PC forgets the address and searches the network again.';
  }
  function openSettings() {
    settingsOpen = true; editOctet = ''; draftHdmi = hdmi || hdmiChoices()[0]; setRow = 0;
    hideHud();
    renderSettings(); $('settings').className = 'card';
  }
  function closeSettings() { settingsOpen = false; $('settings').className = 'card hidden'; }
  function settingsKey(c) {
    if (c >= 48 && c <= 57) {
      editOctet = (editOctet + (c - 48)).slice(-3);
      if (+editOctet > 254 || +editOctet === 0) editOctet = String(c - 48);
      setRow = 0; renderSettings();
    } else if (c === 38 || c === 40) {
      setRow = Math.max(0, Math.min(SET_ROWS.length - 1, setRow + (c === 40 ? 1 : -1)));
      renderSettings();
    } else if ((c === 37 || c === 39) && setRow === 0) {
      var n = lastOctet() || (myAddress() ? +myAddress().split('.').pop() : 100);
      if (lastOctet()) n = n + (c === 39 ? 1 : -1);
      if (n > 254) n = 1; if (n < 1) n = 254;
      editOctet = String(n); renderSettings();
    } else if ((c === 37 || c === 39) && setRow === 1) {
      var ch = hdmiChoices(), pos = ch.indexOf(draftHdmi);
      pos = (pos + (c === 39 ? 1 : ch.length - 1)) % ch.length;
      draftHdmi = ch[pos < 0 ? 0 : pos]; renderSettings();
    } else if ((c === 37 || c === 39) && setRow === 2) {
      if (ui) ui.move('set-buttons', c === 39 ? 1 : -1);
    } else if (c === 13 && setRow === 2 && ui && ui.current('set-buttons') !== 'save') {
      settingsKey(ui.current('set-buttons') === 'search' ? 405 : 10009);
    } else if (c === 13) {
      closeSettings();
      if (draftHdmi !== hdmi) showPicture(draftHdmi);
      if (editOctet && +editOctet > 0) {
        var addr = prefix() + '.' + (+editOctet);
        if (addr !== host) { host = addr; store.set('host', addr); reconnectNow(); }
      }
      showHud(4000);
    } else if (c === 405) {
      closeSettings(); host = ''; store.set('host', ''); reconnectNow();
    } else if (c === 10009 || c === 404) {
      closeSettings(); showHud(4000);
    }
  }

  /* ---------- capability test (Blue or the on-screen button, probe.js) ---------- */
  var ui = window.PadthruButtons || null;
  var capTest = window.PadthruProbe || null; // not 'probe': that name is the PC probe() above
  if (capTest) capTest.init({
    send: function (msg, summary) {
      if (!send(msg)) { probeQueue.push(msg); if (probeQueue.length > 200) probeQueue.shift(); }
      // also as a plain log line, so a PC app without probe.log support (the original Padthru) keeps it too
      if (summary) log('test ' + String(summary).slice(0, 470));
    }
  });

  /* ---------- keyboard and mouse mode (kbm.js) ---------- */
  var kbm = window.IzatonKbm || null;
  if (kbm) kbm.init({
    send: function (msg) { return send(msg); },
    log: log,
    onExit: function () { holdBack(); kbmLeftAt = Date.now(); showHud(4000); }
  });

  /* ---------- keyboard and mouse test screen (kbtest.js) ---------- */
  var kbTest = window.IzatonKbTest || null;
  if (kbTest) kbTest.init({
    send: function (msg, summary) {
      if (!send(msg)) { probeQueue.push(msg); if (probeQueue.length > 200) probeQueue.shift(); }
      if (summary) log(String(summary).slice(0, 470));
    },
    log: log,
    onExit: function () { holdBack(); showHud(4000); }
  });

  /* ---------- microphone (mic.js) ---------- */
  var mic = window.IzatonMic || null;
  if (mic) mic.init({
    send: function (msg) { return send(msg); },
    sendBinary: sendBinary,
    buffered: function () { return link ? link.bufferedAmount || 0 : 0; },
    log: log
  });

  // Once per start: why the last start failed (errlog.js), and which keys the TV lets the app
  // register. F1-F12 never reach the app on Tizen 10; if the TV offers them by name, take them.
  function reportStartup() {
    try {
      var last = localStorage.getItem('izaton.lastError');
      if (last) { log('last JS error: ' + last.slice(0, 450)); localStorage.removeItem('izaton.lastError'); }
    } catch (e) {}
    try {
      var names = tizen.tvinputdevice.getSupportedKeys().map(function (k) { return k.name; });
      var fkeys = names.filter(function (n) { return /^F\d+$/.test(n); });
      fkeys.forEach(function (n) { try { tizen.tvinputdevice.registerKey(n); } catch (e) {} });
      for (var i = 0; i < names.length; i += 40) log('tv keys ' + (i + 1) + ': ' + names.slice(i, i + 40).join(' '));
      log('F keys offered by the TV: ' + (fkeys.join(' ') || 'none'));
    } catch (e) { log('tv keys: ' + e.message); }
  }

  /* ---------- remote control ---------- */
  ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9', 'ColorF0Red', 'ColorF1Green', 'ColorF2Yellow', 'ColorF3Blue'].forEach(function (k) {
    try { tizen.tvinputdevice.registerKey(k); } catch (e) {}
  });
  // Exit: the remote's Exit key, and what the TV sends for a held Back or a held Esc on a
  // keyboard. Left to the TV, it closes the app at once; registered, the app decides: the
  // remote still leaves the app from the main panel, a held keyboard Esc never does.
  var EXIT = 10182;
  try {
    tizen.tvinputdevice.registerKey('Exit');
    EXIT = tizen.tvinputdevice.getKey('Exit').code || EXIT;
  } catch (e) { log('Exit key: ' + e.message); }
  window.IzatonExitCode = EXIT;
  function exitApp() { try { tizen.application.getCurrentApplication().exit(); } catch (x) {} }

  // Back (and Esc on a keyboard, which the TV reports as Back) closes a screen on its way down.
  // A held key keeps repeating, and those repeats must not reach the main panel, where Back
  // leaves the app: so after a screen closes, Back does nothing until the key is let go.
  var backHeldUntil = 0;
  function isBack(e) { return e.keyCode === 10009 || e.code === 'Escape'; }
  function holdBack() { backHeldUntil = Date.now() + 800; }
  document.addEventListener('keyup', function (e) { if (isBack(e)) backHeldUntil = 0; });

  document.addEventListener('keydown', function (e) {
    var c = e.keyCode;
    var keyboardEsc = e.code === 'Escape';
    if (c === EXIT && !keyboardEsc && !(kbm && kbm.isOn()) && !(kbTest && kbTest.isOpen())) {
      e.preventDefault(); exitApp(); return;                  // Exit on the remote
    }
    if (c === EXIT && keyboardEsc && !(kbm && kbm.isOn())) { e.preventDefault(); return; }   // a held Esc
    if (isBack(e)) {
      if (e.repeat || Date.now() < backHeldUntil) { holdBack(); e.preventDefault(); return; }
      // one of the screens below takes this press; its repeats are swallowed above
      if (pairing || (kbm && kbm.isOn()) || (kbTest && kbTest.isOpen()) || (capTest && capTest.isOpen()) ||
          settingsOpen || hudTiles === 'hud-tests') holdBack();
    }
    if (pairing) { pairingInput(c); e.preventDefault(); return; }
    if (kbm && kbm.isOn()) { kbm.onKey(e); if (!kbm.isOn()) holdBack(); return; }
    if (kbTest && kbTest.isOpen()) { kbTest.onKey(e); if (!kbTest.isOpen()) holdBack(); return; }
    if (capTest && capTest.isOpen()) { capTest.onKey(e); return; }
    if (settingsOpen) { settingsKey(c); e.preventDefault(); return; }
    if (c === 406 && capTest) { capTest.toggle(); return; }
    // A keyboard key the remote doesn't have turns keyboard/mouse mode on by itself (the
    // first key goes to the PC too), so a keyboard just works: no button to press first.
    if (kbm && !pairing && isKeyboardOnly(e)) { autoKbm('key ' + e.code); kbm.onKey(e); return; }
    // On-screen buttons, for remotes without number or color keys: OK shows the panel,
    // arrows pick a button, OK presses it.
    if (ui && (c === 13 || (c >= 37 && c <= 40))) {
      var visible = $('hud').className.indexOf('hidden') < 0;
      if (!visible) { hudGroup('hud-buttons'); showHud(15000); }
      else if (c === 13) hudAction(ui.current(hudTiles));
      else { ui.move(hudTiles, c === 37 || c === 38 ? -1 : 1); showHud(15000); }
      e.preventDefault();
      return;
    }
    // Number and color keys are remote shortcuts (1-4 pick the HDMI input). A keyboard sends
    // the same keyCodes for its 1-4 and F1-F4 but with a real code (Digit1, F1, ...): those
    // do nothing here, so typing on the keyboard doesn't switch the picture.
    var fromKeyboard = !!e.code && e.code.indexOf('XF86') !== 0;
    if (fromKeyboard && ((c >= 48 && c <= 57) || (c >= 96 && c <= 105) || (c >= 403 && c <= 406))) { e.preventDefault(); return; }
    if (c >= 49 && c <= 52) { showPicture(c - 48); showHud(3000); }
    else if (c === 403) toggleHud();
    else if (c === 404) openSettings();
    else if (c === 405) usbProbe();
    else if (c === 10009 && hudTiles === 'hud-tests') { hudGroup('hud-buttons'); showHud(15000); }
    else if (c === 10009 && keyboardEsc) toggleHud();   // Esc on a keyboard never closes the app
    else if (c === 10009) exitApp();                    // Back on the remote, from the main panel
  });

  // Keys only a keyboard has. Arrows, Enter and Esc (= Back) come from the remote too, and
  // remote-only keys have no code or an XF86 one.
  function isKeyboardOnly(e) {
    var code = e.code || '';
    if (!code || code.indexOf('XF86') === 0 || code === 'Escape' || code === 'Enter' || code === 'NumpadEnter') return false;
    if (/^Arrow/.test(code)) return false;
    return !(kbm.isLeaveCombo && kbm.isLeaveCombo(e));
  }
  var kbmLeftAt = 0, mouseTravel = 0;
  function screenOpen() {
    return pairing || settingsOpen || (kbTest && kbTest.isOpen()) || (capTest && capTest.isOpen()) ||
      $('hud').className.indexOf('hidden') < 0;
  }
  function autoKbm(why) {
    if (!kbm || kbm.isOn()) return;
    hideHud();
    kbm.start();
    log('keyboard/mouse mode on by itself (' + why + ')');
  }
  // The mouse: moving it a little or clicking with no panel on screen turns the mode on too.
  // Not right after leaving the mode (Back), so the hand on the mouse doesn't bring it back.
  document.addEventListener('mousemove', function (e) {
    if (!kbm || kbm.isOn() || screenOpen() || Date.now() - kbmLeftAt < 3000) { mouseTravel = 0; return; }
    mouseTravel += Math.abs(e.movementX || 0) + Math.abs(e.movementY || 0);
    if (mouseTravel > 40) { mouseTravel = 0; autoKbm('mouse'); }
  }, true);
  document.addEventListener('mousedown', function (e) {
    if (!kbm || kbm.isOn() || screenOpen()) return;
    e.preventDefault();
    autoKbm('click');
    if (kbm.lock) kbm.lock();   // the click is the user gesture Pointer Lock needs
  }, true);

  function hudAction(act) {
    if (act === 'settings') openSettings();
    else if (act === 'tests') { hudGroup('hud-tests'); showHud(15000); }
    else if (act === 'back') { hudGroup('hud-buttons'); showHud(15000); }
    else if (act === 'test') { if (capTest) { hideHud(); capTest.toggle(); } }
    else if (act === 'mic') { if (mic) { mic.toggle(); showHud(5000); } }
    else if (act === 'kbm') { if (kbm) { hideHud(); kbm.start(); } }
    else if (act === 'kbtest') { if (kbTest) { hideHud(); kbTest.start(); } }
    else if (act === 'usb') { hudGroup('hud-buttons'); usbProbe(); }
    else if (act === 'update') updateNow();
    else if (act === 'hide') hideHud();
  }
  if (ui) {
    hudGroup('hud-buttons');
    ui.onClick('hud-buttons', hudAction);
    ui.onClick('hud-tests', hudAction);
    ui.onClick('set-buttons', function (act) { setRow = 2; settingsKey(act === 'save' ? 13 : act === 'search' ? 405 : 10009); });
  }

  document.addEventListener('visibilitychange', function () {
    if (document.hidden) { releaseAll(); if (kbm) kbm.stop(); if (kbTest) kbTest.stop(); if (mic) mic.pause(); log('app hidden'); }
    else { log('app visible'); showPicture(hdmi); if (mic) mic.resume(); }
  });

  try { webapis.appcommon.setScreenSaver(webapis.appcommon.AppCommonScreenSaverState.SCREEN_SAVER_OFF); } catch (e) {}
  try { tizen.tvwindow.addVideoResolutionChangeListener(function () { setTimeout(describeSignal, 300); }, 'MAIN'); } catch (e) {}

  showHud(0);
  showVersion();
  if (Boot && Boot.note) { note(Boot.note, 15000); log('boot: ' + Boot.note); }
  showPicture(0);
  log(describeTv());
  reportStartup();
  connect();
  setInterval(function () { poll(); if (kbm) kbm.flush(); }, POLL_MS);
  // Up and running: boot.js keeps this copy (a PC copy that never gets here is dropped).
  if (Boot) Boot.ok();
})();

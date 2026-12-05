/*
 * Izaton microphone: the headset microphone plugged into the TV becomes a microphone on the PC.
 *
 * getUserMedia opens the microphone (a USB headset is preferred over the TV's built-in one),
 * an AudioWorklet turns it into 16-bit PCM, and every 10 ms one small binary frame goes to the
 * PC over the same WebSocket as everything else:
 *
 *   byte 0     1  (audio; a JSON message starts with "{")
 *   byte 1     1  (format: 16-bit signed little-endian mono PCM)
 *   bytes 2-3  sequence number, little-endian, wraps at 65536
 *   bytes 4-7  sample rate, little-endian
 *   then       the samples (480 at 48 kHz)
 *
 * While the link is encrypted the frame is sealed like any other message (securelink.js).
 * The PC plays it into a virtual audio cable (VB-CABLE), which games and Discord pick as their
 * microphone. The PC decides whether the microphone is on ({"mic": 1|0} from the PC); the
 * Mic tile on the TV asks the PC to switch it ({"micset": 1|0}).
 *
 * On screen: a small badge in the top right corner with a level bar while the microphone runs.
 *
 * Plain ES5 (the worklet's code is a string the audio thread runs).
 */
(function () {
  'use strict';

  var FRAME_MS = 10;
  var MAX_BUFFERED = 32768;   // bytes waiting in the WebSocket: past this, frames are dropped (no growing delay)

  var WORKLET = [
    'class IzatonMicTap extends AudioWorkletProcessor {',
    '  constructor(o) { super(); this.size = o.processorOptions.size; this.buf = new Int16Array(this.size); this.n = 0; this.peak = 0; }',
    '  process(inputs) {',
    '    var ch = inputs[0] && inputs[0][0];',
    '    if (!ch) return true;',
    '    for (var i = 0; i < ch.length; i++) {',
    '      var s = ch[i]; if (s > 1) s = 1; else if (s < -1) s = -1;',
    '      var a = s < 0 ? -s : s; if (a > this.peak) this.peak = a;',
    '      this.buf[this.n++] = s < 0 ? s * 32768 : s * 32767;',
    '      if (this.n === this.size) {',
    '        this.port.postMessage({ pcm: this.buf.buffer, peak: this.peak }, [this.buf.buffer]);',
    '        this.buf = new Int16Array(this.size); this.n = 0; this.peak = 0;',
    '      }',
    '    }',
    '    return true;',
    '  }',
    '}',
    'registerProcessor("izaton-mic-tap", IzatonMicTap);'
  ].join('\n');

  var host = null;      // { sendBinary, send, log, connected } from main.js
  var want = false;     // the PC wants the microphone on
  var running = false;  // capture is running
  var starting = false;
  var stream = null, ctx = null, source = null, node = null, sink = null;
  var rate = 48000, frameSize = 480, seq = 0;
  var label = '', error = '';
  var level = 0, sent = 0, dropped = 0, statsAt = 0, uiTick = 0;
  var badgeTimer = null;

  function $(id) { return document.getElementById(id); }
  function log(m) { if (host && host.log) host.log('mic: ' + m); }
  function errText(e) { return e ? (e.name || 'Error') + (e.message ? ': ' + e.message : '') : 'unknown error'; }

  /* ---------- on screen ---------- */
  function render() {
    var b = $('mic-badge'), t = $('mic-text'), bar = $('mic-level'), row = $('mic');
    var txt;
    if (running) txt = 'Mic on';
    else if (starting) txt = 'Mic starting…';
    else if (want && error) txt = 'Mic: ' + error;
    else txt = 'Mic off';
    if (row) {
      row.textContent = running ? 'On' + (label ? ' (' + shortLabel(label) + ')' : '') : starting ? 'Starting…' :
        (want && error) ? error : 'Off · turn on with the Mic tile or on the PC';
      row.className = 'v ' + (running ? 'ok' : (want && error) ? 'bad' : '');
    }
    if (t) t.textContent = txt;
    if (b) {
      b.className = 'mic-badge ' + (running ? 'on' : (want && error) ? 'err' : 'off') +
        (running || starting || (want && error) ? '' : ' hidden');
    }
    if (bar && !running) bar.style.width = '0%';
  }
  // "usb-Jieli_Technology_USB_Composite_Device_65A7... (usb audio)" -> "Jieli Technology USB Composite Device"
  function shortLabel(l) {
    var m = /^usb-([^ ]+?)(_[0-9A-F]{8,}[^ ]*)? /.exec(l || '');
    var s = m ? m[1].replace(/_/g, ' ') : String(l || '').replace(/ \(.*\)$/, '');
    return s.length > 40 ? s.slice(0, 40) + '…' : s;
  }
  // Shows "Mic off" for a moment after switching off, then hides the badge.
  function flashOff() {
    var b = $('mic-badge'), t = $('mic-text');
    if (!b || !t) return;
    t.textContent = 'Mic off'; b.className = 'mic-badge off';
    clearTimeout(badgeTimer);
    badgeTimer = setTimeout(function () { if (!running && !starting) b.className = 'mic-badge off hidden'; }, 3000);
  }
  function showLevel(peak) {
    // a meter that rises at once and falls slowly; a little log-like curve so speech fills it
    var v = Math.min(1, Math.sqrt(peak) * 1.1);
    level = v > level ? v : level * 0.85 + v * 0.15;
    if (++uiTick % 4) return;   // the bar updates 25 times a second
    var bar = $('mic-level');
    if (bar) { bar.style.width = Math.round(level * 100) + '%'; bar.className = 'mic-level' + (level > 0.95 ? ' hot' : ''); }
  }

  /* ---------- capture ---------- */
  // The headset's microphone, not the TV's own one: a USB device first, then anything but "builtin".
  function pickDevice(cb) {
    var md = navigator.mediaDevices;
    if (!md || !md.enumerateDevices) { cb(null); return; }
    md.enumerateDevices().then(function (list) {
      var ins = list.filter(function (d) { return d.kind === 'audioinput' && d.deviceId; });
      var pick = null, i;
      for (i = 0; i < ins.length && !pick; i++) if (/usb/i.test(ins[i].label)) pick = ins[i];
      for (i = 0; i < ins.length && !pick; i++) if (ins[i].label && !/builtin|built-in|default/i.test(ins[i].label)) pick = ins[i];
      cb(pick ? pick.deviceId : null, ins.length);
    }, function () { cb(null); });
  }

  function start() {
    if (running || starting) return;
    var md = navigator.mediaDevices;
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!md || !md.getUserMedia || !AC) { fail('this TV has no microphone access for apps'); return; }
    starting = true; error = ''; render();
    var t0 = Date.now();
    pickDevice(function (deviceId) {
      // the raw sound: Discord and games do their own echo cancelling, noise removal and volume
      var audio = { channelCount: 1, sampleRate: 48000, echoCancellation: false, noiseSuppression: false, autoGainControl: false };
      if (deviceId) audio.deviceId = { exact: deviceId };
      md.getUserMedia({ audio: audio, video: false }).then(function (s) {
        if (!want) { stopTracks(s); starting = false; render(); return; }
        stream = s;
        var track = s.getAudioTracks()[0];
        label = track ? track.label : '';
        try { ctx = new AC({ sampleRate: 48000, latencyHint: 'interactive' }); } catch (e) { ctx = new AC(); }
        rate = ctx.sampleRate || 48000;
        frameSize = Math.round(rate * FRAME_MS / 1000);
        source = ctx.createMediaStreamSource(s);
        connectTap(function (ok, how) {
          if (!ok) { fail('cannot process the sound (' + how + ')'); return; }
          starting = false; running = true; seq = 0; sent = 0; dropped = 0; statsAt = Date.now();
          if (ctx.resume) { try { ctx.resume(); } catch (e) {} }
          var st = track && track.getSettings ? track.getSettings() : {};
          log('on: "' + label + '" after ' + (Date.now() - t0) + ' ms, ' + rate + ' Hz, ' + FRAME_MS + ' ms frames (' +
              how + '), track ' + (st.sampleRate || '?') + ' Hz, echo/noise/agc ' +
              [st.echoCancellation, st.noiseSuppression, st.autoGainControl].join('/'));
          report();
          render();
        });
      }, function (e) {
        // the USB device may have gone: try once more with whatever the TV offers
        if (deviceId && e && (e.name === 'OverconstrainedError' || e.name === 'NotFoundError')) {
          delete audio.deviceId;
          md.getUserMedia({ audio: audio, video: false }).then(function (s) { stopTracks(s); starting = false; start(); },
            function (e2) { fail(errText(e2)); });
          return;
        }
        fail(e && e.name === 'NotFoundError' ? 'no microphone found. Plug the headset into the TV' : errText(e));
      });
    });
  }

  // AudioWorklet (its own audio thread), else the older ScriptProcessor.
  function connectTap(done) {
    var silent = ctx.createGain(); silent.gain.value = 0; silent.connect(ctx.destination); sink = silent;
    var useProcessor = function (why) {
      try {
        var size = 512;  // the smallest that works everywhere; frames are still cut to 10 ms
        var sp = ctx.createScriptProcessor(size, 1, 1);
        var acc = new Int16Array(frameSize), n = 0, peak = 0;
        sp.onaudioprocess = function (ev) {
          var ch = ev.inputBuffer.getChannelData(0);
          for (var i = 0; i < ch.length; i++) {
            var s = ch[i]; if (s > 1) s = 1; else if (s < -1) s = -1;
            var a = s < 0 ? -s : s; if (a > peak) peak = a;
            acc[n++] = s < 0 ? s * 32768 : s * 32767;
            if (n === frameSize) { frame(acc.buffer, peak); acc = new Int16Array(frameSize); n = 0; peak = 0; }
          }
        };
        source.connect(sp); sp.connect(silent); node = sp;
        done(true, 'ScriptProcessor' + (why ? ', ' + why : ''));
      } catch (e) { done(false, errText(e)); }
    };
    if (!ctx.audioWorklet || typeof AudioWorkletNode === 'undefined' || !window.Blob || !window.URL) { useProcessor(''); return; }
    var url;
    try { url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' })); } catch (e) { useProcessor('no Blob URL'); return; }
    ctx.audioWorklet.addModule(url).then(function () {
      try { URL.revokeObjectURL(url); } catch (e) {}
      if (!ctx) return;
      try {
        var w = new AudioWorkletNode(ctx, 'izaton-mic-tap', { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
          channelCount: 1, channelCountMode: 'explicit', processorOptions: { size: frameSize } });
        w.port.onmessage = function (ev) { frame(ev.data.pcm, ev.data.peak); };
        source.connect(w); w.connect(silent); node = w;
        done(true, 'AudioWorklet');
      } catch (e) { useProcessor('worklet ' + errText(e)); }
    }, function (e) { useProcessor('worklet ' + errText(e)); });
  }

  function frame(pcmBuffer, peak) {
    if (!running) return;
    showLevel(peak);
    var pcm = new Uint8Array(pcmBuffer);
    var f = new Uint8Array(8 + pcm.length);
    f[0] = 1; f[1] = 1;
    f[2] = seq & 255; f[3] = (seq >>> 8) & 255;
    f[4] = rate & 255; f[5] = (rate >>> 8) & 255; f[6] = (rate >>> 16) & 255; f[7] = (rate >>> 24) & 255;
    f.set(pcm, 8);
    seq = (seq + 1) & 65535;   // counts dropped frames too, so the PC hears the gap
    if (host && host.buffered() > MAX_BUFFERED) dropped++;
    else if (host && host.sendBinary(f)) sent++;
    else dropped++;
    var now = Date.now();
    if (now - statsAt >= 60000) {
      if (dropped) log(sent + ' frames sent, ' + dropped + ' dropped (slow network) in the last minute');
      statsAt = now; sent = 0; dropped = 0;
    }
  }

  function stopTracks(s) {
    try { s.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {}
  }

  function stop(why) {
    var was = running || starting;
    running = false; starting = false; level = 0;
    try { if (node) { node.disconnect(); if (node.port) node.port.onmessage = null; else node.onaudioprocess = null; } } catch (e) {}
    try { if (source) source.disconnect(); } catch (e) {}
    try { if (sink) sink.disconnect(); } catch (e) {}
    if (stream) stopTracks(stream);
    if (ctx) { try { ctx.close(); } catch (e) {} }
    node = null; source = null; sink = null; stream = null; ctx = null;
    if (was) { log('off' + (why ? ' (' + why + ')' : '')); report(); }
    render();
    if (was && !error) flashOff();
  }

  function fail(msg) {
    error = msg;
    log('cannot start: ' + msg);
    stop();
    error = msg;
    report();
    render();
  }

  // Tells the PC what the TV's microphone is doing, for its control panel.
  function report() {
    if (!host) return;
    host.send({ micst: running ? { on: 1, rate: rate, dev: shortLabel(label) } : { on: 0, err: want ? error : '' } });
  }

  window.IzatonMic = {
    init: function (h) { host = h; render(); },
    // The PC's wish ({"mic": 1|0}); sent on connect and when its switch changes.
    set: function (on) {
      on = !!on;
      if (on === want && (running || starting || !on)) { report(); return; }
      want = on;
      if (on) { error = ''; start(); } else { error = ''; stop('turned off'); }
    },
    // The Mic tile: asks the PC (which keeps the setting) to switch.
    toggle: function () {
      if (host && host.send({ micset: want ? 0 : 1 })) return;
      var b = $('mic-badge'), t = $('mic-text');
      if (b && t) { t.textContent = 'Mic: not connected to the PC'; b.className = 'mic-badge err'; }
      clearTimeout(badgeTimer);
      badgeTimer = setTimeout(render, 4000);
    },
    // The PC went away: stop sending, start again when it says so.
    disconnected: function () { if (want) { want = false; stop('PC disconnected'); } },
    // The app went to the background: the TV takes the microphone back.
    pause: function () { if (running || starting) stop('app hidden'); },
    resume: function () { if (want && !running && !starting) start(); },
    isOn: function () { return running; },
    wanted: function () { return want; }
  };
})();

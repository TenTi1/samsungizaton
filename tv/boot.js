/*
 * Izaton TV app loader: lets the PC update the TV app.
 *
 * A Samsung TV won't let a sideloaded app reinstall itself, so the installed package is a
 * shell around the app instead. This file picks which copy of the app runs:
 *
 *  - "pc":       the copy the paired PC sent last time, kept in localStorage. It came over
 *                the encrypted, authenticated link (securelink.js), so only the paired PC
 *                can put code here. main.js asks for it when the PC has a different version.
 *  - "embedded": the files inside the installed package (index.html, the scripts named in
 *                this tag's data-scripts, the stylesheet in data-styles).
 *
 * The page stays blank (#app.boot, see index.html) until the copy that runs is set up, so the
 * installed files never flash up before the PC's copy replaces them.
 *
 * A PC copy is kept only for the package it was installed on (data-version): after a new
 * Izaton.wgt is installed, its own files run until the PC sends another copy.
 *
 * If the PC's copy fails to start (a script error before main.js says it's up, or two
 * starts in a row that never got that far) it is thrown away and the embedded copy runs.
 *
 * Plain ES5. Keep this file small and stable: it's the one part an update can't replace.
 */
(function () {
  'use strict';

  var KEY = 'izaton.app';          // the PC's copy: JSON {f, v, h, html, styles, scripts}
  var TRIES = 'izaton.app.tries';  // starts of the PC's copy that haven't reported in yet
  var NOTE = 'izaton.app.note';    // why the last PC copy was dropped, shown once
  var MAX_TRIES = 2;

  var me = document.currentScript || (function () {
    var s = document.getElementsByTagName('script');
    return s[s.length - 1];
  })();
  var embeddedScripts = (me.getAttribute('data-scripts') || '').split(/\s+/).filter(Boolean);
  var packageVersion = me.getAttribute('data-version') || '';

  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function show() {
    var app = document.getElementById('app');
    if (app) app.className = '';
  }
  function set(k, v) { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, String(v)); return true; } catch (e) { return false; } }

  var boot = window.IzatonBoot = {
    mode: 'embedded',     // which copy is running
    version: '',          // the PC copy's version ('' for embedded: main.js knows its own)
    hash: '',             // the PC copy's hash ('' for embedded: worked out on request)
    note: get(NOTE) || '', // a message for the screen, e.g. why the PC copy was dropped
    started: false,
    embeddedScripts: embeddedScripts,

    // main.js calls this once it has set itself up.
    ok: function () {
      boot.started = true;
      set(TRIES, 0);
      show();
      if (boot.note) set(NOTE, null);
    },

    // Keeps a copy of the app from the PC and starts it. bundle: {v, h, html, styles, scripts}.
    install: function (bundle) {
      if (!valid(bundle)) return false;
      var b = { f: 1, base: packageVersion, v: bundle.v, h: bundle.h, html: bundle.html, styles: bundle.styles, scripts: bundle.scripts };
      if (!set(KEY, JSON.stringify(b))) return false;
      set(TRIES, 0);
      set(NOTE, null);
      return true;
    },

    // Forgets the PC's copy: the next start runs the files inside the package.
    reset: function (why) {
      set(KEY, null);
      set(TRIES, 0);
      set(NOTE, why || null);
    },

    reload: function () { try { location.reload(); } catch (e) {} }
  };

  function isPairs(list) {
    if (!list || typeof list.length !== 'number') return false;
    for (var i = 0; i < list.length; i++) {
      if (!list[i] || typeof list[i][0] !== 'string' || typeof list[i][1] !== 'string') return false;
    }
    return true;
  }
  function valid(b) {
    return !!b && typeof b.v === 'string' && typeof b.h === 'string' && typeof b.html === 'string' &&
      isPairs(b.styles) && isPairs(b.scripts) && b.scripts.length > 0;
  }

  function runPcCopy(b) {
    var app = document.getElementById('app');
    if (!app) return false;
    app.innerHTML = b.html;
    var head = document.head || document.getElementsByTagName('head')[0];
    var old = document.getElementById('app-style');
    if (old) old.parentNode.removeChild(old);
    var i, el;
    for (i = 0; i < b.styles.length; i++) {
      el = document.createElement('style');
      el.textContent = b.styles[i][1];
      head.appendChild(el);
    }
    boot.mode = 'pc'; boot.version = b.v; boot.hash = b.h;
    // An inline script runs as soon as it's added, and an error in it goes to window.onerror,
    // so after the last one boot.started tells whether main.js got through its setup.
    for (i = 0; i < b.scripts.length; i++) {
      el = document.createElement('script');
      el.text = b.scripts[i][1] + '\n//# sourceURL=' + b.scripts[i][0];
      document.body.appendChild(el);
    }
    return boot.started;
  }

  var stored = null;
  try { stored = JSON.parse(get(KEY) || 'null'); } catch (e) { stored = null; }
  if (stored && !valid(stored)) { boot.reset(); stored = null; }
  // A new Izaton.wgt was installed since this copy came from the PC: the new package wins.
  if (stored && packageVersion && stored.base !== packageVersion) { boot.reset(); stored = null; }

  if (stored) {
    var tries = parseInt(get(TRIES) || '0', 10) || 0;
    if (tries >= MAX_TRIES) {
      boot.reset('The version from the PC (' + stored.v + ') failed to start twice; using the installed one.');
      boot.note = get(NOTE);
    } else {
      set(TRIES, tries + 1);
      var started = false;
      try { started = runPcCopy(stored); } catch (e) { started = false; }
      if (!started) {
        boot.reset('The version from the PC (' + stored.v + ') failed to start; using the installed one.');
        boot.reload();
      }
      return;
    }
  }

  // The files inside the package. document.write keeps them in order and loads them now.
  for (var i = 0; i < embeddedScripts.length; i++) {
    document.write('<script src="' + embeddedScripts[i] + '"><\/script>');
  }
})();

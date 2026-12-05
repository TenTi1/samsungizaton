/*
 * Runs first. Keeps the last JS error in localStorage, so that when the copy of the app the
 * PC sent fails to start (boot.js then falls back to the installed files), the next start
 * can tell the PC log why. Plain ES5.
 */
(function () {
  'use strict';
  var KEY = 'izaton.lastError';
  var prev = window.onerror;
  window.onerror = function (msg, src, line, col, err) {
    try {
      var where = String(src || '').split('/').pop() + ':' + line + ':' + col;
      var stack = err && err.stack ? ' | ' + String(err.stack).replace(/\s+/g, ' ').slice(0, 400) : '';
      localStorage.setItem(KEY, new Date().toISOString() + ' ' + msg + ' (' + where + ')' + stack);
    } catch (e) {}
    return prev ? prev.apply(this, arguments) : false;
  };
})();

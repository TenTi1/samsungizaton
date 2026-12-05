/*
 * On-screen buttons for remotes without number or color keys: arrows move the
 * highlight, OK presses the highlighted button, and a mouse can click them.
 * Plain ES5.
 */
(function () {
  'use strict';

  function list(id) {
    var box = document.getElementById(id);
    return box ? box.getElementsByTagName('button') : [];
  }

  function index(id) {
    var b = list(id);
    for (var i = 0; i < b.length; i++) if (/(^| )focus( |$)/.test(b[i].className)) return i;
    return -1;
  }

  function select(id, i) {
    var b = list(id);
    if (!b.length) return;
    i = (i % b.length + b.length) % b.length;
    for (var j = 0; j < b.length; j++) {
      var cls = b[j].className.replace(/(^| )focus( |$)/g, ' ').replace(/^ +| +$/g, '');
      b[j].className = j === i ? (cls ? cls + ' focus' : 'focus') : cls;
    }
  }

  window.PadthruButtons = {
    // Highlight the first button, or keep the current one.
    reset: function (id) { if (index(id) < 0) select(id, 0); },
    move: function (id, delta) { var i = index(id); select(id, i < 0 ? 0 : i + delta); },
    // data-act of the highlighted button, or '' when none.
    current: function (id) { var i = index(id); return i < 0 ? '' : list(id)[i].getAttribute('data-act'); },
    // Calls act(name) when a button is clicked with a mouse.
    onClick: function (id, act) {
      var b = list(id);
      for (var i = 0; i < b.length; i++) {
        (function (btn, n) {
          btn.addEventListener('click', function (e) { select(id, n); act(btn.getAttribute('data-act')); e.stopPropagation(); });
        })(b[i], i);
      }
    }
  };
})();

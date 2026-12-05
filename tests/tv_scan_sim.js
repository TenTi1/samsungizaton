// Simulates the TV app in jsdom: the network search must find the PC at .109 and connect.
// Run: npm i jsdom@24 && node tests/tv_scan_sim.js tv
const { JSDOM } = require('jsdom'); const fs = require('fs'); const dir = process.argv[2];
let html = fs.readFileSync(dir + '/index.html', 'utf8').replace(/<script[^>]*src=[^>]*><\/script>/g, '');
const dom = new JSDOM(html, { runScripts: 'dangerously', pretendToBeVisual: true }); const w = dom.window;
const errs = []; w.addEventListener('error', e => errs.push(e.message));
w.XMLHttpRequest = function () { const x = this; this.open = (m, u) => { x.u = u; }; this.abort = () => {};
  this.send = () => setTimeout(() => { if (x.u.includes('192.168.1.109')) { x.responseText = '{"padthru":1}'; x.onload(); } else x.onerror(); }, 5); };
w.WebSocket = function (u) { const ws = this; this.readyState = 0; this.url = u;
  this.send = (d) => { const m = JSON.parse(d); if (m.hello) setTimeout(() => ws.onmessage({ data: '{"padthru":1,"name":"PC"}' }), 5); };
  this.close = () => {}; setTimeout(() => { if (u.includes('109')) { ws.readyState = 1; ws.onopen(); } else ws.onerror(); }, 5); };
w.tizen = { tvinputdevice: { registerKey() {} }, systeminfo: { getPropertyValue(p, ok) { ok({ connected: [], disconnected: [] }); }, getCapability: () => '10.0' },
  tvwindow: { addVideoResolutionChangeListener() {} }, application: { getCurrentApplication: () => ({ exit() {} }) } };
w.webapis = { network: { getIp: () => '192.168.1.107' }, appcommon: { setScreenSaver() {}, AppCommonScreenSaverState: {} } };
w.navigator.getGamepads = () => [];
for (const f of ['securelink.js', 'ui.js', 'probe.js', 'main.js']) { try { w.eval(fs.readFileSync(dir + '/' + f, 'utf8')); } catch (e) { errs.push(e.message); } }
setTimeout(() => { console.log('PC line:', w.document.getElementById('pc').textContent, '| errors:', errs, '| err el:', w.document.getElementById('err').textContent); process.exit(0); }, 3000);

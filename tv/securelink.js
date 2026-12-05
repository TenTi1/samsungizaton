/*
 * Padthru secure link: pairing and encryption for the TV <-> PC connection.
 *
 * The same scheme as pc/securelink.py (see that file for the design); the two must stay
 * byte-for-byte compatible. Plain ES5 with typed arrays, no BigInt and no WebCrypto, so it
 * runs on every Tizen version the app supports. The X25519 field arithmetic follows
 * TweetNaCl (public domain).
 */
var SecureLink = (function () {
  'use strict';

  /* ---------- bytes ---------- */
  function utf8(s) {
    var out = [], i, c;
    s = unescape(encodeURIComponent(s));
    for (i = 0; i < s.length; i++) { c = s.charCodeAt(i); out.push(c); }
    return new Uint8Array(out);
  }
  function fromUtf8(b) {
    var s = '', i;
    for (i = 0; i < b.length; i += 4096) s += String.fromCharCode.apply(null, b.subarray(i, i + 4096));
    return decodeURIComponent(escape(s));
  }
  function concat() {
    var n = 0, i, out, off = 0, parts = [];
    for (i = 0; i < arguments.length; i++) {
      var p = arguments[i];
      if (typeof p === 'string') p = utf8(p);
      parts.push(p); n += p.length;
    }
    out = new Uint8Array(n);
    for (i = 0; i < parts.length; i++) { out.set(parts[i], off); off += parts[i].length; }
    return out;
  }
  function toHex(b) {
    var s = '', i;
    for (i = 0; i < b.length; i++) s += (b[i] < 16 ? '0' : '') + b[i].toString(16);
    return s;
  }
  function fromHex(s, len) {
    if (typeof s !== 'string' || s.length !== 2 * len || !/^[0-9a-fA-F]*$/.test(s)) return null;
    var out = new Uint8Array(len), i;
    for (i = 0; i < len; i++) out[i] = parseInt(s.substr(2 * i, 2), 16);
    return out;
  }
  function equal(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    var d = 0, i;
    for (i = 0; i < a.length; i++) d |= a[i] ^ b[i];
    return d === 0;
  }
  var seeded = null;
  function random(n) {
    var out = new Uint8Array(n);
    var g = typeof window !== 'undefined' ? window : this || {};
    var c = g.crypto || g.msCrypto || (typeof crypto !== 'undefined' ? crypto : null);
    if (c && c.getRandomValues) { c.getRandomValues(out); return out; }
    // No crypto.getRandomValues (not seen on Tizen, but be safe): hash timing noise.
    if (!seeded) seeded = sha256(utf8(String(Math.random()) + Date.now() + navigator.userAgent));
    for (var i = 0; i < n; i += 32) {
      seeded = sha256(concat(seeded, utf8(String(Math.random()) + Date.now() + i)));
      out.set(seeded.subarray(0, Math.min(32, n - i)), i);
    }
    return out;
  }

  /* ---------- SHA-256 and HMAC ---------- */
  var K = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2];
  var H0 = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  var W = new Int32Array(64);

  function compress(h, m, off) {
    var i, t1, t2, a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
    for (i = 0; i < 16; i++) {
      var j = off + 4 * i;
      W[i] = (m[j] << 24) | (m[j + 1] << 16) | (m[j + 2] << 8) | m[j + 3];
    }
    for (i = 16; i < 64; i++) {
      var x = W[i - 15], y = W[i - 2];
      var s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
      var s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
      W[i] = (W[i - 16] + s0 + W[i - 7] + s1) | 0;
    }
    for (i = 0; i < 64; i++) {
      t1 = (hh + (((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7))) +
        ((e & f) ^ (~e & g)) + K[i] + W[i]) | 0;
      t2 = ((((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10))) +
        ((a & b) ^ (a & c) ^ (b & c))) | 0;
      hh = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
    }
    h[0] = (h[0] + a) | 0; h[1] = (h[1] + b) | 0; h[2] = (h[2] + c) | 0; h[3] = (h[3] + d) | 0;
    h[4] = (h[4] + e) | 0; h[5] = (h[5] + f) | 0; h[6] = (h[6] + g) | 0; h[7] = (h[7] + hh) | 0;
  }

  // Hash `data`, continuing from state `init` that already absorbed `doneBytes` bytes (64 or 0).
  function hashFrom(init, doneBytes, data) {
    var h = new Int32Array(init), n = data.length, full = n - (n % 64), i;
    for (i = 0; i < full; i += 64) compress(h, data, i);
    var tailLen = (n % 64) < 56 ? 64 : 128, tail = new Uint8Array(tailLen);
    tail.set(data.subarray(full));
    tail[n - full] = 0x80;
    var bits = (n + doneBytes) * 8;
    tail[tailLen - 4] = (bits >>> 24) & 255; tail[tailLen - 3] = (bits >>> 16) & 255;
    tail[tailLen - 2] = (bits >>> 8) & 255; tail[tailLen - 1] = bits & 255;
    tail[tailLen - 5] = Math.floor(bits / 4294967296) & 255;
    for (i = 0; i < tailLen; i += 64) compress(h, tail, i);
    var out = new Uint8Array(32);
    for (i = 0; i < 8; i++) {
      out[4 * i] = h[i] >>> 24; out[4 * i + 1] = (h[i] >>> 16) & 255; out[4 * i + 2] = (h[i] >>> 8) & 255; out[4 * i + 3] = h[i] & 255;
    }
    return out;
  }
  function sha256(data) { return hashFrom(H0, 0, data); }

  // HMAC-SHA256 with the key's padded blocks hashed once, so each message costs ~2 compressions more.
  function HmacKey(key) {
    if (key.length > 64) key = sha256(key);
    var ip = new Uint8Array(64), op = new Uint8Array(64), i;
    for (i = 0; i < 64; i++) { ip[i] = (key[i] || 0) ^ 0x36; op[i] = (key[i] || 0) ^ 0x5c; }
    this.inner = new Int32Array(H0); compress(this.inner, ip, 0);
    this.outer = new Int32Array(H0); compress(this.outer, op, 0);
  }
  HmacKey.prototype.digest = function (data) {
    return hashFrom(this.outer, 64, hashFrom(this.inner, 64, data));
  };
  function mac(key) {
    return new HmacKey(key).digest(concat.apply(null, Array.prototype.slice.call(arguments, 1)));
  }
  function kdf(key, label) {
    var parts = [key, 'padthru1 ' + label, new Uint8Array(1)].concat(Array.prototype.slice.call(arguments, 2));
    return mac.apply(null, parts);
  }

  /* ---------- GF(2^255-19), TweetNaCl style: 16 limbs of 16 bits ---------- */
  function gf(init) { var r = new Float64Array(16); if (init) for (var i = 0; i < init.length; i++) r[i] = init[i]; return r; }
  var gf0 = gf(), gf1 = gf([1]), _121665 = gf([0xdb41, 1]), ellA = gf([486662 & 0xffff, 486662 >>> 16]);

  function car(o) {
    var i, v, c = 1;
    for (i = 0; i < 16; i++) { v = o[i] + c + 65535; c = Math.floor(v / 65536); o[i] = v - c * 65536; }
    o[0] += c - 1 + 37 * (c - 1);
  }
  function sel(p, q, b) {
    var t, c = ~(b - 1);
    for (var i = 0; i < 16; i++) { t = c & (p[i] ^ q[i]); p[i] ^= t; q[i] ^= t; }
  }
  function pack(o, n) {
    var i, j, b, m = gf(), t = gf();
    for (i = 0; i < 16; i++) t[i] = n[i];
    car(t); car(t); car(t);
    for (j = 0; j < 2; j++) {
      m[0] = t[0] - 0xffed;
      for (i = 1; i < 15; i++) { m[i] = t[i] - 0xffff - ((m[i - 1] >> 16) & 1); m[i - 1] &= 0xffff; }
      m[15] = t[15] - 0x7fff - ((m[14] >> 16) & 1);
      b = (m[15] >> 16) & 1;
      m[14] &= 0xffff;
      sel(t, m, 1 - b);
    }
    for (i = 0; i < 16; i++) { o[2 * i] = t[i] & 0xff; o[2 * i + 1] = t[i] >> 8; }
  }
  function unpack(o, n) {
    for (var i = 0; i < 16; i++) o[i] = n[2 * i] + (n[2 * i + 1] << 8);
    o[15] &= 0x7fff;
  }
  function add(o, a, b) { for (var i = 0; i < 16; i++) o[i] = a[i] + b[i]; }
  function sub(o, a, b) { for (var i = 0; i < 16; i++) o[i] = a[i] - b[i]; }
  function mul(o, a, b) {
    var i, j, t = new Float64Array(31);
    for (i = 0; i < 16; i++) for (j = 0; j < 16; j++) t[i + j] += a[i] * b[j];
    for (i = 0; i < 15; i++) t[i] += 38 * t[i + 16];
    for (i = 0; i < 16; i++) o[i] = t[i];
    car(o); car(o);
  }
  function sqr(o, a) { mul(o, a, a); }
  function inv(o, i) {
    var c = gf(), a;
    for (a = 0; a < 16; a++) c[a] = i[a];
    for (a = 253; a >= 0; a--) { sqr(c, c); if (a !== 2 && a !== 4) mul(c, c, i); }
    for (a = 0; a < 16; a++) o[a] = c[a];
  }
  function pow2523(o, i) { // i^(2^252 - 3)
    var c = gf(), a;
    for (a = 0; a < 16; a++) c[a] = i[a];
    for (a = 250; a >= 0; a--) { sqr(c, c); if (a !== 1) mul(c, c, i); }
    for (a = 0; a < 16; a++) o[a] = c[a];
  }
  function packed(a) { var o = new Uint8Array(32); pack(o, a); return o; }

  function x25519(n, p) {
    var z = new Uint8Array(32), x = new Float64Array(80), r, i;
    var a = gf(), b = gf(), c = gf(), d = gf(), e = gf(), f = gf();
    for (i = 0; i < 31; i++) z[i] = n[i];
    z[31] = (n[31] & 127) | 64;
    z[0] &= 248;
    unpack(x, p);
    for (i = 0; i < 16; i++) { b[i] = x[i]; d[i] = a[i] = c[i] = 0; }
    a[0] = d[0] = 1;
    for (i = 254; i >= 0; --i) {
      r = (z[i >>> 3] >>> (i & 7)) & 1;
      sel(a, b, r); sel(c, d, r);
      add(e, a, c); sub(a, a, c); add(c, b, d); sub(b, b, d);
      sqr(d, e); sqr(f, a); mul(a, c, a); mul(c, b, e);
      add(e, a, c); sub(a, a, c); sqr(b, a); sub(c, d, f);
      mul(a, c, _121665); add(a, a, d); mul(c, c, a); mul(a, d, f);
      mul(d, b, x); sqr(b, e);
      sel(a, b, r); sel(c, d, r);
    }
    inv(c, c); mul(a, a, c);
    return packed(a);
  }

  // Elligator 2 for Curve25519 (RFC 9380, Z = 2): 32 bytes -> a point's u-coordinate.
  function elligator2(rBytes) {
    var r = gf(), tv1 = gf(), x1 = gf(), gx1 = gf(), t = gf(), x = gf(), i;
    unpack(r, rBytes);
    sqr(tv1, r); add(tv1, tv1, tv1);                      // 2 r^2
    var minusOne = gf(); sub(minusOne, gf0, gf1);
    if (equal(packed(tv1), packed(minusOne))) tv1 = gf();
    add(t, gf1, tv1); inv(t, t);                           // 1 / (1 + 2 r^2)   (0 stays 0)
    var negA = gf(); sub(negA, gf0, ellA);
    mul(x1, negA, t);                                      // x1 = -A / (1 + 2 r^2)
    sqr(t, x1); mul(gx1, t, x1);                           // x1^3
    var ax2 = gf(); mul(ax2, ellA, t); add(gx1, gx1, ax2); add(gx1, gx1, x1);
    // Legendre symbol: gx1^((p-1)/2) = (gx1^(2^252-3))^4 * gx1^2
    var l = gf(); pow2523(l, gx1); sqr(l, l); sqr(l, l); sqr(t, gx1); mul(l, l, t);
    var pl = packed(l), isSquare = equal(pl, packed(gf1)) || equal(pl, packed(gf0));
    if (isSquare) { for (i = 0; i < 16; i++) x[i] = x1[i]; }
    else { sub(x, gf0, x1); sub(x, x, ellA); }
    return packed(x);
  }

  function pinBasePoint(pin, sid, tvId, pcId) {
    return elligator2(sha256(concat('padthru1 pair', new Uint8Array(1), sid, tvId, pcId, String(pin))));
  }

  /* ---------- pairing ---------- */
  function PinExchange(pin, sid, tvId, pcId, secret) {
    this.sid = sid; this.tvId = tvId; this.pcId = pcId;
    this.secret = secret || random(32);  // `secret` only in tests
    this.pub = x25519(this.secret, pinBasePoint(pin, sid, tvId, pcId));
  }
  // The TV side: {confirmTv, confirmPc, pairingKey}, or null for a bad public value.
  PinExchange.prototype.finish = function (other) {
    if (!other || other.length !== 32) return null;
    var shared = x25519(this.secret, other);
    if (equal(shared, new Uint8Array(32))) return null;
    var master = kdf(shared, 'pake', this.sid, this.tvId, this.pcId, this.pub, other);
    return { confirmTv: kdf(master, 'confirm tv'), confirmPc: kdf(master, 'confirm pc'), pairingKey: kdf(master, 'pairing key') };
  };

  /* ---------- sessions ---------- */
  function sessionBase(pairingKey, sid) { return kdf(pairingKey, 'session', sid); }
  function proof(base, who) { return kdf(base, 'auth ' + who); }

  function Channel(base) { // the TV's end
    this.txEnc = new HmacKey(kdf(base, 't2p enc')); this.txMac = new HmacKey(kdf(base, 't2p mac'));
    this.rxEnc = new HmacKey(kdf(base, 'p2t enc')); this.rxMac = new HmacKey(kdf(base, 'p2t mac'));
    this.txCtr = 0; this.rxCtr = 0;
  }
  function ctrBytes(n) {
    var b = new Uint8Array(8), hi = Math.floor(n / 4294967296), lo = n >>> 0;
    b[0] = hi >>> 24; b[1] = (hi >>> 16) & 255; b[2] = (hi >>> 8) & 255; b[3] = hi & 255;
    b[4] = lo >>> 24; b[5] = (lo >>> 16) & 255; b[6] = (lo >>> 8) & 255; b[7] = lo & 255;
    return b;
  }
  function xorStream(key, ctr8, data, out) {
    var block = new Uint8Array(12), j, k, s;
    block.set(ctr8);
    for (j = 0; j * 32 < data.length; j++) {
      block[8] = j >>> 24; block[9] = (j >>> 16) & 255; block[10] = (j >>> 8) & 255; block[11] = j & 255;
      s = key.digest(block);
      for (k = 0; k < 32 && j * 32 + k < data.length; k++) out[j * 32 + k] = data[j * 32 + k] ^ s[k];
    }
  }
  // text -> ArrayBuffer frame
  Channel.prototype.seal = function (text) { return this.sealBytes(utf8(text)); };
  // Uint8Array -> ArrayBuffer frame (binary messages, e.g. microphone sound)
  Channel.prototype.sealBytes = function (pt) {
    var frame = new Uint8Array(8 + pt.length + 16);
    this.txCtr++;
    var ctr8 = ctrBytes(this.txCtr);
    frame.set(ctr8);
    xorStream(this.txEnc, ctr8, pt, frame.subarray(8, 8 + pt.length));
    frame.set(this.txMac.digest(frame.subarray(0, 8 + pt.length)).subarray(0, 16), 8 + pt.length);
    return frame.buffer;
  };
  // ArrayBuffer frame -> text, or null for a forged, damaged or replayed frame
  Channel.prototype.open = function (buf) {
    var f = new Uint8Array(buf);
    if (f.length < 24) return null;
    var body = f.subarray(0, f.length - 16);
    if (!equal(this.rxMac.digest(body).subarray(0, 16), f.subarray(f.length - 16))) return null;
    var ctr = 0, i;
    for (i = 0; i < 8; i++) ctr = ctr * 256 + f[i];
    if (ctr <= this.rxCtr) return null;
    this.rxCtr = ctr;
    var pt = new Uint8Array(body.length - 8);
    xorStream(this.rxEnc, f.subarray(0, 8), body.subarray(8), pt);
    return fromUtf8(pt);
  };

  return {
    NONCE_LEN: 16, ID_LEN: 16, PIN_DIGITS: 6,
    random: random, toHex: toHex, fromHex: fromHex, equal: equal, utf8: utf8,
    sha256: sha256, mac: mac, kdf: kdf, x25519: x25519, elligator2: elligator2,
    PinExchange: PinExchange, sessionBase: sessionBase, proof: proof, Channel: Channel
  };
})();
if (typeof module !== 'undefined') module.exports = SecureLink;

"""Pairing and encryption for the TV <-> PC link. Pure Python, standard library only.

Pairing (once per TV): the PC shows a 6-digit code, the user types it on the TV. The two
sides then run a PIN-based key exchange (CPace-style PAKE: the PIN picks the X25519 base
point through Elligator 2, each side multiplies it by a random secret). Someone listening
on the network learns nothing about the PIN or the key, and someone pretending to be the
TV or the PC gets exactly one guess at the code per attempt. Both sides end up with a
32-byte pairing key, kept on the TV (localStorage) and on the PC (paired.json).

Every connection after that: both sides send a random nonce, prove they hold the pairing
key, and derive fresh session keys from it. Every message is then a binary WebSocket
frame:

    counter (8 bytes, big endian) | ciphertext | tag (16 bytes)

encrypted with HMAC-SHA256 in counter mode and authenticated with HMAC-SHA256
(encrypt-then-MAC), with separate keys per direction. Counters only go up, so replayed or
reordered frames are dropped. HMAC-SHA256 is used for everything because Python's
standard library runs it in C (a controller message costs a few microseconds) and the
TV's ES5 JavaScript can do it without big-integer support. tv/securelink.js is the same
code for the TV and must stay byte-for-byte compatible with this file.
"""
import hashlib
import hmac
import os

VERSION = 1
NONCE_LEN = 16
ID_LEN = 16
KEY_LEN = 32
TAG_LEN = 16
PIN_DIGITS = 6

# ---------------------------------------------------------------- hashing


def mac(key, *parts):
    """HMAC-SHA256 over the concatenated parts (str parts are UTF-8)."""
    return hmac.digest(key, b"".join(p.encode() if isinstance(p, str) else p for p in parts), "sha256")


def kdf(key, label, *parts):
    """A 32-byte key or tag for one purpose: HMAC(key, "padthru1 " + label + 0x00 + parts)."""
    return mac(key, "padthru1 " + label, b"\x00", *parts)


# ---------------------------------------------------------------- X25519 (RFC 7748)

P = 2 ** 255 - 19
A24 = 121665


def _decode_u(b):
    return int.from_bytes(b, "little") & ((1 << 255) - 1)


def _encode_u(u):
    return (u % P).to_bytes(32, "little")


def _clamp(k):
    k = bytearray(k)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return int.from_bytes(k, "little")


def x25519(scalar, u_bytes):
    k = _clamp(scalar)
    x1 = _decode_u(u_bytes)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in reversed(range(255)):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        a = (x2 + z2) % P
        aa = a * a % P
        b = (x2 - z2) % P
        bb = b * b % P
        e = (aa - bb) % P
        c = (x3 + z3) % P
        d = (x3 - z3) % P
        da = d * a % P
        cb = c * b % P
        x3 = (da + cb) ** 2 % P
        z3 = x1 * (da - cb) ** 2 % P
        x2 = aa * bb % P
        z2 = e * (aa + A24 * e) % P
    if swap:
        x2, z2 = x3, z3
    return _encode_u(x2 * pow(z2, P - 2, P))


# ---------------------------------------------------------------- Elligator 2 (RFC 9380, curve25519, Z = 2)

def elligator2(r_bytes):
    """Maps 32 bytes (top bit ignored) to a Curve25519 u-coordinate."""
    r = _decode_u(r_bytes)
    tv1 = 2 * r * r % P
    if tv1 == P - 1:
        tv1 = 0
    x1 = (-486662 * pow(1 + tv1, P - 2, P)) % P
    gx1 = (x1 * x1 * x1 + 486662 * x1 * x1 + x1) % P
    square = pow(gx1, (P - 1) // 2, P) in (0, 1)
    return _encode_u(x1 if square else (-x1 - 486662) % P)


def pin_base_point(pin, sid, tv_id, pc_id):
    return elligator2(hashlib.sha256(b"".join(["padthru1 pair\x00".encode(), sid, tv_id, pc_id,
                                               str(pin).encode()])).digest())


def random_pin():
    return "%06d" % (int.from_bytes(os.urandom(8), "big") % 10 ** PIN_DIGITS)


class PinExchange:
    """One side of a pairing run. Both sides: send .public, then .finish(other_public)."""

    def __init__(self, pin, sid, tv_id, pc_id, secret=None):
        self.sid, self.tv_id, self.pc_id = sid, tv_id, pc_id
        self.secret = secret or os.urandom(32)  # `secret` only in tests
        self.public = x25519(self.secret, pin_base_point(pin, sid, tv_id, pc_id))

    def finish(self, other, i_am_tv):
        """Returns (confirm_tv, confirm_pc, pairing_key); raises ValueError on a bad point."""
        if not isinstance(other, bytes) or len(other) != 32:
            raise ValueError("bad public value")
        shared = x25519(self.secret, other)
        if shared == bytes(32):
            raise ValueError("low-order point")
        y_tv, y_pc = (self.public, other) if i_am_tv else (other, self.public)
        master = kdf(shared, "pake", self.sid, self.tv_id, self.pc_id, y_tv, y_pc)
        return kdf(master, "confirm tv"), kdf(master, "confirm pc"), kdf(master, "pairing key")


# ---------------------------------------------------------------- sessions

def session_base(pairing_key, sid):
    return kdf(pairing_key, "session", sid)


def proof(base, who):
    """Shows the other side we hold the pairing key: who is "tv" or "pc"."""
    return kdf(base, "auth " + who)


class Channel:
    """Encrypts what we send and decrypts what we receive on one connection."""

    def __init__(self, base, i_am_tv):
        mine, theirs = ("t2p", "p2t") if i_am_tv else ("p2t", "t2p")
        self.tx_enc, self.tx_mac = kdf(base, mine + " enc"), kdf(base, mine + " mac")
        self.rx_enc, self.rx_mac = kdf(base, theirs + " enc"), kdf(base, theirs + " mac")
        self.tx_ctr = 0
        self.rx_ctr = 0

    @staticmethod
    def _xor(key, ctr8, data):
        n = len(data)
        stream = b"".join(hmac.digest(key, ctr8 + j.to_bytes(4, "big"), "sha256") for j in range((n + 31) // 32))
        return (int.from_bytes(data, "big") ^ int.from_bytes(stream[:n], "big")).to_bytes(n, "big")

    def seal(self, plaintext):
        if isinstance(plaintext, str):
            plaintext = plaintext.encode()
        self.tx_ctr += 1
        ctr8 = self.tx_ctr.to_bytes(8, "big")
        ct = self._xor(self.tx_enc, ctr8, plaintext)
        return ctr8 + ct + hmac.digest(self.tx_mac, ctr8 + ct, "sha256")[:TAG_LEN]

    def open(self, frame):
        """Plaintext bytes, or None for a forged, damaged or replayed frame."""
        if not isinstance(frame, (bytes, bytearray)) or len(frame) < 8 + TAG_LEN:
            return None
        frame = bytes(frame)
        ctr8, ct, tag = frame[:8], frame[8:-TAG_LEN], frame[-TAG_LEN:]
        if not hmac.compare_digest(hmac.digest(self.rx_mac, ctr8 + ct, "sha256")[:TAG_LEN], tag):
            return None
        ctr = int.from_bytes(ctr8, "big")
        if ctr <= self.rx_ctr:
            return None
        self.rx_ctr = ctr
        return self._xor(self.rx_enc, ctr8, ct)


def unhex(value, length):
    """bytes from a hex string of exactly `length` bytes, else None."""
    if not isinstance(value, str) or len(value) != 2 * length:
        return None
    try:
        return bytes.fromhex(value)
    except ValueError:
        return None

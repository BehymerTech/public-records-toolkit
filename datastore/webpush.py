"""Web Push: the encrypted messages a browser's push service delivers to a phone or computer (RFC 8291 encryption, RFC 8292 VAPID signature).

Needs the `cryptography` package (see requirements.txt); everything else in the toolkit runs without it, and available() says so.
The push services (Apple, Google, Mozilla, Microsoft) carry the message but cannot read it. Messages are only ever sent to those services: a
subscription naming any other address is refused, so a signed-in browser cannot make this server call an address of its choosing."""
import base64, json, os, struct, time, urllib.error, urllib.request
from urllib.parse import urlparse

HOSTS = ("fcm.googleapis.com", "web.push.apple.com", "updates.push.services.mozilla.com")
HOST_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
CONTACT = "mailto:push@example.com"                     # the signature must name a contact; the toolkit never sends a real address
TTL = 24 * 3600
MAX_PAYLOAD = 3000

def available():
    """'' when push can be sent from this machine, else what is missing."""
    try:
        import cryptography.hazmat.primitives.asymmetric.ec      # noqa: F401
        return ""
    except ImportError:
        return "the Python package 'cryptography' is not installed on the server (pip install cryptography, or apt install python3-cryptography)"

def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def unb64(s):
    s = str(s or "")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def endpoint_ok(url):
    try:
        u = urlparse(str(url or "")); port = u.port
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and port in (None, 443) and not u.username and len(url) < 2000 and (host in HOSTS or host.endswith(HOST_SUFFIXES))

def new_key():
    """A new VAPID key pair as (private, public), base64url. The browser is given the public half when it subscribes."""
    from cryptography.hazmat.primitives.asymmetric import ec
    k = ec.generate_private_key(ec.SECP256R1())
    return b64(k.private_numbers().private_value.to_bytes(32, "big")), b64(_point(k.public_key()))

def _point(pub):
    from cryptography.hazmat.primitives import serialization as s
    return pub.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint)

def _private(raw):
    from cryptography.hazmat.primitives.asymmetric import ec
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())

def _hkdf(salt, ikm, info, n):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt, info=info).derive(ikm)

def check_keys(p256dh, auth):
    """Raises ValueError unless the two keys of a subscription are usable."""
    from cryptography.hazmat.primitives.asymmetric import ec
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh))
        if len(unb64(auth)) != 16:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("the browser's push keys are not usable")

def encrypt(plaintext, p256dh, auth, _salt=None, _key=None):
    """The aes128gcm body for one device (RFC 8291). `_salt` and `_key` are fixed only by the test against the RFC's own example."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(plaintext) > MAX_PAYLOAD:
        raise ValueError("the message is too long for a push")
    ua = unb64(p256dh)
    mine = _private(_key) if _key else ec.generate_private_key(ec.SECP256R1())
    pub, salt = _point(mine.public_key()), _salt or os.urandom(16)
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua))
    ikm = _hkdf(unb64(auth), shared, b"WebPush: info\0" + ua + pub, 32)
    key, nonce = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16), _hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12)
    return salt + struct.pack("!IB", 4096, len(pub)) + pub + AESGCM(key).encrypt(nonce, plaintext + b"\x02", None)

def vapid(endpoint, private, public, now=None):
    """The Authorization header proving the message comes from the server the browser subscribed to (ES256)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urlparse(endpoint)
    head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = b64(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(now or time.time()) + 12 * 3600, "sub": CONTACT}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(_private(unb64(private)).sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={head}.{claims}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={public}"

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None

def send(sub, message, private, public, opener=None):
    """Send `message` (a dict) to one device. Returns (status, error): status 'sent', 'gone' (the device unsubscribed: forget it) or 'failed'."""
    if not endpoint_ok(sub["endpoint"]):
        return "gone", "not an address of a known push service"
    try:
        body = encrypt(json.dumps(message).encode(), sub["p256dh"], sub["auth"])
        req = urllib.request.Request(sub["endpoint"], data=body, method="POST", headers={
            "Authorization": vapid(sub["endpoint"], private, public), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "TTL": str(TTL), "Urgency": "normal"})
        (opener or urllib.request.build_opener(_NoRedirect).open)(req, timeout=15).close()
        return "sent", ""
    except urllib.error.HTTPError as e:
        why = e.read(300).decode("utf-8", "replace").strip() if e.fp else ""
        return ("gone" if e.code in (404, 410) else "failed"), f"the push service answered {e.code}" + (f": {why[:200]}" if why else "")
    except (OSError, ValueError) as e:
        return "failed", f"{type(e).__name__}: {e}"[:200]

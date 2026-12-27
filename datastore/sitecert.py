"""The site's own address and certificate: which names the web server answers to, and the HTTPS certificate for them. Needed for the installable app and for push
(browsers allow both only over trusted HTTPS). Two ways:

  own     the toolkit makes a small certificate authority and signs a certificate for the chosen names. For names that exist only on a home or office network
          (a one-word name, or one ending in .local, .home.arpa, .lan, ...), which no public authority (Let's Encrypt, certbot) can certify. Each device must
          be told once to trust the authority. It is limited, in the certificate itself, to exactly these names: even if its key were stolen it could not be used
          to imitate any other site. Changing the names therefore makes a new authority, which the devices must trust again.
  files   a certificate and key made elsewhere, such as certbot's for a real domain you own; read again when the files change.

Settings: <case>/config/state/site.json. Keys: outside the case folder (default ~/.local/share/public-records-toolkit/tls/<case>, or PRT_TLS_HOME)."""
import datetime as dt, hashlib, ipaddress, json, os, re, socket, ssl
from pathlib import Path

DEFAULTS = {"names": [], "https": False, "mode": "own", "port": 8443, "cert": "", "key": "", "redirect": False}
LOCAL_SUFFIXES = (".local", ".home.arpa", ".internal", ".lan", ".home", ".test", ".localhost")
LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")
LEAF_DAYS, CA_DAYS, RENEW_DAYS = 397, 3650, 30

def available():
    from . import webpush
    return webpush.available()

def settings_path(case):
    return Path(case) / "config" / "state" / "site.json"

def settings(case):
    s = dict(DEFAULTS)
    try:
        s.update({k: v for k, v in json.loads(settings_path(case).read_text()).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return s

def home(case):
    base = os.environ.get("PRT_TLS_HOME")
    c = Path(case).resolve()
    return Path(base) if base else Path.home() / ".local" / "share" / "public-records-toolkit" / "tls" / f"{c.name}-{hashlib.sha256(str(c).encode()).hexdigest()[:8]}"

def is_local(name):
    return "." not in name or name.endswith(LOCAL_SUFFIXES)

def clean_names(names):
    out = []
    for n in names or []:
        n = str(n or "").strip().lower().rstrip(".")
        if not n:
            continue
        if re.match(r"https?:", n) or "/" in n or ":" in n:
            raise ValueError(f"{n}: give the name only, without http:// or a port")
        if len(n) > 253 or not all(LABEL.fullmatch(x) for x in n.split(".")) or re.fullmatch(r"[\d.]+", n):
            raise ValueError(f"{n}: not a usable name (letters, digits, hyphens and dots)")
        if n not in out:
            out.append(n)
    if len(out) > 8:
        raise ValueError("at most 8 names")
    return out

def check(s):
    """The settings checked, or ValueError saying what is wrong."""
    out = {**DEFAULTS, **{k: v for k, v in (s or {}).items() if k in DEFAULTS}}
    out["names"] = clean_names(out["names"])
    out["https"], out["redirect"] = out["https"] is True, out["redirect"] is True
    if out["mode"] not in ("own", "files"):
        raise ValueError("choose the toolkit's own certificate or certificate files")
    if isinstance(out["port"], bool) or not isinstance(out["port"], int) or not (out["port"] == 443 or 1024 <= out["port"] <= 65535):
        raise ValueError("the HTTPS port is 443 or a number from 1024 to 65535")
    if out["https"]:
        why = available()
        if why:
            raise ValueError(why)
        if not out["names"]:
            raise ValueError("HTTPS needs at least one name")
        if out["mode"] == "own":
            public = [n for n in out["names"] if not is_local(n)]
            if public:
                raise ValueError(f"{', '.join(public)}: the toolkit's own certificate is only for local names (one word, or ending in {', '.join(LOCAL_SUFFIXES[:4])}). For a real domain, get a certificate with certbot and choose certificate files")
        else:
            check_files(out["cert"], out["key"], out["names"])
    return out

def save(case, s):
    s = check(s)
    p = settings_path(case); p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp"); tmp.write_text(json.dumps(s, indent=1)); tmp.replace(p)
    return s

def advice(name):
    """What a person should know about a name before using it ('' when nothing)."""
    if name.endswith(".local") and name.count(".") > 1:
        return (f"Names ending in .local are looked up device to device, and only the one-part form ({socket.gethostname().split('.')[0].lower()}.local for this machine) works by itself. "
                "This name would need an entry in your router's DNS, and iPhones may still not find it.")
    if not is_local(name):
        return "A real domain: it needs a DNS entry pointing at this machine and a certificate from certbot (the DNS method works without opening your network)."
    return ""

def lookup(name):
    """'this machine', 'another machine' or 'not found', as seen from the server (a phone may see it differently)."""
    try:
        found = socket.getaddrinfo(name, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return "not found"
    for fam, kind, proto, _, addr in found:
        try:
            with socket.socket(fam, kind) as s:
                s.bind((addr[0], 0, *addr[2:]))
                return "this machine"
        except OSError:
            continue
    return "another machine"

# ---- certificates ----
def _write(p, data, mode):
    tmp = p.with_name(p.name + ".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as f:
        f.write(data)
    tmp.replace(p)

def _load(p):
    from cryptography import x509
    return x509.load_pem_x509_certificate(p.read_bytes())

def names_in(cert):
    from cryptography import x509
    try:
        return cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        return []

def covers(cert_names, name):
    return any(n.lower() == name or (n.startswith("*.") and "." in name and name.split(".", 1)[1] == n[2:].lower()) for n in cert_names)

def _pem(key):
    from cryptography.hazmat.primitives import serialization as s
    return key.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption())

def _ca(folder, names):
    """The authority for exactly these names: the one on disk, or a new one when there is none, it is for other names, or it is about to end."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    kp, cp = folder / "ca.key", folder / "ca.crt"
    now = dt.datetime.now(dt.timezone.utc)
    if kp.exists() and cp.exists():
        cert = _load(cp)
        allowed = {g.value for g in cert.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees if isinstance(g, x509.DNSName)}
        if allowed == set(names) and cert.not_valid_after_utc - now > dt.timedelta(days=LEAF_DAYS + 1):
            return serialization.load_pem_private_key(kp.read_bytes(), None), cert
    key = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, f"Public Records Toolkit ({names[0]})"[:64])])
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=CA_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
            # only these names, and no address but this machine's own: the authority is useless for imitating anything else
            .add_extension(x509.NameConstraints([x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_network("127.0.0.1/32"))], None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    _write(kp, _pem(key), 0o600); _write(cp, cert.public_bytes(serialization.Encoding.PEM), 0o644)
    return key, cert

def ensure_own(case, names):
    """(certificate file, key file) for these names, made or renewed when needed (a month before it ends)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    folder = home(case); folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    cakey, ca = _ca(folder, names)
    cp, kp = folder / "site.crt", folder / "site.key"
    now = dt.datetime.now(dt.timezone.utc)
    if cp.exists() and kp.exists():
        c = _load(cp)
        try:
            c.verify_directly_issued_by(ca)
            if set(names_in(c)) == set(names) and c.not_valid_after_utc - now > dt.timedelta(days=RENEW_DAYS):
                return cp, kp
        except Exception:                                 # signed by an earlier authority
            pass
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, names[0][:64])])).issuer_name(ca.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=LEAF_DAYS - 1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cakey.public_key()), critical=False)
            .sign(cakey, hashes.SHA256()))
    _write(kp, _pem(key), 0o600); _write(cp, cert.public_bytes(serialization.Encoding.PEM), 0o644)
    return cp, kp

def check_files(cert, key, names):
    """Raises ValueError unless the two files are a matching, current certificate and key that cover the names."""
    try:
        c = _load(Path(cert or "/nonexistent"))
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key)
    except PermissionError:
        raise ValueError("the server is not allowed to read those files. Certbot keeps them for root only: copy them for this server with a deploy hook (see the help page)")
    except (OSError, ValueError):                         # ssl.SSLError is an OSError
        raise ValueError("those two files are not a readable certificate and its matching key (give full paths; with certbot: fullchain.pem and privkey.pem)")
    if c.not_valid_after_utc < dt.datetime.now(dt.timezone.utc):
        raise ValueError(f"that certificate ended on {c.not_valid_after_utc:%Y-%m-%d}")
    missing = [n for n in names if not covers(names_in(c), n)]
    if missing:
        raise ValueError(f"that certificate does not cover {', '.join(missing)} (it is for {', '.join(names_in(c)) or 'no names'})")

def current(case, s=None):
    """(certificate file, key file) to serve with, for the saved settings. Raises ValueError or OSError when there is none."""
    s = s or settings(case)
    if s["mode"] == "files":
        check_files(s["cert"], s["key"], s["names"])
        return Path(s["cert"]), Path(s["key"])
    return ensure_own(case, s["names"])

def describe(case, s):
    """What the settings page shows of the certificate: until when it is good and, for the toolkit's own, the authority's fingerprint to compare on the phone."""
    out = {"expires": "", "authority": None}
    if available():
        return out
    try:
        c = _load(Path(s["cert"]) if s["mode"] == "files" else home(case) / "site.crt")
        out["expires"] = c.not_valid_after_utc.strftime("%Y-%m-%d")
        if s["mode"] == "own":
            from cryptography.hazmat.primitives import hashes
            ca = _load(home(case) / "ca.crt")
            out["authority"] = {"name": ca.subject.rfc4514_string().removeprefix("CN="), "sha256": ":".join(f"{b:02X}" for b in ca.fingerprint(hashes.SHA256())), "expires": ca.not_valid_after_utc.strftime("%Y-%m-%d")}
    except (OSError, ValueError):
        pass
    return out

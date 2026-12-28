"""The HTTPS side of the web server: a second listener on its own port, next to the plain one, using the names and certificate of datastore/sitecert.py.
Started, changed and stopped while the server runs (Settings > Site address); a problem here never takes the plain address down."""
import socket, ssl, sys, threading, time
from pathlib import Path
from datastore import sitecert

def names_for(case):
    """Names accepted in the Host header besides the machine's own: the ones chosen in Settings, and <hostname>.local, which phones find by themselves."""
    return set(sitecert.settings(case)["names"]) | {socket.gethostname().split(".")[0].lower() + ".local"}

class Https:
    def __init__(self, ctx, handler, host="::"):
        self.ctx, self.handler, self.host = ctx, type("SecureHandler", (handler,), {"timeout": 120}), host
        self.lock = threading.Lock()
        self.srv = self.tls = None
        self.port, self.error, self.stamp = 0, "", None
        self.own = False                                      # serving with the toolkit's own certificate

    def note(self, addr, what):
        """One line in <case>/runs/https.log: icon requests, and connections that failed (a device that does not trust the certificate says so here)."""
        try:
            p = Path(self.ctx.case_dir) / "runs" / "https.log"; p.parent.mkdir(parents=True, exist_ok=True)
            if p.exists() and p.stat().st_size > 500_000:
                p.replace(p.with_suffix(".log.1"))
            with p.open("a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {addr} {''.join(c if c.isprintable() else '?' for c in what)}\n")
        except OSError:
            pass

    def _stamp(self, cert, key):
        return tuple((str(p), p.stat().st_mtime_ns) for p in (cert, key))

    def apply(self):
        """Make the listener match the saved settings. Returns '' or what went wrong."""
        with self.lock:
            s = sitecert.settings(self.ctx.case_dir)
            self.ctx.allowed_hosts = self.ctx.base_hosts | names_for(self.ctx.case_dir)
            self.ctx.redirect_names = set()
            self.error = ""
            if not s["https"]:
                self._stop(); return ""
            try:
                cert, key = sitecert.current(self.ctx.case_dir, s)
                stamp = self._stamp(cert, key)
                if self.srv is None or self.port != s["port"]:
                    self._stop(); self._start(cert, key, s["port"])
                elif stamp != self.stamp:
                    self.tls.load_cert_chain(cert, key)       # new connections use the new certificate; nothing is interrupted
                self.stamp = stamp; self.own = s["mode"] == "own"
                if s["redirect"]:
                    self.ctx.redirect_names = set(s["names"])
            except (ValueError, OSError) as e:
                self.error = str(e) if isinstance(e, ValueError) else f"HTTPS did not start on port {s['port']}: {e.strerror or e}"
            return self.error

    def _start(self, cert, key, port):
        from .server import DualStackServer, V4Server
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(cert, key)
        def quiet(srv, request, addr):                        # a browser that does not trust the certificate, or a dropped connection: noted, never printed
            self.note(addr[0], f"connection failed: {type(sys.exc_info()[1]).__name__}: {str(sys.exc_info()[1])[:160]}")
        def make(base, host):
            cls = type("SecureServer", (base,), {"secure": True, "handle_error": quiet})
            return cls((host, port), self.handler)
        if self.host in ("::", ""):
            try:
                srv = make(DualStackServer, "::")
            except OSError:
                srv = make(V4Server, "0.0.0.0")
        else:
            srv = make(DualStackServer if ":" in self.host else V4Server, self.host)
        # the handshake happens in each connection's own thread, so one silent client cannot hold up the others
        srv.socket = tls.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=srv.serve_forever, name="https", daemon=True).start()
        self.srv, self.tls, self.port = srv, tls, srv.server_address[1]

    def _stop(self):
        if self.srv:
            self.srv.shutdown(); self.srv.server_close()
        self.srv = self.tls = None; self.port = 0; self.stamp = None

"""API for the packet builder on the Share page (datastore/packet.py): preview a packet from chosen findings, save it, list, download and delete saved ones."""
import re, shutil
from datastore import packet, store
from ui.responses import Raw
from . import _db
from .. import who

FILES = {"zip": ("packet.zip", "application/zip"), "pdf": ("REPORT.pdf", "application/pdf"), "html": ("REPORT.html", "text/html; charset=utf-8"), "md": ("REPORT.md", "text/markdown; charset=utf-8")}

def register(routes, ctx):
    def _sel(con, b):
        return packet.collect(con, b.get("finding_ids"), b.get("signoffs") or {}, bool(b.get("include_originals")))

    def preview(ctx, m, body, q=None):
        b = body or {}
        con = _db.ro(ctx)
        if con is None:
            return 400, {"error": "this case has no datastore yet"}
        try:
            try:
                sel = _sel(con, b)
            except ValueError as e:
                return 400, {"error": str(e)}
            from datastore import caserules
            return 200, {"markdown": packet.markdown(sel, str(b.get("title") or "Findings"), str(b.get("audience") or ""), str(b.get("intro") or "")),
                         "findings": len(sel["findings"]), "evidence": [{"ev_id": e["ev_id"], "n": e["n"], "title": e["title"], "files": len(e["files"]), "held": e.get("held", False)} for e in sel["evidence"]],
                         "bytes": sel["bytes"], "pdf": bool(packet.chrome()), "refusal": caserules.refusal(sel["rules"]),
                         "rules": {k: sel["rules"][k] for k in ("blocked", "needs_signoff", "signed", "held_files")}}
        finally:
            con.close()

    def create(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            try:
                sel = _sel(con, b)
                rec = packet.build(con, ctx.case_dir, sel, str(b.get("title") or ""), str(b.get("audience") or ""), str(b.get("intro") or ""), who.name())
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, rec
        finally:
            con.close()

    def listing(ctx, m, body, q=None):
        return 200, {"packets": packet.saved(ctx.case_dir), "pdf": bool(packet.chrome())}

    def download(ctx, m, body, q=None):
        name, ctype = FILES[m.group(2)]
        f = ctx.case_dir / "packets" / m.group(1) / name
        if not f.is_file():
            return 404, {"error": "no such file"}
        import json
        rec = json.loads((f.parent / "packet.json").read_text())
        slug = re.sub(r"[^A-Za-z0-9]+", "-", rec.get("title", "packet")).strip("-").lower()[:60] or "packet"
        ext = {"zip": "zip", "pdf": "pdf", "html": "html", "md": "md"}[m.group(2)]
        hdr = {"Content-Disposition": f'{"inline" if ext == "pdf" else "attachment"}; filename="{slug}-{rec["created"][:10]}.{ext}"'}
        if ext == "html":
            hdr["Content-Security-Policy"] = "sandbox"
        return 200, Raw(f.read_bytes(), ctype, hdr)

    def remove(ctx, m, body, q=None):
        d = ctx.case_dir / "packets" / m.group(1)
        if not d.is_dir():
            return 404, {"error": "no such packet"}
        shutil.rmtree(d)
        return 200, {"ok": True}

    routes.add("POST", r"/api/packets/preview", preview)
    routes.add("POST", r"/api/packets", create)
    routes.add("GET", r"/api/packets", listing)
    routes.add("GET", r"/api/packets/([0-9a-f]{12})/(zip|pdf|html|md)", download)
    routes.add("DELETE", r"/api/packets/([0-9a-f]{12})", remove)

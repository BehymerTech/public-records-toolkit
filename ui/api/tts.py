"""API for read-aloud (datastore/tts.py): whether it is set up and which voices it has, a text split into parts, and each part's audio.
Anyone who can read the case can have it read aloud; the text comes from the page the person is reading, and the audio stays in the case folder."""
from datastore import tts
from ..responses import Raw

def register(routes, ctx):
    def info(ctx_, m, body, q=None):
        st = tts.status()
        if st["ready"]:
            tts.warm()                                  # a page with a speaker button is open: load the model now
        return 200, st

    def prepare(ctx_, m, body, q=None):
        b = body or {}
        st = tts.status()
        if not st["ready"]:
            return 503, {"error": st["problem"]}
        try:
            return 200, {"parts": tts.plan(ctx.case_dir, b.get("text"), b.get("voice"), b.get("speed", 1.0))}
        except ValueError as e:
            return 400, {"error": str(e)}

    def audio(ctx_, m, body, q=None):
        try:
            p = tts.audio(ctx.case_dir, m.group(1))
        except LookupError as e:
            return 404, {"error": str(e)}
        except tts.TTSError as e:
            return 503, {"error": str(e)}
        return 200, Raw(p.read_bytes(), "audio/ogg" if p.suffix == ".ogg" else "audio/wav", {"Cache-Control": "private, max-age=86400"})

    routes.add("GET", r"/api/tts", info)
    routes.add("POST", r"/api/tts/prepare", prepare)
    routes.add("GET", r"/api/tts/audio/([0-9a-f]{32})", audio)

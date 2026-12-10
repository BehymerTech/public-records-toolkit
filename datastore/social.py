"""Social media handles as entities. Standard library only.

A handle is an entity of type Social: name "@handle (Platform)", facts platform / handle / profile_url, and one or more owners (a
Person or a Business) recorded as a link of kind "account of" with its own status (confirmed, self_reported, unverified) and basis.
The same handle on two platforms is two accounts; the same handle on one platform is one account whatever the case or the "@".
An account can have several owners (a shared or managed account) and an owner can have many accounts. Nothing is merged on a guess:
a handle only matches an existing account by platform and exact handle.
"""
import re
from urllib.parse import parse_qs, urlparse
from . import store

PLATFORMS = ["Facebook", "Instagram", "X", "TikTok", "YouTube", "LinkedIn", "Threads", "Bluesky", "Mastodon", "Reddit", "GitHub", "Telegram", "Snapchat", "Other"]
ALIASES = {"twitter": "X", "x": "X", "x.com": "X", "fb": "Facebook", "ig": "Instagram", "insta": "Instagram", "yt": "YouTube", "tt": "TikTok", "li": "LinkedIn",
           "tg": "Telegram", "bsky": "Bluesky", "gh": "GitHub"}
HOSTS = {"x.com": "X", "twitter.com": "X", "instagram.com": "Instagram", "facebook.com": "Facebook", "fb.com": "Facebook", "tiktok.com": "TikTok",
         "youtube.com": "YouTube", "youtu.be": "YouTube", "linkedin.com": "LinkedIn", "threads.net": "Threads", "bsky.app": "Bluesky",
         "reddit.com": "Reddit", "github.com": "GitHub", "t.me": "Telegram", "snapchat.com": "Snapchat"}
PROFILE = {"X": "https://x.com/{h}", "Instagram": "https://www.instagram.com/{h}", "Facebook": "https://www.facebook.com/{h}", "TikTok": "https://www.tiktok.com/@{h}",
           "YouTube": "https://www.youtube.com/@{h}", "LinkedIn": "", "Threads": "https://www.threads.net/@{h}", "Bluesky": "https://bsky.app/profile/{h}",
           "Reddit": "https://www.reddit.com/user/{h}", "GitHub": "https://github.com/{h}", "Telegram": "https://t.me/{h}", "Snapchat": "https://www.snapchat.com/add/{h}"}
OWNER_TYPES = ("Person", "Business")
LINK_KIND = "account of"
STATUSES = ("confirmed", "self_reported", "unverified")

def canonical_platform(p):
    t = re.sub(r"\s+", " ", (p or "").strip())
    if not t:
        raise ValueError("choose a platform")
    low = t.lower()
    for name in PLATFORMS:
        if name.lower() == low:
            return name
    return ALIASES.get(low) or t[:40][:1].upper() + t[:40][1:]

def parse(platform, handle):
    """(platform, handle, url) from a platform name and a handle, or from a profile URL (platform optional). Raises ValueError."""
    raw = (handle or "").strip()
    if not raw:
        raise ValueError("a handle or profile address is required")
    url = ""
    if re.match(r"^https?://", raw, re.I) or re.match(r"^(www\.)?[\w-]+\.[a-z]{2,}/", raw, re.I):
        u = urlparse(raw if "://" in raw else "https://" + raw)
        host = u.netloc.lower().removeprefix("www.").removeprefix("m.")
        plat = HOSTS.get(host) or (canonical_platform(platform) if platform else None)
        if plat is None:
            raise ValueError("cannot tell the platform from that address; choose one")
        parts = [x for x in u.path.split("/") if x]
        if host.endswith("facebook.com") and parts[:1] == ["profile.php"]:
            h = (parse_qs(u.query).get("id") or [""])[0]
        elif host in ("linkedin.com",) and len(parts) >= 2 and parts[0] in ("in", "company", "school"):
            h = parts[1]
        elif host == "bsky.app" and len(parts) >= 2 and parts[0] == "profile":
            h = parts[1]
        elif host == "reddit.com" and len(parts) >= 2 and parts[0] in ("user", "u"):
            h = parts[1]
        elif host == "youtube.com" and parts[:1] in (["c"], ["user"], ["channel"]) and len(parts) >= 2:
            h = parts[1]
        elif host == "snapchat.com" and len(parts) >= 2 and parts[0] == "add":
            h = parts[1]
        else:
            h = parts[0] if parts else ""
        h = h.lstrip("@")
        url = f"https://{host}{u.path}".rstrip("/") + (f"?id={h}" if parts[:1] == ["profile.php"] else "")
    else:
        h = raw
        m = re.fullmatch(r"@?([\w.+-]+)@([\w.-]+\.[a-z]{2,})", raw, re.I)        # @user@instance: a Mastodon-style address
        plat = canonical_platform(platform) if platform else ("Mastodon" if m else canonical_platform(platform))
        if m:
            h = f"{m.group(1)}@{m.group(2)}"
        h = h.lstrip("@")
    h = h.strip().strip("/")
    if not re.fullmatch(r"[\w.\-+@]{1,100}", h):
        raise ValueError("that does not look like a handle (letters, digits, . _ - only)")
    if not url:
        url = (PROFILE.get(plat) or "").format(h=h) if "@" not in h else ""
    return plat, h, url

def key_of(platform, handle):
    return f"{platform.lower()}:{handle.lower()}"

def get_or_create(con, platform, handle, evidence="", note="", loaded_from="social"):
    """The Social entity for this account, created if new. Returns (entity_id, created). The caller commits."""
    plat, h, url = parse(platform, handle)
    key = key_of(plat, h)
    r = con.execute("SELECT id FROM entities WHERE type='Social' AND name_key=?", (key,)).fetchone()
    if r:
        store.touch_entity(con, r[0], evidence)
        return r[0], False
    eid = store.add_entity(con, "Social", f"@{h} ({plat})", note, evidence)
    con.execute("UPDATE entities SET name_key=? WHERE id=?", (key, eid))
    store.add_fact(con, eid, "platform", plat, evidence=evidence, loaded_from=loaded_from, match_basis="handle-exact")
    store.add_fact(con, eid, "handle", h, evidence=evidence, loaded_from=loaded_from, match_basis="handle-exact")
    if url:
        store.add_fact(con, eid, "profile_url", url, evidence=evidence, url=url, loaded_from=loaded_from, match_basis="handle-exact")
    return eid, True

def add_owner(con, social_id, owner_id, status="unverified", basis="", evidence=""):
    """Record that a Person or Business runs or is associated with this account. Returns the link id (existing one if already recorded)."""
    if status not in STATUSES:
        raise ValueError("status must be confirmed, self_reported or unverified")
    s = con.execute("SELECT type FROM entities WHERE id=?", (social_id,)).fetchone()
    o = con.execute("SELECT type, name FROM entities WHERE id=?", (owner_id,)).fetchone()
    if s is None or s[0] != "Social":
        raise ValueError("that is not a social account")
    if o is None:
        raise ValueError("no such owner")
    if o[0] not in OWNER_TYPES:
        raise ValueError("an account belongs to a person or a business")
    r = con.execute("SELECT id FROM links WHERE a_entity_id=? AND b_entity_id=? AND kind=?", (social_id, owner_id, LINK_KIND)).fetchone()
    if r:
        con.execute("UPDATE links SET status=?, basis=?, source_evidence=? WHERE id=?", (status, basis[:2000], evidence[:200], r[0]))
        return r[0]
    lid = store.new_id()
    con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,urls,note,source_evidence,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (lid, social_id, owner_id, LINK_KIND, status, basis[:2000], "", "", evidence[:200], store.today()))
    store.add_fact(con, social_id, "account_of", o[1], related=owner_id, evidence=evidence, loaded_from="social-owner", match_basis="id")
    return lid

def remove_owner(con, social_id, owner_id):
    con.execute("DELETE FROM links WHERE a_entity_id=? AND b_entity_id=? AND kind=?", (social_id, owner_id, LINK_KIND))
    con.execute("DELETE FROM facts WHERE entity_id=? AND field='account_of' AND related_entity_id=? AND loaded_from='social-owner'", (social_id, owner_id))

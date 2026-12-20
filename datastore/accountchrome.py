"""Keep the capturing account's own details out of a signed-in capture.

A page captured with a saved login also shows what belongs to the account that is signed in: its notifications (with the names of its
friends and what they reacted to), its friend requests, its chats. None of that is about the page being captured, and it is personal to the
investigator. Three layers, used by datastore/browsersvc.py:

1. BLOCK_RULES: the crawler does not load the chat and realtime connections (Facebook, Instagram, LinkedIn), so presence and messages never reach the archive.
2. scrub_text(text, platform): removes the account's notification, friend-request and chat panels from a page's text (on LinkedIn also
   sponsored items, which greet the account by name and name its connections, and the people suggested to it). Used on the archive's
   page list (pages/pages.jsonl) before the capture is filed, so the evidence text, search and the AI pass never see them.
3. leaks(text): phrases that still point at the signed-in account ("reacted to your post", "sent you a friend request"); the capture is filed
   with a warning naming them, so a person can check before anything is shared.

Limits: the archive's raw records (the WARC inside the .wacz) still hold what the site sent, because changing them would break the archive.
Facebook sends the account's notifications in the same requests as the page (checked 2026-12-15: a capture whose page text held no panel still
had them in its raw records), so no block rule can keep them out. Keep the .wacz internal. The only full protection is a separate
investigation account with no personal contacts. Standard library only.
"""
import re

# Browsertrix Crawler block rules (YAML list items): requests to these addresses are not made at all.
BLOCK_RULES = [
    r"edge-chat\.facebook\.com",
    r"gateway\.facebook\.com",
    r"\.messenger\.com",
    r"facebook\.com/ajax/bz",
    r"instagram\.com/direct",
    r"instagram\.com/api/v1/direct_v2",
    r"edge-chat\.instagram\.com",
    r"linkedin\.com/realtime",
    r"linkedin\.com/voyager/api/messaging",
    r"linkedin\.com/voyager/api/voyagerMessaging",
]

# A panel starts at one of these lines and runs while its lines look like the panel (with a short gap allowed for names).
_START = {
    "facebook": [r"Number of unread notifications", r"Notifications", r"New friend requests", r"Chats", r"Messenger"],
    "instagram": [r"Notifications", r"Messages", r"Suggested for you"],
}
_ITEM = re.compile("|".join([
    r"reacted to your", r"recently reacted to", r"likes? your (comment|post|photo|reel|story)", r"loved your", r"commented on", r"replied to",
    r"also commented", r"mentioned you", r"tagged you", r"sent you a friend request", r"friend requests?", r"mutual friends?", r"^Confirm$", r"^Delete$",
    r"^Unread$", r"^Read$", r"^New$", r"^Today$", r"^Earlier$", r"^Yesterday$", r"^All$", r"^See all$", r"^Mark (all )?as read$", r"^\d+ Reactions?$",
    r"^\d+\s?[smhdwy]$", r"^\d+ (min|mins|hr|hrs|minutes?|hours?|days?|weeks?)( ago)?$", r"^·$", r"^,$", r"^and$", r"other people$", r"^\d+$",
    r"Active now", r"^You:", r"started following you", r"liked your", r"requested to follow you", r"Suggested for you",
    r"Number of unread notifications", r"^Notifications$", r"^New friend requests$", r"^Chats$", r"^Messages$", r"shared your", r"is live",
    r"posted in", r"birthday", r"memories", r"invited you", r"^'s (comment|post|photo|video|reel|story)", r"^\d+ others?$", r"^others?$",
]), re.I)
_GAP = 5                 # name lines allowed between two panel lines (an entry can name three people and the post it was on)
# The page's own header ("1.9K followers • 331 following", "Verified account") ends any panel: nothing after it is the account's.
_HEADER = re.compile(r"\d[\d.,]*\s?[KM]?\s+(followers|following|friends|likes|members)\b|^\s*(followers|following|friends)\b|^Verified account$|^Add friend$|^Edit profile$", re.I)

# Phrases that, left in a capture's text, mean the signed-in account's own activity is still there.
_LEAK = re.compile(r"reacted to your|likes? your (comment|post)|commented on your|sent you a friend request|mutual friends?|tagged you|mentioned you|"
                   r"started following you|requested to follow you|Number of unread notifications|Active now|"
                   r"other connections? also follows?|is a mutual connection|mutual connections|explore relevant opportunities|messaging overlay|"
                   r"Unread Chats?|See all in Messenger|Waiting for this message|You sent an attachment|restore chat history", re.I)

def platform_of(url):
    u = (url or "").lower()
    return ("facebook" if "facebook.com" in u else "instagram" if "instagram.com" in u else "linkedin" if "linkedin.com" in u
            else "x" if re.search(r"(^|[/.])(x|twitter)\.com", u) else "")

# X lays the signed-in account out around the page: the navigation column ends with the account's own name and @handle (and its count of
# follower requests), and the side column holds suggestions made for the account ("Who to follow", "You might like", "Trending now"). All of
# it is the account's, not the profile's, and goes. The profile, its posts and their dates stay.
_X_NAV_END = re.compile(r"^Post$")
_X_SIDE = re.compile(r"^(Who to follow|You might like|Trending now|What.s happening|Live on X|Relevant people|Subscribe to Premium)$", re.I)
_X_SIDE_END = re.compile(r"^Show more$", re.I)

def _x(lines, keep):
    n = len(lines)
    # the navigation column: from the top through "Post", then the account's display name and @handle
    end = next((i for i in range(min(n, 60)) if _X_NAV_END.match(lines[i].strip())), None)
    if end is not None:
        last = end
        if end + 2 < n and lines[end + 2].strip().startswith("@"):
            last = end + 2
        for k in range(0, last + 1):
            keep[k] = False
    i = 0
    while i < n:
        if keep[i] and _X_SIDE.match(lines[i].strip()):
            j = i + 1
            while j < n and not _X_SIDE_END.match(lines[j].strip()) and not lines[j].startswith("© ") and j - i < 80:
                j += 1
            for k in range(i, min(j, n - 1) + 1):
                keep[k] = False
            i = j + 1
        else:
            i += 1
    for k in range(n):                                     # the footer and the trends after "Show more"
        if lines[k].strip() in ("Terms", "Privacy", "Cookies", "Accessibility", "Ads Info", "More", "·", "US TIDA") or lines[k].startswith("© ") and "X Corp" in lines[k]:
            keep[k] = False

# LinkedIn lays a page out in named sections. These belong to the signed-in account, not the profile: the messaging panel, sponsored items
# (which greet the account by first name and name its connections: "Pat & 4 other connections also follow ..."), the people LinkedIn suggests
# to the account, the ad menu, and the mutual-connection line under a profile's name. "More profiles for you" (people who viewed this profile
# also viewed) is about the profile and is kept.
_LI_DROP = re.compile(r"^(Status is (online|offline|away)|Promoted|People you may know|Explore Premium profiles|Ad Options)$")
_LI_END = re.compile(r"^(More profiles for you|Experience|Education|Activity|About|Licenses & certifications|Volunteering|Skills|Interests|"
                     r"Recommendations|Projects|Publications|Honors & awards|Languages|Organizations|Courses|Skip to search|Skip to main content|"
                     r"\d+ notifications?( total)?)$")
_LI_AD_MENU_END = re.compile(r"^Submit$")
_LI_FOOTER = re.compile(r"^Accessibility$")
_LI_FOOTER_END = re.compile(r"^正體中文 \(Chinese \(Traditional\)\)$")

def _linkedin(lines, keep):
    n, i = len(lines), 0
    while i < n:
        t = lines[i].strip()
        if _LI_DROP.match(t):
            end = _LI_AD_MENU_END if t == "Ad Options" else None
            j = i + 1
            while j < n:
                u = lines[j].strip()
                if u.startswith("URL: ") or _LI_END.match(u):
                    break                                       # a section of the profile, or the next page: never part of the panel
                if end is not None:
                    if end.match(u) or j - i > 20:              # the ad menu is about a dozen lines; without its closing line it stops there
                        j += 1; break
                elif _LI_DROP.match(u) and u != "Promoted":
                    break
                j += 1
            for k in range(i, j):
                keep[k] = False
            i = j
            continue
        if re.match(r"^is a mutual connection$|^(and )?\d+ other mutual connections?$", t, re.I) and i > 0:
            keep[i - 1] = keep[i] = False                       # "<a connection of the account>" / "is a mutual connection"
        if re.match(r"^, explore relevant opportunities with$", t) and i > 0:
            keep[i - 1] = keep[i] = False                       # "<the account's first name>" / ", explore relevant opportunities with"
        if re.match(r"^& \d+ other connections? also follows?\b", t) and i > 0:
            keep[i - 1] = keep[i] = False
        if _LI_FOOTER.match(t) and i > 0 and lines[i - 1].strip() == "About":
            j = i
            while j < n and not _LI_FOOTER_END.match(lines[j].strip()):
                j += 1
            if j < n:                                           # LinkedIn's site footer and language list: noise, no names
                for k in range(i - 1, j + 1):
                    keep[k] = False
                i = j + 1
                continue
        i += 1

def scrub_text(text, platform):
    """(text without the signed-in account's panels, number of lines removed). Unknown platforms are returned unchanged."""
    if platform == "x" and text:
        lines = text.split("\n"); keep = [True] * len(lines)
        _x(lines, keep)
        return "\n".join(l for l, k in zip(lines, keep) if k), keep.count(False)
    if platform == "linkedin" and text:
        lines = text.split("\n"); keep = [True] * len(lines)
        _linkedin(lines, keep)
        return "\n".join(l for l, k in zip(lines, keep) if k), keep.count(False)
    starts = [re.compile(rf"^\s*{s}\s*$", re.I) for s in _START.get(platform, [])]
    if not starts or not text:
        return text or "", 0
    lines = text.split("\n")
    keep = [True] * len(lines)
    if platform == "facebook":
        _facebook(lines, keep)
    i = 0
    while i < len(lines):
        if keep[i] and any(s.match(lines[i]) for s in starts):
            last, gap, j = i, 0, i + 1
            while j < len(lines) and gap <= _GAP and not _HEADER.search(lines[j]):
                if _ITEM.search(lines[j].strip()):
                    last, gap = j, 0
                else:
                    gap += 1
                j += 1
            # stopped at a split page header ("Page Name" / "383" / "followers"): the name and count lines are the page's, never the panel's
            if j < len(lines) and re.match(r"^\s*(followers|following|friends|likes|members)\b", lines[j], re.I) \
                    and j - 1 > i and re.match(r"^\s*\d[\d.,]*\s?[KM]?\s*$", lines[j - 1], re.I):
                last = min(last, j - 3)
            # a quoted snippet ("Call me CVS because...") right after a panel line belongs to it
            while last + 1 < len(lines) and re.match(r'^\s*["“].*["”]\.?\s*$', lines[last + 1]):
                last += 1
            if last > i or _ITEM.search(lines[i]):
                for k in range(i, last + 1):
                    keep[k] = False
            i = last + 1
        else:
            i += 1
    if platform == "instagram":
        _ig_suggestions(lines, keep)
    out = [l for l, k in zip(lines, keep) if k]
    return "\n".join(out), keep.count(False)

# Facebook's Messenger panel (the signed-in account's own chats) can open a profile capture: "3 Unread Chats" ... a list of the account's
# conversations ... "See all in Messenger". Every line of it is the account's, so the whole block goes. Facebook also spells some text one
# character per line (dates and "Sponsored", scrambled against scraping) and repeats "Facebook" as image text: noise, removed.
_FB_CHATS = re.compile(r"^(\d+ )?Unread Chats?$|^Chats$", re.I)
_FB_CHATS_END = re.compile(r"^See all in Messenger$", re.I)

def _facebook(lines, keep):
    n, i = len(lines), 0
    while i < n:
        t = lines[i].strip()
        if _FB_CHATS.match(t):
            j = i + 1
            while j < n and j - i <= 400 and not lines[j].startswith("URL: ") and not _FB_CHATS_END.match(lines[j].strip()):
                j += 1
            if j < n and _FB_CHATS_END.match(lines[j].strip()):
                for k in range(i, j + 1):
                    keep[k] = False
                i = j + 1
                continue
        if len(t) <= 1:                                         # a run of one-character lines: scrambled text
            j = i
            while j < n and len(lines[j].strip()) <= 1:
                j += 1
            if j - i >= 8:
                for k in range(i, j):
                    keep[k] = False
                i = j
                continue
        if t == "Facebook":
            j = i
            while j < n and lines[j].strip() == "Facebook":
                j += 1
            if j - i >= 3:
                for k in range(i, j):
                    keep[k] = False
                i = j
                continue
        i += 1

_HANDLE = re.compile(r"^[A-Za-z0-9._]{2,30}$")

def _ig_suggestions(lines, keep):
    """Instagram lists accounts it suggests to the signed-in account (often its own contacts) with no heading, below a private profile
    or a post: runs of `handle` / `Display Name` / `Follow` (the name line may be missing). Two or more in a row are removed."""
    n, i = len(lines), 0
    while i < n:
        run, j = [], i
        while j < n:
            h = lines[j].strip()
            if _HANDLE.match(h) and h != "Follow":
                if j + 2 < n and lines[j + 2].strip() == "Follow" and lines[j + 1].strip() != "Follow":
                    run.append((j, j + 3)); j += 3; continue
                if j + 1 < n and lines[j + 1].strip() == "Follow":
                    run.append((j, j + 2)); j += 2; continue
            break
        if len(run) >= 2:
            for a, b in run:
                for k in range(a, b):
                    keep[k] = False
            i = j
        else:
            i += 1

# Counts in common with the signed-in account ("11 mutual friends") say how many, not who: worth a warning, not a reason to hold the capture.
_SOFT = re.compile(r"^(mutual friends?|mutual connections|is a mutual connection)$", re.I)

def hard_leaks(text):
    """leaks() without the counts in common: what points at the account's own chats, notifications or contacts. These hold the capture's name matching."""
    return [x for x in leaks(text) if not _SOFT.match(x)]

def leaks(text):
    """The distinct phrases in `text` that still point at the signed-in account (empty when none)."""
    return sorted({m.group(0).lower() for m in _LEAK.finditer(text or "")})

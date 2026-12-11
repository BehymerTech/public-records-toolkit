#!/usr/bin/env python3
"""LinkedIn profile reader (pipeline step after OCR). stdin: {"file", "work_dir"}; stdout: a short JSON summary.
Reads work_dir/text/*.txt and writes work_dir/linkedin_profile.json:
  {"name", "profile": url path, "headline", "connections", "followers", "jobs": [{title, employer, start, end, current, raw}], "warnings": [...]}
The evidence step loads these as Person facts (employment, linkedin_headline, linkedin_connections, linkedin_followers). Standard library only.
Deliberately conservative: no profile address in the file name, no name match in the text, no Experience section or no dated jobs -> writes nothing."""
import json, re, sys
from pathlib import Path

MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
RANGE = re.compile(r"\b([A-Z][a-z]{2})\.?\s*(\d{4})\s*[-–—]\s*(Present|[A-Z][a-z]{2}\.?\s*\d{4})", re.I)
SLUG = re.compile(r"linkedin\.com[_/\\]+in[_/\\]+([a-z0-9%\-]+?)(?:[_/\\.]|$)", re.I)
TYPES = r"(?:full-?\s?time|part-?\s?time|contract|internship|self-employed|freelance|seasonal|temporary|apprenticeship)"
TYPE_AT_END = re.compile(r"\s*[·:\-–—|.]*\s*" + TYPES + r"\s*(?:\d+\s*(?:yrs?|mos?)\b.*)?$", re.I)
TYPE_LINE = re.compile(r"\b" + TYPES + r"\b", re.I)
LOCATION = re.compile(r"(on-?site|remote|hybrid|united states|metropolitan area|, [A-Z]{2}\b|, ohio)", re.I)
DURATION_ONLY = re.compile(r"^\W*(?:[A-Za-z]{1,3}\s+)?" + TYPES + r"\W*\d+\s*(?:yrs?|mos?)", re.I)
NOISE_LINES = re.compile(r"^(role summary|show all|…more|\.\.\. ?more|skills?:?|\W*)$", re.I)

def clean(s):
    s = re.sub(r"\.\.\.\s*more\b|…\s*more\b", "", s)
    s = re.sub(r"^[^A-Za-z0-9(]+", "", s)                       # leading icon junk
    s = re.sub(r"\s+(Present|\d+\s*(?:yrs?|mos?)\b.*)$", "", s, flags=re.I)   # trailing "Present" / "1 yr 3 mos" the OCR ran onto the title
    return re.sub(r"\s+", " ", s).strip(" -·|:.")

def pretty(s):
    """Fix OCR/CAPS case only when the whole string is one case; leave mixed case alone."""
    s = s.strip()
    if s.isupper() or s.islower():
        s = " ".join(w if w in ("of", "and", "the", "for") else "-".join(x.capitalize() for x in w.split("-")) for w in s.lower().split())
    elif s[:1].islower():
        s = s[:1].upper() + s[1:]
    return s

def iso(mon, year):
    return f"{int(year):04d}-{MONTHS[mon[:3].capitalize()]:02d}"

def slug_name(fname):
    """('breann mickey', 'breann-mickey-0a004991') from a capture's file name, or (None, None)."""
    m = SLUG.search(fname)
    if not m:
        return None, None
    parts = [p for p in m.group(1).lower().split("-") if p]
    while parts and (re.fullmatch(r"[0-9a-f]{6,}", parts[-1]) or parts[-1].isdigit()):
        parts.pop()
    return (" ".join(parts) or None), m.group(1)

def parse(text, fname=""):
    name_key, slug = slug_name(fname)
    out = {"name": "", "profile": f"linkedin.com/in/{slug}/" if slug else "", "headline": "", "connections": None, "followers": None, "jobs": [], "warnings": []}
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in text.splitlines()]
    flat = "\n".join(lines)
    if not name_key or not re.search(r"\bexperience\b", flat, re.I):
        return None
    toks = name_key.split()
    pat = r"\b" + r"\s+".join(re.escape(t) for t in toks) + r"\b"
    hits = re.findall(pat, flat, re.I)
    if not hits:
        return None
    out["name"] = " ".join(w.capitalize() for w in toks)
    m = re.search(r"(\d[\d,]*)\+?\s*connections", flat, re.I)
    if m: out["connections"] = int(m.group(1).replace(",", ""))
    m = re.search(r"(\d[\d,]*)\s*followers", flat, re.I)
    if m: out["followers"] = int(m.group(1).replace(",", ""))
    # headline: the first line after a line that is the person's name, if it names a role "X at Y"
    for i, l in enumerate(lines):
        if re.fullmatch(pat + r"\W*", l, re.I) or re.match(pat + r"\b.{0,12}$", l, re.I):
            for nxt in lines[i + 1:i + 4]:
                n = clean(re.sub(r"[{}\[\]|]+.*$", "", nxt))
                if re.search(r"\bat\b", n, re.I) and 8 < len(n) < 160:
                    j = lines.index(nxt) + 1
                    if j < len(lines) and re.match(r"(district|schools?|inc\b|llc\b|corp|company|university|college|department|dept)", lines[j], re.I):
                        n += " " + clean(re.sub(r"[{}\[\]|]+.*$", "", lines[j])).split(" ")[0]
                    out["headline"] = re.sub(r"\s+(?:\W\s*)?(?:wilberforce|[A-Z][a-z]+ university)\b.*$", "", n, flags=re.I).strip(); break
            if out["headline"]: break
    # experience section: from the 'Experience' heading to the next known section heading
    start = next((i for i, l in enumerate(lines) if re.fullmatch(r"experience\W*", l, re.I)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if re.fullmatch(r"(education|skills|licenses.*|certifications|volunteering.*|recommendations|interests|languages|publications|projects|courses)\W*", lines[i], re.I)), len(lines))
    sec = [l for l in lines[start + 1:end]]
    # group employers: a line directly followed by '<type> N yrs M mos'
    group = ""
    for i, l in enumerate(sec):
        if DURATION_ONLY.match(sec[i + 1] if i + 1 < len(sec) else ""):
            group = pretty(clean(l)); continue
        mo = RANGE.search(l)
        if not mo:
            continue
        a, b = mo.group(1), mo.group(3)
        if a[:3].capitalize() not in MONTHS or (b.lower() != "present" and b[:3].capitalize() not in MONTHS):
            continue
        title = employer = ""
        back = []
        for j in range(i - 1, max(i - 5, -1), -1):
            if RANGE.search(sec[j]) and j != i: break
            if NOISE_LINES.match(sec[j]) or DURATION_ONLY.match(sec[j]): continue
            back.append(sec[j])
            if len(back) == 3: break
        for b_ in back:
            if LOCATION.search(b_) and not TYPE_LINE.search(b_): continue
            if TYPE_LINE.search(b_):
                emp = clean(TYPE_AT_END.sub("", b_))
                if emp and not employer: employer = pretty(emp)
                continue
            if not title:
                t = clean(b_)
                if len(t) > 3: title = pretty(t)
        # a title on the same line as the dates' preceding text may carry the OCR 'Present' junk; handled by clean()
        employer = employer or group
        if not title:
            out["warnings"].append(f"a dated job ({a} {mo.group(2)}) had no readable title; skipped")
            continue
        cur = b.lower() == "present"
        out["jobs"].append({"title": title, "employer": employer, "start": iso(a, mo.group(2)), "end": "" if cur else iso(b[:3], re.sub(r"\D", "", b)), "current": cur, "raw": l})
    if not out["jobs"]:
        return None
    cur = [j for j in out["jobs"] if j["current"]]
    if cur and out["headline"]:
        head = out["headline"].lower()
        if cur[0]["title"].lower() not in head:
            out["warnings"].append(f"the headline ({out['headline']!r}) does not match the current job in the experience list ({cur[0]['title']!r}); both are recorded as shown")
    return out

PAGE_SPLIT = re.compile(r"\f?--- page \d+[^\n]*---")
URL_LINE = re.compile(r"^URL:\s*(\S+)", re.M)

def profiles_in(text, fname=""):
    """Every profile found in the text. A web capture (WACZ) lists its pages with a 'URL:' line, and the address names the person; an image or PDF is named by its
    file name. Pages of one person (the main page and its details/experience page) are joined into one profile."""
    found = {}
    for chunk in PAGE_SPLIT.split(text):
        u = URL_LINE.search(chunk)
        ident = u.group(1) if u and "linkedin.com/in/" in u.group(1) else (fname if not u else "")
        res = parse(chunk, ident) if ident else None
        if not res:
            continue
        have = found.get(res["profile"])
        if not have:
            found[res["profile"]] = res; continue
        keys = {(j["title"].lower(), j["start"]) for j in have["jobs"]}
        have["jobs"] += [j for j in res["jobs"] if (j["title"].lower(), j["start"]) not in keys]
        for k in ("headline", "connections", "followers"):
            have[k] = have[k] or res[k]
        have["warnings"] = sorted(set(have["warnings"]) | set(res["warnings"]))
    return list(found.values())

def main():
    a = json.load(sys.stdin)
    work, fname = Path(a["work_dir"]), Path(a["file"]).name
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted((work / "text").glob("*.txt")))
    res = profiles_in(text, fname)
    if not res:
        print(json.dumps({"summary": "not a LinkedIn profile capture, or the person or jobs could not be read", "jobs": 0})); return
    (work / "linkedin_profile.json").write_text(json.dumps({"profiles": res}, indent=1))
    n = sum(len(r["jobs"]) for r in res)
    print(json.dumps({"summary": f"{n} job(s) read for " + ", ".join(r["name"] for r in res) + (f"; {sum(len(r['warnings']) for r in res)} warning(s)" if any(r["warnings"] for r in res) else ""), "jobs": n, "profiles": len(res)}))

if __name__ == "__main__":
    main()

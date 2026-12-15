"""Person-name normalization used on every ingest. Standard library only.

Display form is "First [Middle] Last [Suffix]" in sensible capitalization:
    "DOE-SMITH, JORDAN"           ->  "Jordan Doe-Smith"
    "Fenwick Jr., Richard"          ->  "Richard Fenwick Jr."
    "mcdonald, shawn"             ->  "Shawn McDonald"
A name already written First Last is only re-cased. The key ignores case, accents, punctuation and hyphens, so two spellings
that differ only in formatting get the same key; it deliberately keeps the suffix (Sr. and Jr. are different people) and never
tries to match nicknames, initials versus names, or misspellings. Those stay separate for a person to join by hand.
"""
import re, unicodedata

SUFFIXES = {"jr": "Jr.", "sr": "Sr.", "ii": "II", "iii": "III", "iv": "IV", "v": "V"}

def _suffix(tok):
    return SUFFIXES.get(tok.strip(" .,").lower())

def _case_atom(a):
    if not a:
        return a
    if a != a.upper() and a != a.lower():          # already mixed case (McDonald, DeShawn): trust the source
        return a
    if len(a.rstrip(".")) == 1:                    # initial
        return a.upper()
    low = a.lower()
    if low.startswith("mc") and len(low) > 2 and low[2].isalpha():
        return "Mc" + low[2].upper() + low[3:]
    return low[0].upper() + low[1:] if low[0].isalpha() else low[0] + low[1:2].upper() + low[2:]

def _case_token(tok):
    out = []
    for hy in tok.split("-"):
        out.append("'".join(_case_atom(p) for p in hy.split("'")))
    return "-".join(out)

def normalize_name(raw):
    """Return (display, key). Empty input gives ("", "")."""
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return "", ""
    suffix = ""
    if "," in s:
        parts = [p.strip() for p in s.split(",") if p.strip()]
        while len(parts) > 1 and _suffix(parts[-1]) and len(parts[-1].split()) == 1:   # "Smith, John, Jr."
            suffix = _suffix(parts.pop())
        last_toks = parts[0].split()
        if len(last_toks) > 1 and _suffix(last_toks[-1]):                                 # "Fenwick Jr., Richard"
            suffix = suffix or _suffix(last_toks.pop())
        first_toks = " ".join(parts[1:]).split()
        toks = first_toks + last_toks
        if not first_toks:                                                                # not "Last, First": keep as written
            toks = last_toks
    else:
        toks = s.split()
        if len(toks) > 1 and _suffix(toks[-1]):
            suffix = _suffix(toks.pop())
    if len(toks) > 1 and _suffix(toks[-1]) and not suffix:                        # "II, Jordan B. Doe" (suffix flipped to the front)
        suffix = _suffix(toks.pop())
    display = " ".join(_case_token(t) for t in toks)
    if suffix:
        display += " " + suffix
    return display, name_key(display)

def name_key(display):
    s = unicodedata.normalize("NFKD", display or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[.'’`\"]", "", s)
    s = re.sub(r"[-_/]", " ", s)
    return re.sub(r"\s+", " ", s).strip()

# Words that are never part of a person's name in the lists this toolkit reads: a two-letter state, a weekday, a job title, a company ending, a
# table heading. A "Last, First" reader that meets "Riverton, OH" or "Analyst, Human Resources" would otherwise make a person called "Oh Riverton".
NOT_NAME_WORDS = {"oh", "ohio", "pa", "ky", "mi", "tn", "usa",
                  "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
                  "analyst", "advisor", "adviser", "assistant", "coordinator", "director", "executive", "manager", "principal", "secretary", "specialist",
                  "supervisor", "teacher", "clerk", "student", "human", "resources", "emis", "admin", "services", "school", "schools", "district",
                  "inc", "llc", "ltd", "corp", "nte", "step", "fund", "funds", "after-school", "program", "review", "recognition"}
MONTH_WORDS = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
               "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}

def not_a_person_name(name):
    """Why `name` cannot be a person's name ('' when it can): it holds a word from NOT_NAME_WORDS, or is made only of month names.
    A single month is fine ("April Lindqvist", "June Carter"); "May Wednesday" and "August July" are not people."""
    toks = re.findall(r"[a-z][a-z'\-]*", (name or "").lower())
    bad = [t for t in toks if t in NOT_NAME_WORDS]
    if bad:
        return f"'{bad[0]}' is not part of a person's name"
    if len(toks) >= 2 and sum(t in MONTH_WORDS for t in toks) >= 2:
        return "only month names"
    return ""

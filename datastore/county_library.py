"""Known county parcel sources and fill-in templates, so a new investigation picks its county instead of writing the YAML. Standard library only.

An entry here is only a starting point: `add(case_dir, id)` appends it to the case's config/county-sources.yaml (never overwriting an existing source of the same id),
and the investigator then downloads the file it names, or fills in the layer address, and builds the index. An entry is listed as `verified` only when its column
headings were read from a real file; templates carry `<placeholders>` that must be replaced before they work."""
import re
from pathlib import Path

LIBRARY = [
    {"id": "montgomery-oh", "verified": True, "county": "Montgomery", "state": "OH", "fips": "39113", "type": "csv",
     "file": "lists/montgomery-oh/TAXROLL_*.zip", "encoding": "cp1252",
     "where": "Montgomery County (Ohio) Auditor, bulk data downloads: the TAXROLL file. Save it under lists/montgomery-oh/ in the case folder.",
     "note": "Default column headings (PARCELID, PARCELLOCATION, OWNERNAME1, MAILINGNAME1, PADDR1-3, SALESDTE, PRICE, ASMTTOTAL) were read from the 2026-12 file."},
    {"id": "csv-template", "verified": False, "county": "<County name>", "state": "<ST>", "fips": "<5-digit FIPS>", "type": "csv", "file": "lists/<county>/<file>.csv", "encoding": "utf-8",
     "columns": {"parcel_id": "<parcel id heading>", "location": "<site address heading>", "owner1": "<owner heading>", "mail1": "<mailing address heading>", "zip": "<zip heading>"},
     "where": "A county auditor or assessor's parcel or tax-roll download (CSV, or a zip holding one). Put the headings of the file's own columns on the right.",
     "note": "Only `location` is required; every other column that is missing is left blank."},
    {"id": "arcgis-template", "verified": False, "county": "<County name>", "state": "<ST>", "fips": "<5-digit FIPS>", "type": "arcgis", "layer_url": "https://<server>/arcgis/rest/services/<Parcels>/MapServer/<layer id>",
     "where": "The county GIS parcel layer: its address ends in a layer number. Searched live, one address at a time; nothing is downloaded or indexed.",
     "note": "Field names (address, owner, parcel id) are recognised from the layer. If they are not, add `fields: {location: <field>, owner1: <field>, parcel_id: <field>}`."},
    {"id": "json-template", "verified": False, "county": "<County name>", "state": "<ST>", "fips": "<5-digit FIPS>", "type": "json", "url": "https://<host>/<path>?address={address}", "records_path": "<results>",
     "fields": {"parcel_id": "<key>", "location": "<key>", "owner1": "<key>"},
     "where": "Any county web service that answers an address search with JSON. {address} {street} {number} {zip} are filled in. `headers: {Authorization: ...}` may carry a key.",
     "note": "records_path is the dotted path to the list of records in the answer (leave it out if the answer is the list)."},
]

def entries():
    return [dict(e) for e in LIBRARY]

def add(case_dir, lib_id, county="", state="", fips=""):
    """Append a library entry to config/county-sources.yaml. Returns the YAML written. Raises ValueError for an unknown id or one the case already has."""
    e = next((x for x in LIBRARY if x["id"] == lib_id), None)
    if e is None:
        raise ValueError(f"no library entry {lib_id!r}: " + ", ".join(x["id"] for x in LIBRARY))
    sid = re.sub(r"[^a-z0-9-]+", "-", (f"{county}-{state}".lower() if county else lib_id)).strip("-")
    from . import parcels
    if any(s["id"] == sid for s in parcels.load_sources(case_dir)):
        raise ValueError(f"the case already has a source {sid!r}")
    import yaml
    body = {k: v for k, v in e.items() if k not in ("verified", "where", "note")}
    body.update({"id": sid, **({"county": county} if county else {}), **({"state": state} if state else {}), **({"fips": fips} if fips else {})})
    txt = f"  # {e['where']}\n  # {e['note']}\n" + yaml.safe_dump([body], sort_keys=False, default_flow_style=False).replace("\n", "\n  ").replace("- ", "  - ", 1).rstrip(" ")
    p = Path(case_dir) / "config" / "county-sources.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    old = p.read_text() if p.exists() else "sources:\n"
    if not old.endswith("\n"):
        old += "\n"
    p.write_text(old + txt.rstrip() + "\n")
    parcels.load_sources(case_dir)                                        # it must still parse
    return txt

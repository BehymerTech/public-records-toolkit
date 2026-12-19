#!/usr/bin/env python3
"""Nextcloud inbox job. stdin: {"case_dir", "url", "user", "folder", "after"?, "processed_folder"?, "settle_minutes"?, "max_files"?};
env NEXTCLOUD_APP_PASSWORD; stdout: a JSON summary (job connectors record no evidence themselves).

Lists a folder in a Nextcloud account over WebDAV (PROPFIND, Depth 1, walking subfolders), downloads each file the dropbox reads that has not
changed for settle_minutes and was not pulled before (same file id and ETag), checks its size, and puts it in <case>/dropbox/inbox with a
<name>.source.json note (server, account, folder, path, last change, SHA-256) that becomes the evidence item's chain of custody. The file is
written under a temporary name first and renamed into the inbox only when complete, so the dropbox never reads half a file. Afterwards the
file is moved (WebDAV MOVE, never overwriting) into the processed subfolder, or left where it is (after: leave). What was pulled is
remembered in <case>/dropbox/.nextcloud/, so a file is pulled once even if moving it fails. The runner files the inbox afterwards
(runner/run.py run_config). Nothing in Nextcloud is ever deleted. Standard library only, plus the toolkit's runner.pipeline for names."""
import base64, datetime as dt, email.utils, fnmatch, hashlib, http.client, ipaddress, json, os, socket, sys, tempfile
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from runner import pipeline                                                     # noqa: E402

CONNECTOR = "tool-nextcloud-inbox"
NS = {"d": "DAV:", "oc": "http://owncloud.org/ns"}
PROPFIND = (b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop>'
            b'<d:resourcetype/><d:getcontentlength/><d:getlastmodified/><d:getetag/><oc:fileid/></d:prop></d:propfind>')
MAX_DEPTH = 6
TIMEOUT = 60


class Fail(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):                                     # never send the app password on to another address
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def loopback(host):
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        try:
            return all(ipaddress.ip_address(i[4][0]).is_loopback for i in socket.getaddrinfo(host, None))
        except OSError:
            return False


def server_root(url):
    u = urllib.parse.urlsplit(str(url or "").strip())
    if u.scheme not in ("https", "http") or not u.hostname:
        raise Fail("url must be the Nextcloud address, for example https://cloud.example.org")
    if u.username or u.password or u.query or u.fragment:
        raise Fail("url must be just the Nextcloud address: no user name, password or ?query in it (the password goes in the config's app password box)")
    if u.scheme == "http" and not loopback(u.hostname):
        raise Fail("use https: the app password would be sent unencrypted over plain http (http is allowed only for a server on this machine)")
    path = u.path.rstrip("/")
    for tail in ("/index.php", "/remote.php/webdav", "/remote.php/dav"):    # a copied address may end in one of these
        if path.endswith(tail):
            path = path[: -len(tail)]
    return f"{u.scheme}://{u.netloc}{path}"


def clean_folder(folder):
    parts = [p for p in str(folder or "").replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise Fail("folder must name a folder in the account, for example Case dropbox")
    return "/".join(parts)


class Dav:
    def __init__(self, root, user, password):
        self.base = f"{root}/remote.php/dav/files/{urllib.parse.quote(user, safe='')}/"
        self.base_path = urllib.parse.urlsplit(self.base).path
        self.auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    def url(self, rel, folder=False):
        return self.base + urllib.parse.quote(rel) + ("/" if folder and rel else "")

    def req(self, method, rel, folder=False, body=None, headers=None):
        r = urllib.request.Request(self.url(rel, folder), data=body, method=method, headers={"Authorization": self.auth, "User-Agent": "public-records-toolkit nextcloud-inbox", **(headers or {})})
        try:
            return OPENER.open(r, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise Fail("Nextcloud refused the user name or app password (401). Check the user input, or create a new app password "
                           "(Nextcloud: Personal settings, Security) and enter it on this config (Connectors)")
            if e.code in (301, 302, 303, 307, 308):
                raise Fail(f"Nextcloud answered with a redirect ({e.code}) to {e.headers.get('Location', '?')}: use that address as url")
            raise
        except (urllib.error.URLError, socket.timeout, http.client.HTTPException, OSError) as e:
            raise Fail(f"could not reach Nextcloud at {self.base.split('/remote.php')[0]}: {getattr(e, 'reason', e)}")

    def list(self, rel):
        """[{rel, dir, size, modified (datetime UTC), etag, fileid}] for the children of folder rel."""
        try:
            with self.req("PROPFIND", rel, folder=True, body=PROPFIND, headers={"Depth": "1", "Content-Type": "application/xml"}) as resp:
                tree = ET.fromstring(resp.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise Fail(f"the folder {rel!r} does not exist in this Nextcloud account (or the account cannot see it)")
            raise Fail(f"Nextcloud could not list {rel!r}: HTTP {e.code}")
        except ET.ParseError:
            raise Fail("Nextcloud's answer to the folder listing was not WebDAV XML: is url the Nextcloud address?")
        me = rel.strip("/")
        out = []
        for r in tree.findall("d:response", NS):
            href = urllib.parse.unquote(urllib.parse.urlsplit(r.findtext("d:href", "", NS)).path)
            if not href.startswith(self.base_path):
                continue
            path = href[len(self.base_path):].strip("/")
            if path == me:
                continue
            prop = None
            for ps in r.findall("d:propstat", NS):
                if " 200 " in (ps.findtext("d:status", "", NS) + " "):
                    prop = ps.find("d:prop", NS)
            if prop is None:
                continue
            is_dir = prop.find("d:resourcetype/d:collection", NS) is not None
            lm = prop.findtext("d:getlastmodified", "", NS)
            try:
                mod = email.utils.parsedate_to_datetime(lm).astimezone(dt.timezone.utc) if lm else None
            except (TypeError, ValueError):
                mod = None
            size = prop.findtext("d:getcontentlength", "", NS)
            out.append({"rel": path, "dir": is_dir, "size": int(size) if size.isdigit() else None, "modified": mod,
                        "etag": prop.findtext("d:getetag", "", NS).strip('"'), "fileid": prop.findtext("oc:fileid", "", NS)})
        return out

    def download(self, rel, dest):
        h = hashlib.sha256()
        n = 0
        try:
            with self.req("GET", rel) as resp, open(dest, "wb") as f:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk); h.update(chunk); n += len(chunk)
        except urllib.error.HTTPError as e:
            raise Fail(f"download of {rel!r} failed: HTTP {e.code}")
        return n, h.hexdigest()

    def mkcol(self, rel):
        try:
            self.req("MKCOL", rel, folder=True).close()
        except urllib.error.HTTPError as e:
            if e.code != 405:                                                 # 405: it is already there
                raise Fail(f"could not make the folder {rel!r} in Nextcloud: HTTP {e.code}")

    def move(self, rel, dest_rel):
        """Move without overwriting; a name already taken gets ' (2)', ' (3)'... Returns the path it ended at."""
        stem, dot, ext = dest_rel.rpartition(".") if "." in dest_rel.rsplit("/", 1)[-1] else (dest_rel, "", "")
        for i in range(1, 50):
            target = dest_rel if i == 1 else f"{stem} ({i}){dot}{ext}"
            try:
                self.req("MOVE", rel, headers={"Destination": self.url(target), "Overwrite": "F"}).close()
                return target
            except urllib.error.HTTPError as e:
                if e.code != 412:                                             # 412: something already has that name
                    raise Fail(f"could not move {rel!r} to {target!r}: HTTP {e.code}")
        raise Fail(f"could not find a free name for {dest_rel!r}")


def readable(name, patterns):
    n = name.lower()
    return pipeline.is_zip(name) or any(fnmatch.fnmatch(n, p) for p in patterns)


def main():
    a = json.load(sys.stdin)
    case = Path(a["case_dir"]).resolve()
    try:
        out = pull(case, a)
    except Fail as e:
        raise SystemExit(str(e))
    print(json.dumps(out))


def pull(case, a):
    password = os.environ.get("NEXTCLOUD_APP_PASSWORD", "").strip()
    if not password:
        raise Fail("the Nextcloud app password is not set: enter it on this config (Connectors)")
    root = server_root(a.get("url"))
    user = str(a.get("user") or "").strip()
    if not user or "/" in user:
        raise Fail("user must be the Nextcloud login name")
    folder = clean_folder(a.get("folder"))
    after = str(a.get("after") or "move").strip().lower()
    if after not in ("move", "leave"):
        raise Fail("after must be move or leave")
    processed = clean_folder(a.get("processed_folder") or "Processed")
    settle = dt.timedelta(minutes=max(0, int(a.get("settle_minutes") if a.get("settle_minutes") not in (None, "") else 2)))
    limit = max(1, int(a.get("max_files") or 100))
    dav = Dav(root, user, password)

    pipeline.ensure_default(case)
    patterns = pipeline.match_all(case)
    inbox = pipeline.box(case) / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    work = pipeline.box(case) / ".nextcloud"
    work.mkdir(parents=True, exist_ok=True)
    state_file = work / ("state-" + hashlib.sha256(f"{root}|{user}|{folder}".encode()).hexdigest()[:16] + ".json")
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {}
    seen = state.setdefault("pulled", {})

    def save_state():
        tmp = state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1, sort_keys=True))
        os.replace(tmp, state_file)

    now = dt.datetime.now(dt.timezone.utc)
    skip_root = f"{folder}/{processed}"
    files, queue = [], [(folder, 0)]
    while queue:
        rel, depth = queue.pop(0)
        for e in dav.list(rel):
            name = e["rel"].rsplit("/", 1)[-1]
            if name.startswith(".") or e["rel"] == skip_root:
                continue
            if e["dir"]:
                if depth + 1 < MAX_DEPTH:
                    queue.append((e["rel"], depth + 1))
            else:
                files.append(e)

    pulled, moved, waiting, unread, again, errors = [], [], [], [], [], []
    for e in sorted(files, key=lambda x: x["rel"]):
        name = e["rel"].rsplit("/", 1)[-1]
        sub = e["rel"][len(folder) + 1:]
        if not readable(name, patterns) or name.endswith((".part", ".crdownload")):
            unread.append(sub); continue
        key = e["fileid"] or e["rel"]
        prev = seen.get(key)
        if prev and prev.get("etag") == e["etag"]:
            if after == "move" and not prev.get("moved_to"):                  # pulled before but the move did not happen: try again
                again.append(sub)
                try:
                    prev["moved_to"] = _move_nested(dav, e["rel"], skip_root, sub)
                    moved.append(sub); save_state()
                except Fail as x:
                    errors.append(str(x))
            continue
        if e["modified"] and now - e["modified"] < settle:
            waiting.append(sub); continue
        if len(pulled) >= limit:
            waiting.append(sub); continue
        fd, tmp = tempfile.mkstemp(dir=work, prefix="dl-")
        os.close(fd)
        try:
            n, sha = dav.download(e["rel"], tmp)
            if e["size"] is not None and n != e["size"]:
                raise Fail(f"{sub}: downloaded {n} bytes but Nextcloud lists {e['size']}; it may still be uploading, so it is left for the next check")
            if n == 0:
                raise Fail(f"{sub}: the file is empty; left in Nextcloud")
            dest = pipeline.unique(inbox, pipeline.safe_name(name))
            when = e["modified"].strftime("%Y-%m-%d %H:%M UTC") if e["modified"] else "unknown"
            side = {"provided": f"pulled from Nextcloud ({urllib.parse.urlsplit(root).netloc}, account {user}) folder {folder}, file {sub}, last changed {when}, "
                                f"by connector {CONNECTOR} on {now.strftime('%Y-%m-%d %H:%M UTC')}; SHA-256 {sha}",
                    "url": dav.url(e["rel"]), "connector": CONNECTOR, "title": f"Nextcloud folder {folder}", "ref": sub, "captured": now.date().isoformat()}
            dest.with_name(dest.name + ".source.json").write_text(json.dumps({k: str(v)[:500] for k, v in side.items()}))
            os.replace(tmp, dest)                                              # complete file appears in the inbox in one step
        except Fail as x:
            Path(tmp).unlink(missing_ok=True); errors.append(str(x)); continue
        except BaseException:
            Path(tmp).unlink(missing_ok=True); raise
        rec = {"etag": e["etag"], "path": e["rel"], "inbox_name": dest.name, "sha256": sha, "bytes": n, "pulled": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
        seen[key] = rec
        save_state()
        pulled.append({"file": sub, "inbox_name": dest.name, "bytes": n, "sha256": sha})
        if after == "move":
            try:
                rec["moved_to"] = _move_nested(dav, e["rel"], skip_root, sub)
                moved.append(sub); save_state()
            except Fail as x:
                errors.append(f"{sub} is in the dropbox, but {x}; the move is tried again next check")

    parts = [f"{len(pulled)} new file(s) into the dropbox"]
    if moved:
        parts.append(f"{len(moved)} moved to {processed}")
    if waiting:
        parts.append(f"{len(waiting)} waiting (still changing or over max_files)")
    if unread:
        parts.append(f"{len(unread)} left in Nextcloud (not a kind of file the dropbox reads)")
    if errors:
        parts.append(f"{len(errors)} problem(s): " + "; ".join(errors[:3]))
    if errors and not pulled and not moved:
        raise Fail("; ".join(errors[:5]))
    return {"summary": f"Nextcloud {folder}: " + "; ".join(parts), "dropbox_added": len(pulled), "pulled": pulled, "moved": moved,
            "waiting": waiting, "not_read": unread, "errors": errors, "quiet": not (pulled or moved or errors)}


def _move_nested(dav, rel, skip_root, sub):
    dav.mkcol(skip_root)
    bits = sub.split("/")[:-1]
    for i in range(len(bits)):                                                 # keep the subfolder a file was dropped in
        dav.mkcol(skip_root + "/" + "/".join(bits[: i + 1]))
    return dav.move(rel, f"{skip_root}/{sub}")


if __name__ == "__main__":
    main()

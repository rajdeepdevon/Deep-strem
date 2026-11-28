import json, urllib.request, urllib.parse, os, re, io, zipfile, datetime, hashlib, zlib, struct

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BUILDS_DIR = os.environ.get("BUILDS_DIR", "builds_out")
REPO_OWNER = os.environ.get("GITHUB_REPOSITORY", "rajdeepdevon/Deep-strem")

HARD_BLOCK_KEYWORDS = [
    b"support phisher", b"keep it alive", b"donationmanager",
    b"watch an ad to support", b"goal missed", b"upi://"
]
SANITIZE_DOMAINS = [
    b"buymeacoffee.com", b"ko-fi.com", b"patreon.com", b"paypal.me", b"razorpay.com"
]
UI_DIALOG_SIGNATURES = [b"alertdialog$builder", b"bottomsheetdialog", b"materialalertdialogbuilder"]
MONETIZATION_SIGNATURES = [
    b"upi://", b"support the dev", b"support developer", b"support this repo",
    b"monthly goal", b"donation goal", b"buy me a coffee", b"sponsor this",
    b"buymeacoffee", b"ko-fi", b"patreon"
]

def fix_dex_checksums(dex_data):
    ba = bytearray(dex_data)
    if len(ba) < 32 or not ba.startswith(b"dex\n"):
        return bytes(ba)
    sha1 = hashlib.sha1(ba[32:]).digest()
    ba[12:32] = sha1
    adler = zlib.adler32(ba[12:]) & 0xFFFFFFFF
    ba[8:12] = struct.pack("<I", adler)
    return bytes(ba)

def sanitize_cs3_archive(cs3_bytes):
    out_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cs3_bytes), "r") as zin, zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith(".json"):
                text = data.decode("utf-8", errors="ignore")
                text = re.sub(r"https?://(www\.)?(buymeacoffee\.com|ko-fi\.com|patreon\.com|paypal\.me|razorpay\.com)[^\"\s]*", "", text, flags=re.I)
                data = text.encode("utf-8")
            elif item.filename.endswith(".dex"):
                modified = False
                for dom in SANITIZE_DOMAINS:
                    if dom in data:
                        rep = b"127.0.0.1".ljust(len(dom), b"/")
                        data = data.replace(dom, rep)
                        modified = True
                if modified:
                    data = fix_dex_checksums(data)
            zout.writestr(item, data)
    return out_buf.getvalue()

def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())

def fetch_bytes(url, timeout=25):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()

def fetch_json(url):
    return json.loads(fetch_bytes(url, timeout=20).decode("utf-8", errors="ignore"))

def expand_repo_candidates(url):
    urls = [url]
    if "raw.githubusercontent.com" in url:
        for b in ("builds", "main", "master"):
            u1 = re.sub(r"/(builds|main|master)/repo\.json$", f"/{b}/repo.json", url)
            u2 = re.sub(r"/(builds|main|master)/repo\.json$", f"/{b}/plugins.json", url)
            if u1 not in urls:
                urls.append(u1)
            if u2 not in urls:
                urls.append(u2)
    return urls

def deep_audit_cs3(cs3_bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(cs3_bytes)) as zf:
            combined = b""
            for name in zf.namelist():
                if name.endswith((".dex", ".json", ".xml", ".txt")):
                    combined += zf.read(name) + b"\n"
    except zipfile.BadZipFile:
        return False, "Corrupted .cs3 archive"

    lower_payload = combined.lower()
    for kw in HARD_BLOCK_KEYWORDS:
        if kw in lower_payload:
            return False, f"Blocked keyword: {kw.decode()}"

    if any(sig in lower_payload for sig in UI_DIALOG_SIGNATURES):
        for msig in MONETIZATION_SIGNATURES:
            if msig in lower_payload:
                return False, f"Blocked Dialog+Funding: {msig.decode()}"

    return True, "Clean DEX verified"

os.makedirs(BUILDS_DIR, exist_ok=True)
with open("sources.json", "r", encoding="utf-8") as f:
    cfg = json.load(f)

keywords = [norm(k) for k in cfg.get("match_keywords", []) if norm(k)]

def matches_favorite(p):
    n1 = norm(p.get("name", ""))
    n2 = norm(p.get("internalName", ""))
    return any((kw in n1) or (kw in n2) for kw in keywords)

old_plugins = {}
old_plugins_path = os.path.join(BUILDS_DIR, "plugins.json")
if os.path.exists(old_plugins_path):
    try:
        with open(old_plugins_path, "r", encoding="utf-8") as f:
            for p in json.load(f):
                k = norm(p.get("internalName") or p.get("name"))
                if k:
                    old_plugins[k] = p
    except Exception:
        pass

candidates = {}
blocked_logs = []
repo_errors = []

for base_repo_url in cfg["repos"]:
    fetched_ok = False
    for try_url in expand_repo_candidates(base_repo_url):
        try:
            data = fetch_json(try_url)
            if isinstance(data, dict):
                raw_plists = data.get("pluginLists", [])
                plist_urls = [urllib.parse.urljoin(try_url, u) for u in raw_plists]
            elif isinstance(data, list):
                plist_urls = [try_url]
            else:
                continue

            if not plist_urls:
                continue

            for plist_url in plist_urls:
                plugins = data if isinstance(data, list) else fetch_json(plist_url)
                if not isinstance(plugins, list):
                    continue
                matched_here = 0
                for p in plugins:
                    if isinstance(p, dict) and matches_favorite(p):
                        p = dict(p)
                        uid = norm(p.get("internalName") or p.get("name"))
                        if not uid or uid in ("kisskh", "footreplays", "eclipsiabdix"):
                            continue
                        if uid == "vegamovies":
                            if "Faisal0786/Desi" in plist_url:
                                uid = "vegamovies_desi"
                                p["name"] = "VegaMovies (Desi)"
                                p["internalName"] = "VegaMoviesDesi"
                            elif "rajdeepdevon/Forked" in plist_url:
                                uid = "vegamovies_raghav"
                                p["name"] = "VegaMovies (Raghav)"
                                p["internalName"] = "VegaMoviesRaghav"
                            else:
                                continue
                        ver = int(p.get("version", 0) or 0)
                        candidates.setdefault(uid, []).append((ver, p, plist_url))
                        matched_here += 1
                print(f"[OK] {plist_url} -> {len(plugins)} total, {matched_here} matched")
            fetched_ok = True
            break
        except Exception:
            continue
    if not fetched_ok:
        repo_errors.append(f"Unreachable: {base_repo_url}")
        print(f"[WARN] Could not reach: {base_repo_url}")

final_plugins = []
active_files = set()

for uid, ver_list in sorted(candidates.items()):
    ver_list.sort(key=lambda x: x[0], reverse=True)
    safe_fname = f"{uid}.cs3"
    local_cs3_path = os.path.join(BUILDS_DIR, safe_fname)
    mirrored_url = f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/{safe_fname}"

    old_p = old_plugins.get(uid)
    old_ver = int(old_p.get("version", -1) or -1) if old_p else -1
    top_ver = ver_list[0][0]

    if old_p and old_ver >= top_ver and os.path.exists(local_cs3_path):
        old_p["url"] = mirrored_url
        final_plugins.append(old_p)
        active_files.add(safe_fname)
        continue

    mirrored_ok = False
    for ver, p, plist_url in ver_list:
        pname = p.get("name") or p.get("internalName") or uid
        raw_cs3_url = p.get("url", "")
        if not raw_cs3_url:
            continue
        cs3_url = urllib.parse.quote(urllib.parse.urljoin(plist_url, raw_cs3_url), safe=":/?&=%#@+~")
        try:
            cs3_bytes = fetch_bytes(cs3_url, timeout=35)
            is_clean, reason = deep_audit_cs3(cs3_bytes)
            if is_clean:
                clean_bytes = sanitize_cs3_archive(cs3_bytes)
                with open(local_cs3_path, "wb") as out:
                    out.write(clean_bytes)
                p_copy = dict(p)
                p_copy["url"] = mirrored_url
                if p_copy.get("iconUrl"):
                    p_copy["iconUrl"] = urllib.parse.urljoin(plist_url, p_copy["iconUrl"])
                final_plugins.append(p_copy)
                active_files.add(safe_fname)
                mirrored_ok = True
                print(f"[MIRRORED CLEAN] {pname} (v{ver})")
                break
            else:
                blocked_logs.append(f"**{pname} (v{ver})**: {reason}")
                print(f"[BLOCKED POPUP] {pname} (v{ver}) -> {reason}")
        except Exception as e:
            repo_errors.append(f"Download failed {pname}: {e}")

    if not mirrored_ok and old_p and os.path.exists(local_cs3_path):
        old_p["url"] = mirrored_url
        final_plugins.append(old_p)
        active_files.add(safe_fname)

for fname in os.listdir(BUILDS_DIR):
    if fname.endswith(".cs3") and fname not in active_files:
        os.remove(os.path.join(BUILDS_DIR, fname))

GOAT_ORDER = [
    "cinestream", "netmirror", "indstream", "4khdhub", "hdhub4u",
    "streamed", "tvgarden", "livesports", "vegamoviesdesi", "moviesdrive",
    "themovieflix", "bollyflix", "moviesmod", "multimovies", "streamhubone",
    "watchwrestling", "moviebox", "wcoflix", "eclipsiaanime", "subsplease",
    "animedubhindi", "tamiltoon", "anizone", "documentaryarea", "eclipsia",
    "ottsource", "movieshunt", "kmmovies", "reelfren", "onshort", "watchdrama"
]
def _goat_rank(item):
    k1 = re.sub(r"[^a-z0-9]", "", (item.get("internalName") or "").lower())
    k2 = re.sub(r"[^a-z0-9]", "", (item.get("name") or "").lower())
    for k in (k1, k2):
        if k in GOAT_ORDER:
            return (GOAT_ORDER.index(k), k2)
    return (999, k2)

# --- MICRO-HARDENING GATE START ---
import zipfile as _zf, urllib.parse as _up

_dedup = {}
for _p in final_plugins:
    _key = re.sub(r"[^a-z0-9]", "", (_p.get("internalName") or _p.get("name") or "").lower())
    if not _key:
        continue
    if _key not in _dedup or int(_p.get("version", 0) or 0) > int(_dedup[_key].get("version", 0) or 0):
        _dedup[_key] = _p

_verified_plugins = []
for _p in _dedup.values():
    _fname = os.path.basename(_up.unquote(_p.get("url", "")))
    _fpath = os.path.join(BUILDS_DIR, _fname)
    if not os.path.exists(_fpath) or os.path.getsize(_fpath) < 2048:
        print(f"[SKIP CORRUPT/SMALL] {_p.get('name')}")
        continue
    try:
        with _zf.ZipFile(_fpath, "r") as _z:
            _names = _z.namelist()
            if _z.testzip() is not None or not any(n.endswith((".dex", "manifest.json")) for n in _names):
                print(f"[SKIP INVALID CS3] {_p.get('name')}")
                continue
    except Exception:
        print(f"[SKIP BAD ZIP] {_p.get('name')}")
        continue
    _verified_plugins.append(_p)

if len(_verified_plugins) < 15:
    print(f"[CIRCUIT BREAKER] Only {len(_verified_plugins)} valid plugins survived (expected ~31). Aborting overwrite to protect builds!")
    raise SystemExit(0)

final_plugins[:] = _verified_plugins
# --- MICRO-HARDENING GATE END ---
# --- EXACT SHA256 & FILESIZE SYNC START ---
import hashlib as _hl, urllib.parse as _up2
for _p in final_plugins:
    _fn = os.path.basename(_up2.unquote(_p.get("url", "")))
    _fp = os.path.join(BUILDS_DIR, _fn)
    if os.path.exists(_fp):
        with open(_fp, "rb") as _bf:
            _raw = _bf.read()
        _p.pop("sha256", None)
        _p["fileHash"] = "sha256-" + _hl.sha256(_raw).hexdigest()
        _p["fileSize"] = len(_raw)
# --- EXACT SHA256 & FILESIZE SYNC END ---
final_plugins.sort(key=_goat_rank)

with open(os.path.join(BUILDS_DIR, "plugins.json"), "w", encoding="utf-8") as f:
    json.dump(final_plugins, f, indent=2, ensure_ascii=False)

repo_manifest = {
    "name": "Deep Stream (Ad-Free Mirror)",
    "description": "100% DEX-Audited, Zero-Popup & Auto-Synced Personal Repo",
    "manifestVersion": 1,
    "iconUrl": f"https://raw.githubusercontent.com/{REPO_OWNER}/main/icon.png",
    "pluginLists": [
        f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/plugins.json"
    ]
}
with open(os.path.join(BUILDS_DIR, "repo.json"), "w", encoding="utf-8") as f:
    json.dump(repo_manifest, f, indent=2)

now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
report = [
    "# Deep Stream Auto-Audit Report",
    f"- **Last Sync:** {now_utc}",
    f"- **Active Clean Mirrored Plugins:** {len(final_plugins)}",
    "",
    "## Active Extensions",
]
for p in final_plugins:
    report.append(f"- `{p.get('name')}` (v{p.get('version', '?')})")
if blocked_logs:
    report += ["", "## Blocked Popups / Unsafe Updates"] + [f"- {b}" for b in blocked_logs]
if repo_errors:
    report += ["", "## Upstream Warnings"] + [f"- {e}" for e in repo_errors]

with open("health_report.md", "w", encoding="utf-8") as f:
    f.write("\n".join(report) + "\n")

print(f"\nDONE! Total Clean Plugins Ready: {len(final_plugins)}")

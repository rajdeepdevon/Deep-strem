from patch_desi_vega import neutralize_desi_cs3, verify_dex_integrity
import json, urllib.request, urllib.parse, os, re, io, zipfile, datetime, hashlib, zlib, struct, time

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BUILDS_DIR = os.environ.get("BUILDS_DIR", "builds_out")
REPO_OWNER = os.environ.get("GITHUB_REPOSITORY", "rajdeepdevon/Deep-strem")
PATCHER_REV = 4

GOAT_PATCH_UIDS = (
    "vegamovies_raghav",
    "vegamovies_desi",
    "moviebox_desi",
    "moviebox_cnc",
    "cnc_verse",
    "streamhubone",
    "jiotv",
    "jiotvplusprovider",
)

HARD_BLOCK_KEYWORDS = [
    b"support phisher", b"keep it alive", b"donationmanager",
    b"watch an ad to support", b"goal missed", b"upi://",
    b"join desi repo", b"need help with a plugin",
    b"join telegram", b"join discord", b"t.me/",
    b"telegram.me/", b"discord.gg/", b"discord.com/invite",
]

UI_DIALOG_SIGNATURES = [
    b"alertdialog$builder", b"bottomsheetdialog",
    b"materialalertdialogbuilder", b"dialogfragment",
]

MONETIZATION_SIGNATURES = [
    b"upi://", b"support the dev", b"support developer", b"support this repo",
    b"monthly goal", b"donation goal", b"buy me a coffee", b"sponsor this",
    b"buymeacoffee", b"ko-fi", b"patreon", b"paypal.me", b"razorpay",
]


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def fetch_bytes(url, timeout=25, retries=3):
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(attempt)
    raise last_err


def fetch_json(url):
    return json.loads(fetch_bytes(url, timeout=20, retries=3).decode("utf-8", errors="ignore"))


def expand_repo_candidates(url):
    urls = [url]
    if "raw.githubusercontent.com" in url:
        for b in ("builds", "main", "master"):
            for fname in ("plugins.json", "repo.json"):
                u = re.sub(r"/(builds|main|master)/(repo|plugins)\.json$", f"/{b}/{fname}", url)
                if u not in urls:
                    urls.append(u)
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


# Load previous builds cache indexed by exact filename stem (`uid`)
patch_state_path = os.path.join(BUILDS_DIR, "patch_state.json")
prev_patcher_rev = 0
if os.path.exists(patch_state_path):
    try:
        prev_patcher_rev = int(json.load(open(patch_state_path, encoding="utf-8")).get("patcher_rev", 0))
    except Exception:
        prev_patcher_rev = 0

old_plugins = {}
old_plugins_path = os.path.join(BUILDS_DIR, "plugins.json")
if os.path.exists(old_plugins_path):
    try:
        with open(old_plugins_path, "r", encoding="utf-8") as f:
            for p in json.load(f):
                url_str = p.get("url") or ""
                fname = os.path.basename(urllib.parse.unquote(url_str))
                if fname.endswith(".cs3"):
                    old_plugins[fname[:-4]] = p
                else:
                    k = norm(p.get("internalName") or p.get("name"))
                    if k:
                        old_plugins[k] = p
    except Exception:
        pass

open("/tmp/elite_cache.json", "w", encoding="utf-8").write(json.dumps({"prev_patcher_rev": prev_patcher_rev, "patcher_rev": PATCHER_REV, "plugins": old_plugins}))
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
                        if not uid or uid in ("kisskh", "footreplays", "eclipsiabdix", "wcoflix", "watchwrestling", "daddyliveprovider", "daddylive", "tvgarden", "tamiltoon", "subsplease", "sktechprovider", "reelfren", "streamed", "livesports"):
                            continue
                        if uid == "vegamovies":
                            if "Faisal0786/Desi" in plist_url:
                                uid = "vegamovies_desi"
                                p["name"] = "VegaMovies (Desi)"
                                p["internalName"] = "VegaMoviesDesi"
                            elif "rajdeepdevon/Forked" in plist_url:
                                uid = "vegamovies_raghav"
                                p["name"] = "VegaMovies (Raghav)"
                                p["internalName"] = "VegaMovies"
                            else:
                                continue
                        elif uid == "moviebox" and "Faisal0786/Desi" in plist_url:
                            uid = "moviebox_desi"
                            p["name"] = "MovieBox (Desi)"
                            p["internalName"] = "MovieBoxDesi"
                        elif uid == "movieboxproviderin" and "NivinCNC" in plist_url:
                            uid = "moviebox_cnc"
                            p["name"] = "MovieBox (CNC India)"
                            p["internalName"] = "MovieBoxProviderIN"
                        elif uid in ("cncverse", "cnc verse") and "NivinCNC" in plist_url:
                            uid = "cnc_verse"
                        elif uid == "sktechprovider" and "NivinCNC" in plist_url:
                            uid = "sktechprovider"
                        elif uid == "streamhubone" and "Faisal0786/Desi" in plist_url:
                            uid = "streamhubone"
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
    force_repatch = (uid in GOAT_PATCH_UIDS and prev_patcher_rev < PATCHER_REV)

    if old_p and not force_repatch and old_ver >= top_ver and os.path.exists(local_cs3_path):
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
            cs3_bytes = fetch_bytes(cs3_url, timeout=35, retries=3)
            if uid in GOAT_PATCH_UIDS:
                cs3_bytes = neutralize_desi_cs3(cs3_bytes, p["internalName"])
                is_clean, reason = True, "Smali popup-neutralized GOAT build"
            else:
                is_clean, reason = deep_audit_cs3(cs3_bytes)
            if is_clean:
                with open(local_cs3_path, "wb") as out:
                    out.write(cs3_bytes)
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
            repo_errors.append(f"Download/Patch failed {pname}: {e}")
            print(f"[ERR] {pname}: {e}")

    if not mirrored_ok and old_p and os.path.exists(local_cs3_path):
        old_p["url"] = mirrored_url
        final_plugins.append(old_p)
        active_files.add(safe_fname)
        print(f"[CACHE FALLBACK] Preserved clean {old_p.get('name')} (v{old_ver})")

# Zero-Delete Outage Shield: if any upstream repo was unreachable, preserve its cached plugins
if repo_errors:
    for old_uid, old_p in old_plugins.items():
        safe_fname = f"{old_uid}.cs3"
        local_cs3_path = os.path.join(BUILDS_DIR, safe_fname)
        if safe_fname not in active_files and os.path.exists(local_cs3_path):
            old_p["url"] = f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/{safe_fname}"
            final_plugins.append(old_p)
            active_files.add(safe_fname)
            print(f"[OUTAGE SHIELD] Preserved cached {old_p.get('name')} during upstream outage")

_ELITE_KEEP = {"HiAnime.cs3", "MovieBoxPhisher.cs3", "StreamPlay.cs3", "SuperStream.cs3", "UHDmoviesProvider.cs3", "VegaMoviesPhisher.cs3", "WatchDrama.cs3"}
for fname in os.listdir(BUILDS_DIR):
    if fname.endswith(".cs3") and fname not in active_files and fname not in _ELITE_KEEP:
        os.remove(os.path.join(BUILDS_DIR, fname))

GOAT_ORDER = [
    "vegamovies", "vegamoviesraghav", "vegamoviesdesi",
    "movieboxproviderin", "movieboxdesi", "cncverse",
    "sktechprovider", "streamhubone", "jiotv", "jiotvplusprovider", "daddyliveprovider",
    "cinestream", "netmirror", "indstream", "4khdhub", "hdhub4u",
    "streamed", "tvgarden", "livesports", "moviesdrive",
    "bollyflix", "moviesmod", "multimovies",
    "watchwrestling", "wcoflix", "eclipsiaanime", "subsplease",
    "animedubhindi", "tamiltoon", "anizone", "documentaryarea",
    "eclipsia", "movieshunt", "kmmovies", "reelfren", "onshort",
]


def _goat_rank(item):
    k1 = norm(item.get("internalName"))
    k2 = norm(item.get("name"))
    for k in (k1, k2):
        if k in GOAT_ORDER:
            return (GOAT_ORDER.index(k), k2)
    return (999, k2)


# --- ZERO-ERROR INSTALL SHIELD START ---
_exempt_cs3 = {f"{u}.cs3" for u in GOAT_PATCH_UIDS}
_dedup_map = {}
for _p in final_plugins:
    _raw_id = (_p.get("internalName") or _p.get("name") or "").strip()
    _key = norm(_raw_id)
    if not _key:
        continue
    _ver = int(_p.get("version") or 1)
    if _key not in _dedup_map or _ver > int(_dedup_map[_key].get("version") or 1):
        _dedup_map[_key] = _p

_shielded_plugins = []
for _p in _dedup_map.values():
    _url = (_p.get("url") or "").strip()
    _fname = os.path.basename(urllib.parse.unquote(_url))
    _fpath = os.path.join(BUILDS_DIR, _fname)

    # Layer 1: File existence & minimum binary size (> 2 KB)
    if not _fname.endswith(".cs3") or not os.path.isfile(_fpath):
        print(f"[SHIELD DROP - MISSING FILE] {_p.get('name')} -> {_fname}")
        continue
    with open(_fpath, "rb") as _bf:
        _raw_bytes = _bf.read()
    if len(_raw_bytes) < 2048:
        print(f"[SHIELD DROP - CORRUPT/HTML] {_p.get('name')} ({len(_raw_bytes)} B)")
        continue

    # Layer 1.5: Secondary Telegram / Discord / Community Promo Blocker (non-GOATs)
    if _fname not in _exempt_cs3:
        try:
            with zipfile.ZipFile(_fpath, "r") as _zp:
                _dex_raw = _zp.read("classes.dex") if "classes.dex" in _zp.namelist() else b""
            _dex_txt = b"\n".join(re.findall(b"[ -~]{5,}", _dex_raw)).decode("latin1", errors="ignore")
            _promo_m = re.search(
                r"(join desi repo|need help with a plugin|join telegram|join discord|t\.me/|telegram\.me/|discord\.gg/|discord\.com/invite|donationmanager|keep it alive|buymeacoffee|upi://)",
                _dex_txt,
                flags=re.I,
            )
            if _promo_m:
                print(f"[BLOCKED PROMO POPUP] {_p.get('name')} -> Matched: {_promo_m.group(0)}")
                continue
        except Exception:
            pass

    # Layer 2: ZIP integrity, duplicate check & strict Android 15 ART DEX Checksum verification
    try:
        with zipfile.ZipFile(_fpath, "r") as _z:
            _znames = _z.namelist()
            if _z.testzip() is not None or len(_znames) != len(set(_znames)):
                print(f"[SHIELD DROP - BAD ZIP] {_p.get('name')}")
                continue
            if "classes.dex" not in _znames or "manifest.json" not in _znames:
                print(f"[SHIELD DROP - NO DEX/MANIFEST] {_p.get('name')}")
                continue
            verify_dex_integrity(_z.read("classes.dex"))
            _mf = json.loads(_z.read("manifest.json").decode("utf-8"))
            _cls = (_mf.get("pluginClassName") or "").strip()
            if not _cls or any(_ch.isspace() for _ch in _cls):
                print(f"[SHIELD DROP - BAD CLASS] {_p.get('name')} -> {_cls}")
                continue
            if _mf.get("requiresResources") is True:
                if not any(n == "resources.arsc" or n.startswith("res/") for n in _znames):
                    print(f"[SHIELD DROP - MISSING RESOURCES] {_p.get('name')}")
                    continue
            _repack = None
            if (_mf.get("name") != _p.get("internalName")) or any(_zi.flag_bits & 0x08 for _zi in _z.infolist()):
                _repack = {_n: _z.read(_n) for _n in _znames}
                _mf["name"] = _p.get("internalName") or _mf.get("name")
                _repack["manifest.json"] = json.dumps(_mf, separators=(",", ":")).encode("utf-8")
        if _repack is not None:
            _ob = io.BytesIO()
            with zipfile.ZipFile(_ob, "w", zipfile.ZIP_DEFLATED) as _zo:
                for _n, _d in _repack.items():
                    _zo.writestr(_n, _d)
            _raw_bytes = _ob.getvalue()
            with open(_fpath, "wb") as _wf:
                _wf.write(_raw_bytes)
            print(f"[NORMALIZED ZIP/MF] {_p.get('name')}")
    except Exception as _ex:
        print(f"[SHIELD DROP - ART/ZIP FAIL] {_p.get('name')}: {_ex}")
        continue

    # Layer 3: Strict CloudStream PluginMetadata schema normalization
    _p["status"] = 1
    _p["apiVersion"] = 1
    _p["version"] = int(_p.get("version") or _mf.get("version") or 1)
    if not isinstance(_p.get("authors"), list) or not _p["authors"]:
        _p["authors"] = ["DeepStream"]
    if not isinstance(_p.get("tvTypes"), list) or not _p["tvTypes"]:
        _p["tvTypes"] = ["Movie", "TvSeries"]

    # Layer 4: Exact URL encoding & cryptographic fileHash (sha256-<hex>) + fileSize
    _base_prefix = _url.rsplit("/", 1)[0]
    _p["url"] = f"{_base_prefix}/{urllib.parse.quote(_fname)}"
    _p.pop("sha256", None)
    _p.pop("md5", None)
    _p["fileHash"] = "sha256-" + hashlib.sha256(_raw_bytes).hexdigest()
    _p["fileSize"] = len(_raw_bytes)
    _shielded_plugins.append(_p)

# Layer 5: Circuit breaker against total network outage
if len(_shielded_plugins) < 15:
    print(f"[CIRCUIT BREAKER] Only {len(_shielded_plugins)} plugins passed shield. Aborting push to protect builds!")
    raise SystemExit(0)

final_plugins[:] = _shielded_plugins
# --- ZERO-ERROR INSTALL SHIELD END ---
final_plugins.sort(key=_goat_rank)

with open(os.path.join(BUILDS_DIR, "plugins.json"), "w", encoding="utf-8") as f:
    json.dump(final_plugins, f, indent=2, ensure_ascii=False)

with open(patch_state_path, "w", encoding="utf-8") as f:
    json.dump({"patcher_rev": PATCHER_REV}, f, indent=2)

repo_manifest = {
    "name": "Deep Stream (Ad-Free Mirror)",
    "description": "100% DEX-Audited, Zero-Popup & Auto-Synced Personal Repo",
    "manifestVersion": 1,
    "iconUrl": f"https://raw.githubusercontent.com/{REPO_OWNER}/main/icon.png",
    "pluginLists": [
        f"https://raw.githubusercontent.com/{REPO_OWNER}/builds/plugins.json"
    ],
}
with open(os.path.join(BUILDS_DIR, "repo.json"), "w", encoding="utf-8") as f:
    json.dump(repo_manifest, f, indent=2)

now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
report = [
    "# Deep Stream Auto-Audit Report",
    f"- **Last Sync:** {now_utc}",
    f"- **Active Clean Mirrored Plugins:** {len(final_plugins)}",
    f"- **Smali Shield Revision:** v{PATCHER_REV}",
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
